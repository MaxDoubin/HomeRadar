"""Bypass resistance (PS-08): canaries, public encrypted-DNS resolvers and detection.

Modern browsers and phones can skip the household resolver by using their own encrypted
DNS ("Secure DNS", "Private DNS", iCloud Private Relay).  Three independent controls:

* ``block_bypass_canaries`` - answer NXDOMAIN for the "canary" names that browsers and
  Apple devices ask before switching to their own DNS.  NXDOMAIN tells Firefox to leave
  DNS-over-HTTPS off and tells Apple devices that Private Relay can't be used on this
  network, so they keep using Home Radar.
* ``block_public_doh`` - (off by default) also refuse the host names of well-known public
  encrypted-DNS services (table below), so a device can't find them.
* ``detect_encrypted_dns`` - (on by default) when a device looks one of those host names up,
  raise ONE alert per device per day.  Works whether or not blocking is on.

Defaults, and why they differ between new and upgraded installs
---------------------------------------------------------------
Blocking the canaries changes how apps the household already uses behave (iCloud Private
Relay stops working on the home network; Firefox stops using DNS-over-HTTPS), so an
*upgrade* must never switch that on silently: upgrades get ``false``.  A brand-new install
has nothing to disturb, so it gets ``true``.  The difference is decided exactly once, by
``seed_defaults()`` which ``models.init_db`` calls on every start: when the setting is
absent, the database is a new install only if it has no devices, no DNS traffic, no alerts
and no household settings at all.  The chosen value is written to the settings table
right away, so it can never flip later (an install that gains devices afterwards keeps
``true``; an upgrade keeps ``false`` until the household turns it on).
``block_public_doh`` is off everywhere; ``detect_encrypted_dns`` is on everywhere (an
alert is information, not a behaviour change).  Call ``seed_defaults`` before anything else
in ``init_db`` writes default settings, or a new install would look like an upgrade.

Home Radar's own upstream forwarding is unaffected: it connects to resolver *IP addresses*
(``config.DNS_UPSTREAMS``, validated in ``DNSProxy._upstreams``) and never looks a host name
up through the client path, which is the only place ``stage()`` runs.

Public encrypted-DNS resolver host names (blocked together with all their sub-domains):

    Google          dns.google, dns64.dns.google
    Cloudflare      cloudflare-dns.com, mozilla.cloudflare-dns.com, one.one.one.one
                    (also security./family. variants)
    Quad9           dns.quad9.net, dns9/dns10/dns11.quad9.net
    OpenDNS         doh.opendns.com, dns.opendns.com
    NextDNS         dns.nextdns.io (and every sub-domain)
    AdGuard         dns.adguard-dns.com, dns.adguard.com
    CleanBrowsing   doh.cleanbrowsing.org
    DNS.SB          doh.dns.sb, dns.sb
    Mullvad         doh.mullvad.net, dns.mullvad.net
    LibreDNS        doh.libredns.gr
    Switch (CH)     dns.switch.ch
    China           doh.pub, dns.alidns.com
"""
from __future__ import annotations

import logging
from typing import Any

from backend.dns import categories
from backend.dns.decision import BLOCK, Decision, QueryContext

logger = logging.getLogger("homeradar.dns.bypass")

SETTING_CANARIES = "block_bypass_canaries"
SETTING_PUBLIC_DOH = "block_public_doh"
SETTING_DETECT = "detect_encrypted_dns"
# Records why the canary default is what it is: new_install | upgrade | chosen.
SETTING_ORIGIN = "block_bypass_canaries_origin"
_SETTING_KEYS = (SETTING_CANARIES, SETTING_PUBLIC_DOH, SETTING_DETECT, SETTING_ORIGIN)

# Sub-domains match too.
CANARIES: tuple[str, ...] = (
    "use-application-dns.net",   # Firefox DNS-over-HTTPS canary
    "mask.icloud.com",           # iCloud Private Relay canary
    "mask-h2.icloud.com",        # iCloud Private Relay canary (HTTP/2)
)

PUBLIC_RESOLVERS: tuple[str, ...] = (
    "dns.google", "dns64.dns.google",
    "cloudflare-dns.com", "mozilla.cloudflare-dns.com", "security.cloudflare-dns.com",
    "family.cloudflare-dns.com", "one.one.one.one",
    "dns.quad9.net", "dns9.quad9.net", "dns10.quad9.net", "dns11.quad9.net",
    "doh.opendns.com", "dns.opendns.com",
    "dns.nextdns.io",
    "dns.adguard-dns.com", "dns.adguard.com",
    "doh.cleanbrowsing.org",
    "doh.dns.sb", "dns.sb",
    "doh.mullvad.net", "dns.mullvad.net",
    "doh.libredns.gr",
    "dns.switch.ch",
    "doh.pub", "dns.alidns.com",
)

_CANARY_SET = frozenset(CANARIES)
_RESOLVER_SET = frozenset(PUBLIC_RESOLVERS)

ALERT_TITLE = "This device may be using its own encrypted DNS"
TRIED_TITLE = "This device tried to use its own encrypted DNS"
_USING = (
    "This device may be using its own encrypted DNS, which skips Home Radar's "
    "protection. To fix it, turn off 'Secure DNS', 'Private DNS' or 'DNS over "
    "HTTPS' in the browser or in the device's network settings, or turn on "
    "blocking of public encrypted DNS in Home Radar."
)
_TRIED = (
    "This device looked for its own encrypted DNS, which would skip Home Radar's "
    "protection. Home Radar did not let it through, so there is nothing you need to do."
)
ALERT_WINDOW_MINUTES = 24 * 60
ALERT_KEY = "encrypted-dns-bypass"

DEFAULT_REASONS = {
    "new_install": (
        "On for this new install: it makes Firefox and Apple devices keep using Home "
        "Radar's protection instead of their own private DNS."
    ),
    "upgrade": (
        "Off because Home Radar was already in use: turning it on can stop iCloud Private "
        "Relay and Firefox's built-in secure DNS working on your home network, so we "
        "leave that choice to you."
    ),
    "chosen": "You chose this setting.",
}


def _walk(domain: str, names: frozenset[str]) -> str | None:
    """The entry of ``names`` that ``domain`` equals or is a sub-domain of, else None."""
    labels = (domain or "").strip().lower().rstrip(".").split(".")
    for i in range(len(labels)):
        parent = ".".join(labels[i:])
        if parent in names:
            return parent
    return None


def match_canary(domain: str) -> str | None:
    return _walk(domain, _CANARY_SET)


def match_resolver(domain: str) -> str | None:
    return _walk(domain, _RESOLVER_SET)


def setting_on(settings: dict, key: str, default: bool) -> bool:
    value = settings.get(key)
    if value is None:
        return default
    return str(value).strip().lower() in ("true", "1", "yes", "on")


def stage(ctx: QueryContext) -> Decision | None:
    """Decision step 7: NXDOMAIN for bypass canaries / public encrypted-DNS resolvers."""
    settings = ctx.settings or {}
    if setting_on(settings, SETTING_CANARIES, False):
        rule = match_canary(ctx.domain)
        if rule:
            return Decision(
                BLOCK, categories.BYPASS,
                "stops this device switching to its own private DNS",
                "bypass protection", rule, code="private_dns",
            )
    if setting_on(settings, SETTING_PUBLIC_DOH, False):
        rule = match_resolver(ctx.domain)
        if rule:
            return Decision(
                BLOCK, categories.BYPASS,
                "public encrypted DNS service (would skip Home Radar's protection)",
                "bypass protection", rule, code="private_dns",
            )
    return None


# Decision codes that are about the website itself, so they stop it tomorrow as well. After a
# pause or a bedtime the same lookup gets through.
_STAYS_CLOSED = frozenset({"private_dns", "own_block", "list"})


def detect(conn: Any, device: dict | None, domain: str, decision: Decision | None = None) -> int | None:
    """Raise at most one alert per device per day when it looks up a public encrypted-DNS resolver.

    The alert has its own ``alert_key`` (not one derived from the title), and the rule is:

    * while the alert is still open, repeats only refresh it (last seen, count), however
      old it is, so a device never collects a pile of these;
    * after the household resolves it, the device is not flagged again until
      ``ALERT_WINDOW_MINUTES`` (one day) after that alert was raised. Browsers look these
      names up constantly, so without this a resolved alert would come straight back.

    ``decision``: what the lookup got. One that a rule about this website stopped is told as an
    attempt, "nothing you need to do". When a later one gets through, that is news: an open
    alert then says so, and one the household has put away does not keep it quiet. One that only
    a pause, a bedtime or another state of the device stopped is not told at all: the next one
    after it gets through, and is.

    Canary lookups alone are only probes and never alert.  Returns the new alert's id, or None.
    """
    if not device or match_resolver(domain) is None or match_canary(domain):
        return None
    blocked = decision is not None and decision.blocked
    if decision is not None and blocked and decision.code not in _STAYS_CLOSED:
        return None
    from backend.db import models
    from backend.db.timeutil import cutoff_iso

    if not setting_on(models.get_settings(conn), SETTING_DETECT, True):
        return None
    legacy_key = models.derive_alert_key(ALERT_TITLE)  # alerts raised before the explicit key
    latest = conn.execute(
        """SELECT id, title, is_resolved, created_at, alert_key FROM alerts
           WHERE device_id = ? AND alert_key IN (?, ?)
           ORDER BY is_resolved ASC, created_at DESC LIMIT 1""",
        (device["id"], ALERT_KEY, legacy_key),
    ).fetchone()
    if latest is not None:
        if not latest["is_resolved"]:
            if latest["alert_key"] != ALERT_KEY:
                conn.execute("UPDATE alerts SET alert_key = ? WHERE id = ?", (ALERT_KEY, latest["id"]))
            if latest["title"] == TRIED_TITLE and not blocked:
                conn.execute(
                    "UPDATE alerts SET title = ?, description = ? WHERE id = ?",
                    (ALERT_TITLE, _USING, latest["id"]),
                )
        elif latest["created_at"] >= cutoff_iso(minutes=ALERT_WINDOW_MINUTES) and (
            blocked or latest["title"] != TRIED_TITLE
        ):
            return None
    return models.create_alert_once(
        conn,
        device_id=device["id"],
        severity="info",
        title=TRIED_TITLE if blocked else ALERT_TITLE,
        description=_TRIED if blocked else _USING,
        alert_key=ALERT_KEY,
    )


def seed_defaults(conn: Any) -> str:
    """Persist ``block_bypass_canaries`` once: 'true' for a new install, 'false' for an upgrade.

    Returns the stored value.  Idempotent: an existing value is never changed.
    """
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (SETTING_CANARIES,)).fetchone()
    if row is not None:
        return str(row[0])
    marks = ",".join("?" for _ in _SETTING_KEYS)
    used = (
        conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]
        or conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0]
        or conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        or conn.execute(
            f"SELECT COUNT(*) FROM settings WHERE key NOT IN ({marks})", _SETTING_KEYS  # nosec B608
        ).fetchone()[0]
    )
    value = "false" if used else "true"
    conn.executemany(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, datetime('now'))",
        [(SETTING_CANARIES, value),
         (SETTING_ORIGIN, "upgrade" if used else "new_install")],
    )
    return value
