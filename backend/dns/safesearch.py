"""SafeSearch and YouTube Restricted Mode (pipeline step 9).

Search engines and YouTube publish special hostnames that serve the same site with
explicit results filtered out.  We make a device's lookups for the normal hostname
resolve through one of those (a DNS CNAME), so it works for every browser and app
without installing anything.

Settings (all default off, i.e. today's behaviour):
  household:  ``safesearch_enabled`` ("1"/"0") and ``youtube_restricted`` (off|moderate|strict)
              in the settings table
  per device: row in ``device_safesearch_overrides``; a NULL column means "follow the household"

Answering (``answer``): A/AAAA get a CNAME to the safe hostname plus that hostname's
addresses.  HTTPS/SVCB (types 65/64) get NOERROR with no answer (NODATA): an HTTPS record
for the original name could carry address hints that let a browser skip the CNAME, and
returning the target's own HTTPS record would describe the wrong host.  NODATA is the
safer choice; browsers simply fall back to A/AAAA, which we rewrite.  Any other type is
resolved normally.  If the safe hostname cannot be resolved the answer is SERVFAIL, never
the unrestricted address.
"""
from __future__ import annotations

import logging

from dnslib import CNAME, DNSRecord, QTYPE, RCODE, RR

from backend import config
from backend.dns.decision import REWRITE, Decision, QueryContext

logger = logging.getLogger("homeradar.dns.safesearch")

YOUTUBE_LEVELS = ("off", "moderate", "strict")
MAX_REWRITE_TTL = 300
_TRUE = {"1", "true", "yes", "on"}

# google.<tld> search domains (www.google.<tld> and bare google.<tld>).
_GOOGLE_TLDS = (
    "com", "co.uk", "co.in", "co.jp", "co.kr", "co.za", "co.nz", "co.il", "co.th", "co.id",
    "com.au", "com.br", "com.mx", "com.ar", "com.tr", "com.sg", "com.hk", "com.tw", "com.ph",
    "com.pk", "com.eg", "com.ng", "com.ua", "com.sa", "com.my", "com.vn", "com.co", "com.pe",
    "ca", "de", "fr", "es", "it", "nl", "be", "ch", "at", "se", "no", "dk", "fi", "pl", "pt",
    "ie", "gr", "cz", "hu", "ro", "bg", "sk", "hr", "rs", "si", "lt", "lv", "ee", "ru", "ua",
    "cl", "ae", "ps", "by", "kz", "lk", "is", "lu",
)
GOOGLE_TARGET = "forcesafesearch.google.com"
BING_TARGET = "strict.bing.com"
DDG_TARGET = "safe.duckduckgo.com"
YOUTUBE_STRICT = "restrict.youtube.com"
YOUTUBE_MODERATE = "restrictmoderate.youtube.com"

_SEARCH_HOSTS: dict[str, tuple[str, str]] = {}  # host -> (provider, target)
for _tld in _GOOGLE_TLDS:
    _SEARCH_HOSTS[f"www.google.{_tld}"] = ("google", GOOGLE_TARGET)
    _SEARCH_HOSTS[f"google.{_tld}"] = ("google", GOOGLE_TARGET)
_SEARCH_HOSTS["www.bing.com"] = ("bing", BING_TARGET)
_SEARCH_HOSTS["duckduckgo.com"] = ("duckduckgo", DDG_TARGET)
_SEARCH_HOSTS["www.duckduckgo.com"] = ("duckduckgo", DDG_TARGET)

_YOUTUBE_HOSTS = frozenset({
    "www.youtube.com", "m.youtube.com", "youtubei.googleapis.com",
    "youtube.googleapis.com", "www.youtube-nocookie.com",
})


def is_rewritten_host(domain: str) -> bool:
    domain = domain.rstrip(".").lower()
    return domain in _SEARCH_HOSTS or domain in _YOUTUBE_HOSTS


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in _TRUE


def _device_override(ctx: QueryContext) -> tuple[int | None, str | None]:
    device_id = (ctx.device or {}).get("id")
    if device_id is None:
        return None, None
    sql = ("SELECT safesearch, youtube_restricted FROM device_safesearch_overrides "
           "WHERE device_id = ?")
    try:
        if ctx.conn is not None:
            row = ctx.conn.execute(sql, (device_id,)).fetchone()
        else:
            from backend.db import models

            with models.get_conn(config.DB_PATH) as conn:
                row = conn.execute(sql, (device_id,)).fetchone()
    except Exception:
        logger.warning("Could not read SafeSearch override for device %s", device_id,
                       exc_info=True)
        return None, None
    if row is None:
        return None, None
    return row[0], row[1]


def effective_settings(ctx: QueryContext) -> tuple[bool, str]:
    """(SafeSearch on?, YouTube level) for this lookup: device override, else household."""
    safesearch = _truthy(ctx.settings.get("safesearch_enabled"))
    youtube = (ctx.settings.get("youtube_restricted") or "off").strip().lower()
    device_safe, device_youtube = _device_override(ctx)
    if device_safe is not None:
        safesearch = bool(device_safe)
    if device_youtube is not None:
        youtube = device_youtube
    if youtube not in YOUTUBE_LEVELS:
        youtube = "off"
    return safesearch, youtube


def stage(ctx: QueryContext) -> Decision | None:
    domain = ctx.domain.rstrip(".").lower()
    search = _SEARCH_HOSTS.get(domain)
    is_youtube = domain in _YOUTUBE_HOSTS
    if search is None and not is_youtube:
        return None  # cheap exit: no database access for ordinary domains
    safesearch, youtube = effective_settings(ctx)
    if search is not None:
        if not safesearch:
            return None
        provider, target = search
    else:
        if youtube == "off":
            return None
        provider = "youtube"
        target = YOUTUBE_STRICT if youtube == "strict" else YOUTUBE_MODERATE
    return Decision(
        action=REWRITE, category=None, reason="SafeSearch", source="safesearch",
        matched_rule=domain, rewrite={"cname": target, "provider": provider},
    )


# ---------------------------------------------------------------- answering

def _servfail(payload: bytes) -> bytes:
    reply = DNSRecord.parse(payload).reply()
    reply.header.rcode = RCODE.SERVFAIL
    return reply.pack()


def answer(proxy, payload: bytes, decision: Decision) -> bytes | None:
    """Build the rewritten reply for a REWRITE decision; None = resolve the original normally."""
    target = (decision.rewrite or {}).get("cname")
    if not target:
        return None
    request = DNSRecord.parse(payload)
    question = request.q
    qtype = question.qtype
    if qtype in (QTYPE.HTTPS, QTYPE.SVCB):
        return request.reply().pack()  # NOERROR, empty answer (NODATA)
    if qtype not in (QTYPE.A, QTYPE.AAAA):
        return None

    # Distinct key namespace (and the target is part of it) so a rewritten answer can
    # never be served once the feature is off, or when strict/moderate changes.
    key = ("safesearch", target, *_key(question))
    cached = proxy.cache.get(key, request.header.id)
    if cached:
        return cached

    try:
        upstream = DNSRecord.parse(
            proxy._resolve(DNSRecord.question(target, QTYPE[qtype]).pack())
        )
    except Exception:
        logger.warning("SafeSearch: could not resolve %s", target, exc_info=True)
        return _servfail(payload)
    if upstream.header.rcode != RCODE.NOERROR:
        return _servfail(payload)

    records = [r for r in upstream.rr if r.rtype in (QTYPE.A, QTYPE.AAAA, QTYPE.CNAME)]
    if not any(r.rtype == qtype for r in records):
        # NODATA for this family at the target (e.g. no AAAA): still never leak the original.
        records = [r for r in records if r.rtype == QTYPE.CNAME]
    ttl = min([MAX_REWRITE_TTL, *(r.ttl for r in records)])
    reply = request.reply()
    reply.header.ra = 1
    reply.add_answer(RR(question.qname, QTYPE.CNAME, rdata=CNAME(target), ttl=ttl))
    for record in records:
        record.ttl = ttl
        reply.add_answer(record)
    packed = reply.pack()
    proxy.cache.put(key, packed)
    return packed


def _key(question) -> tuple[str, int, int]:
    return str(question.qname).lower(), question.qtype, question.qclass
