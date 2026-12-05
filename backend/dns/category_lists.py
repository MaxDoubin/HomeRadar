"""Category blocking: malware, ads and trackers, adult, gambling, social, gaming, streaming.

Each category owns one set of domains, made of

* a small **built-in curated set** shipped in this file (or, for ads and trackers, the
  catalog in ``backend/insights/trackers.py``), so the feature works before anything is
  downloaded and when the internet is down, and
* an optional **downloaded list** per category, stored in ``DATA_DIR/categories/<id>.txt``
  and swapped in atomically, so a half-finished or failed download can never leave a
  category empty.

Malware & phishing (``threat``) is always on. Ads & trackers is on by default and every
other category is off until the household turns it on; a device can override the
household choice with ``on`` / ``off`` (``inherit`` = follow the household).

The older merged community list (``backend/dns/blocklists.py``: StevenBlack + OISD) keeps
working as an ads & trackers source; ``CategoryManager.gate`` makes it obey the same
switch.

Download sources and their terms (the lists are fetched on the user's own machine at
runtime; Home Radar does not bundle or redistribute them). Upstream file layouts change;
a missing file only shows up as "couldn't update" with the built-in set still working.

Malware & phishing
    URLhaus host file, abuse.ch                  CC0 1.0
    https://urlhaus.abuse.ch/downloads/hostfile/
    HaGeZi threat intelligence feeds             GPL-3.0
    https://raw.githubusercontent.com/hagezi/dns-blocklists/main/domains/tif.txt
Ads & trackers
    StevenBlack/hosts (community list, config)   MIT
    OISD big (community list, config)            GPL-3.0 according to the OISD project;
                                                 check https://oisd.nl before redistributing
Adult content
    HaGeZi NSFW list                             GPL-3.0
    https://raw.githubusercontent.com/hagezi/dns-blocklists/main/domains/nsfw.txt
    StevenBlack/hosts porn extension (clefspeare13)   MIT (repository licence)
    https://raw.githubusercontent.com/StevenBlack/hosts/master/extensions/porn/clefspeare13/hosts
Gambling
    HaGeZi gambling list                         GPL-3.0
    https://raw.githubusercontent.com/hagezi/dns-blocklists/main/domains/gambling.txt
    StevenBlack/hosts gambling extension         MIT (repository licence)
    https://raw.githubusercontent.com/StevenBlack/hosts/master/extensions/gambling/hosts
Social media
    HaGeZi social networks list                  GPL-3.0
    https://raw.githubusercontent.com/hagezi/dns-blocklists/main/domains/social.txt
Gaming, Streaming
    Built-in curated list of major services only (no freely licensed list we could verify).

Built-in sets are plain facts (public domain names of well-known services) written for
this project. Downloaded lists keep their own licence; ``SOURCES`` is the single table
the API reports from.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from backend import config
from backend.dns import categories as cat
from backend.dns.blocklists import (
    UpdateResult,
    _validated_https_url,
    friendly_update_error,
    normalize_domain,
    parse_blocklist,
)
from backend.tls import https_context as _https_context

logger = logging.getLogger("homeradar.dns.categories")

SETTING_KEY = "protection_categories"
MAX_DOWNLOAD_BYTES = 30_000_000   # per source; bigger files are rejected, not truncated
DOWNLOAD_TIMEOUT = 30
MODES = ("on", "off")

_HAGEZI = "https://raw.githubusercontent.com/hagezi/dns-blocklists/main/domains/"
_STEVENBLACK = "https://raw.githubusercontent.com/StevenBlack/hosts/master/extensions/"


@dataclass(frozen=True)
class Source:
    url: str
    licence: str


SOURCES: dict[str, list[Source]] = {
    cat.THREAT: [
        Source("https://urlhaus.abuse.ch/downloads/hostfile/", "CC0 1.0 (abuse.ch URLhaus)"),
        Source(_HAGEZI + "tif.txt", "GPL-3.0 (HaGeZi threat intelligence feeds)"),
    ],
    cat.ADS_TRACKERS: [],  # the merged community list (config.BLOCKLIST_URLS) fills this role
    cat.ADULT: [
        Source(_HAGEZI + "nsfw.txt", "GPL-3.0 (HaGeZi)"),
        Source(_STEVENBLACK + "porn/clefspeare13/hosts", "MIT (StevenBlack/hosts repository)"),
    ],
    cat.GAMBLING: [
        Source(_HAGEZI + "gambling.txt", "GPL-3.0 (HaGeZi)"),
        Source(_STEVENBLACK + "gambling/hosts", "MIT (StevenBlack/hosts repository)"),
    ],
    cat.SOCIAL: [Source(_HAGEZI + "social.txt", "GPL-3.0 (HaGeZi)")],
    cat.GAMING: [],
    cat.STREAMING: [],
}

COMMUNITY_LICENCES = {
    "raw.githubusercontent.com/StevenBlack": "MIT (StevenBlack/hosts)",
    "big.oisd.nl": "GPL-3.0 per the OISD project (check https://oisd.nl)",
}

# Order matters: the first enabled category that lists a domain names the reason.
ORDER = (cat.THREAT, cat.ADS_TRACKERS, cat.ADULT, cat.GAMBLING, cat.SOCIAL, cat.GAMING,
         cat.STREAMING)

INFO: dict[str, dict] = {
    cat.THREAT: {
        "name": "Malware & phishing",
        "description": "Sites known to spread viruses or steal passwords. Always on.",
        "always_on": True,
    },
    cat.ADS_TRACKERS: {
        "name": "Ads & trackers",
        "description": "Advertising, tracking and spying-on-your-viewing-habits servers.",
        "always_on": False,
    },
    cat.ADULT: {
        "name": "Adult content",
        "description": "Pornography and other adult-only websites.",
        "always_on": False,
    },
    cat.GAMBLING: {
        "name": "Gambling",
        "description": "Online casinos, betting and poker sites.",
        "always_on": False,
    },
    cat.SOCIAL: {
        "name": "Social media",
        "description": "Facebook, Instagram, TikTok, Snapchat, X and similar apps.",
        "always_on": False,
    },
    cat.GAMING: {
        "name": "Gaming",
        "description": "Game stores and online game services such as Steam, Roblox and Xbox.",
        "always_on": False,
    },
    cat.STREAMING: {
        "name": "Streaming",
        "description": "Video and music streaming such as Netflix, YouTube and Spotify.",
        "always_on": False,
    },
}

DEFAULT_ENABLED = {cat.ADS_TRACKERS}


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_BUILTIN: dict[str, frozenset[str]] = {
    cat.THREAT: frozenset(),  # no honest static list of bad domains; comes from downloads
    cat.ADULT: _words(
        "pornhub.com xvideos.com xnxx.com xhamster.com redtube.com youporn.com onlyfans.com "
        "chaturbate.com stripchat.com spankbang.com"
    ),
    cat.GAMBLING: _words(
        "bet365.com draftkings.com fanduel.com williamhill.com paddypower.com betfair.com "
        "pokerstars.com 888casino.com ladbrokes.com betway.com stake.com unibet.com bovada.lv"
    ),
    cat.SOCIAL: _words(
        "facebook.com fbcdn.net instagram.com cdninstagram.com threads.net tiktok.com "
        "tiktokv.com tiktokcdn.com twitter.com x.com twimg.com snapchat.com sc-cdn.net "
        "reddit.com redd.it redditmedia.com redditstatic.com pinterest.com pinimg.com "
        "linkedin.com tumblr.com bsky.app discord.com discordapp.com"
    ),
    cat.GAMING: _words(
        "steampowered.com steamcommunity.com steamstatic.com epicgames.com fortnite.com "
        "roblox.com rbxcdn.com minecraft.net mojang.com xboxlive.com xbox.com playstation.com "
        "playstation.net nintendo.com nintendo.net ea.com riotgames.com leagueoflegends.com "
        "blizzard.com battle.net twitch.tv"
    ),
    cat.STREAMING: _words(
        "netflix.com nflxvideo.net nflximg.net nflxext.com nflxso.net disneyplus.com "
        "disney-plus.net dssott.com hulu.com hulustream.com primevideo.com aiv-cdn.net "
        "max.com hbomax.com peacocktv.com paramountplus.com crunchyroll.com youtube.com "
        "youtu.be googlevideo.com ytimg.com spotify.com scdn.co"
    ),
}


def _builtin(category: str) -> frozenset[str]:
    if category == cat.ADS_TRACKERS:
        from backend.insights.trackers import TRACKERS

        return frozenset(TRACKERS)
    return _BUILTIN.get(category, frozenset())


# --- settings and per-device choices ------------------------------------------------

def household_choices(settings: dict[str, str] | None) -> dict[str, bool]:
    """Household on/off per category from the settings table (defaults applied)."""
    choices = {c: c in DEFAULT_ENABLED for c in ORDER}
    try:
        stored = json.loads((settings or {}).get(SETTING_KEY) or "{}")
    except (TypeError, ValueError):
        stored = {}
    if isinstance(stored, dict):
        for key, value in stored.items():
            if key in choices and isinstance(value, bool):
                choices[key] = value
    choices[cat.THREAT] = True
    return choices


def save_household_choice(conn, category: str, enabled: bool) -> None:
    from backend.db import models

    choices = household_choices(models.get_settings(conn))
    choices[category] = enabled
    models.set_settings(conn, {SETTING_KEY: json.dumps(
        {c: choices[c] for c in ORDER if c != cat.THREAT}
    )})


def device_modes(conn, device_id: int | None) -> dict[str, str]:
    if device_id is None:
        return {}
    rows = conn.execute(
        "SELECT category, mode FROM device_category_overrides WHERE device_id = ?", (device_id,)
    ).fetchall()
    return {row["category"]: row["mode"] for row in rows if row["mode"] in MODES}


def set_device_mode(conn, device_id: int, category: str, mode: str | None) -> None:
    """Store a per-device override; ``None`` goes back to following the household."""
    if mode is None:
        conn.execute(
            "DELETE FROM device_category_overrides WHERE device_id = ? AND category = ?",
            (device_id, category),
        )
    else:
        conn.execute(
            """INSERT INTO device_category_overrides (device_id, category, mode)
               VALUES (?, ?, ?)
               ON CONFLICT(device_id, category) DO UPDATE SET mode = excluded.mode""",
            (device_id, category, mode),
        )


# --- the manager ---------------------------------------------------------------------

def _download(url: str, timeout: float = DOWNLOAD_TIMEOUT,
              max_bytes: int = MAX_DOWNLOAD_BYTES) -> str:
    """Fetch one list over HTTPS. Raises on anything unsafe or too big."""
    safe_url = _validated_https_url(url)
    request = urllib.request.Request(
        safe_url, headers={"User-Agent": "HomeRadar/0.3 blocklist updater"}
    )
    with urllib.request.urlopen(  # nosec B310 - https only, validated above
        request, timeout=timeout, context=_https_context()
    ) as response:
        data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"list is larger than the {max_bytes // 1_000_000} MB safety limit")
    return data.decode("utf-8", "replace")


class CategoryManager:
    """One domain set per category, with per-household and per-device switches."""

    def __init__(self, directory: Path | None = None):
        self.directory = Path(directory) if directory else Path(config.DATA_DIR) / "categories"
        self._lock = threading.RLock()
        self._downloaded: dict[str, frozenset[str]] = {c: frozenset() for c in ORDER}
        self._domains: dict[str, frozenset[str]] = {}
        self._settings_cache: tuple[str | None, dict[str, bool]] = (None, {})
        for category in ORDER:
            self.load(category)

    # -- storage
    def _path(self, category: str) -> Path:
        return self.directory / f"{category}.txt"

    def load(self, category: str) -> int:
        path = self._path(category)
        downloaded: frozenset[str] = frozenset()
        if path.exists():
            downloaded = frozenset(parse_blocklist(path.read_text(errors="replace")))
        with self._lock:
            self._downloaded[category] = downloaded
            self._domains[category] = downloaded | _builtin(category)
        return len(downloaded)

    def replace(self, category: str, domains: set[str]) -> None:
        """Atomically swap in a new downloaded list for one category."""
        self.directory.mkdir(parents=True, exist_ok=True)
        content = "\n".join(sorted(domains)) + "\n"
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=".category-", dir=self.directory, text=True
        )
        try:
            with os.fdopen(file_descriptor, "w") as handle:
                handle.write(content)
            Path(temporary_name).replace(self._path(category))
        finally:
            temporary = Path(temporary_name)
            if temporary.exists():
                temporary.unlink()
        with self._lock:
            self._downloaded[category] = frozenset(domains)
            self._domains[category] = frozenset(domains) | _builtin(category)

    def count(self, category: str) -> int:
        with self._lock:
            return len(self._domains.get(category, ()))

    # -- switches
    def enabled(self, category: str, ctx=None) -> bool:
        """Is ``category`` blocking for this lookup's device? (household + device override)"""
        if category == cat.THREAT:
            return True
        modes = getattr(ctx, "category_modes", None) or {}
        mode = modes.get(category)
        if mode == "on":
            return True
        if mode == "off":
            return False
        raw = (getattr(ctx, "settings", None) or {}).get(SETTING_KEY)
        with self._lock:
            cached_raw, choices = self._settings_cache
            if cached_raw != raw or not choices:
                choices = household_choices({SETTING_KEY: raw} if raw else None)
                self._settings_cache = (raw, choices)
        return choices.get(category, False)

    # -- matching
    def matched_rule(self, category: str, domain: str) -> str | None:
        normalized = normalize_domain(domain)
        if not normalized:
            return None
        labels = normalized.split(".")
        with self._lock:
            domains = self._domains.get(category, frozenset())
        for index in range(len(labels) - 1):
            candidate = ".".join(labels[index:])
            if candidate in domains:
                return candidate
        return None

    def match(self, domain: str, ctx=None):
        """First enabled category that lists ``domain`` as a BlockMatch, else None."""
        from backend.dns.decision import BlockMatch

        for category in ORDER:
            if not self.enabled(category, ctx):
                continue
            rule = self.matched_rule(category, domain)
            if rule is not None:
                return BlockMatch(category, INFO[category]["name"] + " list", rule)
        return None

    def sources(self) -> list:
        """Per-category block sources, malware first."""
        return [_CategorySource(self, category) for category in ORDER]

    def gate(self, community) -> _GatedCommunity:
        return _GatedCommunity(self, community)

    # -- downloads
    def wanted(self, conn=None) -> list[str]:
        """Categories worth downloading: malware plus anything switched on anywhere."""
        wanted = [cat.THREAT]
        settings: dict[str, str] = {}
        overridden: set[str] = set()
        if conn is not None:
            from backend.db import models

            settings = models.get_settings(conn)
            overridden = {
                row["category"] for row in conn.execute(
                    "SELECT DISTINCT category FROM device_category_overrides WHERE mode = 'on'"
                ).fetchall()
            }
        choices = household_choices(settings)
        for category in ORDER[1:]:
            if (choices[category] or category in overridden) and SOURCES.get(category):
                wanted.append(category)
        return wanted

    def update(self, categories: list[str] | None = None, timeout: float = DOWNLOAD_TIMEOUT
               ) -> list[UpdateResult]:
        """Download each requested category. A failed or empty download keeps the old list."""
        results: list[UpdateResult] = []
        for category in categories or [c for c in ORDER if SOURCES.get(c)]:
            merged: set[str] = set()
            category_results: list[UpdateResult] = []
            for source in SOURCES.get(category, []):
                try:
                    domains = parse_blocklist(_download(source.url, timeout=timeout))
                    if not domains:
                        raise ValueError("the downloaded list was empty")
                    merged |= domains
                    category_results.append(UpdateResult(source.url, len(domains), "ok"))
                except Exception as exc:
                    logger.warning("Category list update failed for %s: %s", source.url, exc)
                    category_results.append(UpdateResult(
                        source.url, 0, "error", str(exc)[:500],
                        friendly_update_error(source.url, exc),
                    ))
            if merged:
                if any(r.status != "ok" for r in category_results):
                    with self._lock:
                        merged |= self._downloaded.get(category, frozenset())
                self.replace(category, merged)
            results.extend(category_results)
        return results


class _CategorySource:
    wants_context = True

    def __init__(self, manager: CategoryManager, category: str):
        self.manager, self.category = manager, category

    def match(self, domain: str, ctx=None):
        from backend.dns.decision import BlockMatch

        if not self.manager.enabled(self.category, ctx):
            return None
        rule = self.manager.matched_rule(self.category, domain)
        if rule is None:
            return None
        return BlockMatch(self.category, INFO[self.category]["name"] + " list", rule)


class _GatedCommunity:
    """The merged community list, switched on and off with Ads & trackers."""

    wants_context = True

    def __init__(self, manager: CategoryManager, community):
        self.manager, self.community = manager, community

    def match(self, domain: str, ctx=None):
        if not self.manager.enabled(cat.ADS_TRACKERS, ctx):
            return None
        return self.community.match(domain)


def community_licence(url: str) -> str:
    for marker, licence in COMMUNITY_LICENCES.items():
        if marker in url:
            return licence
    return "unknown (check the list's website)"
