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
    HaGeZi threat intelligence feeds (medium)    GPL-3.0
    https://raw.githubusercontent.com/hagezi/dns-blocklists/main/wildcard/tif.medium-onlydomains.txt
    (The abuse.ch URLhaus host file used to be listed here. Since 21 October 2026 abuse.ch
    exports answer 410 Gone without a personal Auth-Key, so an unattended appliance cannot
    fetch it. HaGeZi's feed already includes URLhaus.)
Ads & trackers
    StevenBlack/hosts (community list, config)   MIT
    OISD big (community list, config)            GPL-3.0 according to the OISD project;
                                                 check https://oisd.nl before redistributing
Adult content
    HaGeZi NSFW list                             GPL-3.0
    https://raw.githubusercontent.com/hagezi/dns-blocklists/main/wildcard/nsfw-onlydomains.txt
    StevenBlack/hosts porn extension (clefspeare13)   MIT (repository licence)
    https://raw.githubusercontent.com/StevenBlack/hosts/master/extensions/porn/clefspeare13/hosts
Gambling
    HaGeZi gambling list (medium)                GPL-3.0
    https://raw.githubusercontent.com/hagezi/dns-blocklists/main/wildcard/gambling.medium-onlydomains.txt
    StevenBlack/hosts gambling extension (Sinfonietta)   MIT (repository licence)
    https://raw.githubusercontent.com/StevenBlack/hosts/master/extensions/gambling/sinfonietta/hosts
Social media
    HaGeZi social networks list                  GPL-3.0
    https://raw.githubusercontent.com/hagezi/dns-blocklists/main/wildcard/social-onlydomains.txt
Gaming, Streaming
    Built-in curated list of major services only (no freely licensed list we could verify).

Built-in sets are plain facts (public domain names of well-known services) written for
this project. Downloaded lists keep their own licence; ``SOURCES`` is the single table
the API reports from.

Every address above answered 200 with a parseable list on 2026-12-08. HaGeZi's plain
``domains/`` folder no longer exists; the ``wildcard/*-onlydomains.txt`` files are the
same lists as one registrable domain per line, which suits the suffix matching used
here. The ``medium`` threat and gambling variants are used on purpose: the full ones
hold about 820,000 and 700,000 domains (roughly 80 MB of memory each), the medium ones
about 260,000 and 115,000 (roughly 23 MB and 11 MB).
"""
from __future__ import annotations

import heapq
import json
import logging
import os
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from backend import config
from backend.dns import categories as cat
from backend.dns import blocklists as _bl
from backend.dns.blocklists import (
    UnsafeListError,
    UpdateResult,
    _file_stamp,
    fetch_list_text,
    friendly_update_error,
    parse_blocklist,
    query_suffixes,
    too_small_to_swap,
)

logger = logging.getLogger("homeradar.dns.categories")

SETTING_KEY = "protection_categories"
MAX_DOWNLOAD_BYTES = 30_000_000   # per source; bigger files are rejected, not truncated
DOWNLOAD_TIMEOUT = 30
MODES = ("on", "off")

_HAGEZI = "https://raw.githubusercontent.com/hagezi/dns-blocklists/main/wildcard/"
_STEVENBLACK = "https://raw.githubusercontent.com/StevenBlack/hosts/master/extensions/"


@dataclass(frozen=True)
class Source:
    url: str
    licence: str


SOURCES: dict[str, list[Source]] = {
    cat.THREAT: [
        Source(_HAGEZI + "tif.medium-onlydomains.txt",
               "GPL-3.0 (HaGeZi threat intelligence feeds)"),
    ],
    cat.ADS_TRACKERS: [],  # the merged community list (config.BLOCKLIST_URLS) fills this role
    cat.ADULT: [
        Source(_HAGEZI + "nsfw-onlydomains.txt", "GPL-3.0 (HaGeZi)"),
        Source(_STEVENBLACK + "porn/clefspeare13/hosts", "MIT (StevenBlack/hosts repository)"),
    ],
    cat.GAMBLING: [
        Source(_HAGEZI + "gambling.medium-onlydomains.txt", "GPL-3.0 (HaGeZi)"),
        Source(_STEVENBLACK + "gambling/sinfonietta/hosts", "MIT (StevenBlack/hosts repository)"),
    ],
    cat.SOCIAL: [Source(_HAGEZI + "social-onlydomains.txt", "GPL-3.0 (HaGeZi)")],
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


def save_household_choice(conn, category: str, enabled: bool) -> bool:
    """Switch one category for the home and return what it was before.

    All the switches share one setting, so the write lock is taken before reading it:
    two browsers changing different switches at the same moment both keep their change.
    """
    from backend.db import models

    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    choices = household_choices(models.get_settings(conn))
    before = choices[category]
    choices[category] = enabled
    models.set_settings(conn, {SETTING_KEY: json.dumps(
        {c: choices[c] for c in ORDER if c != cat.THREAT}
    )})
    return before


def device_modes(conn, device_id: int | None) -> dict[str, str]:
    if device_id is None:
        return {}
    rows = conn.execute(
        "SELECT category, mode FROM device_category_overrides WHERE device_id = ?", (device_id,)
    ).fetchall()
    return {row["category"]: row["mode"] for row in rows if row["mode"] in MODES}


def all_device_modes(conn) -> dict[int, dict[str, str]]:
    """``device_modes`` for every device that has any, in one query."""
    found: dict[int, dict[str, str]] = {}
    for row in conn.execute("SELECT device_id, category, mode FROM device_category_overrides").fetchall():
        if row["mode"] in MODES:
            found.setdefault(row["device_id"], {})[row["category"]] = row["mode"]
    return found


def set_device_mode(conn, device_id: int, category: str, mode: str | None) -> None:
    """Store a device's own override; ``None`` goes back to following the household.

    The row is the device's own from here on, so any note that a family profile wrote it
    (``device_category_person``, see ``backend/category_choices.py``) is dropped.
    """
    conn.execute(
        "DELETE FROM device_category_person WHERE device_id = ? AND category = ?",
        (device_id, category),
    )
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
    """Fetch one list over HTTPS with the shared safeguards (see blocklists.fetch_list_text)."""
    return fetch_list_text(url, timeout=timeout, max_bytes=max_bytes)


class CategoryManager:
    """One domain set per category, with per-household and per-device switches."""

    def __init__(self, directory: Path | None = None):
        self.directory = Path(directory) if directory else Path(config.DATA_DIR) / "categories"
        self._lock = threading.RLock()
        self._downloaded: dict[str, frozenset[str]] = {c: frozenset() for c in ORDER}
        self._domains: dict[str, frozenset[str]] = {}
        self._settings_cache: tuple[str | None, dict[str, bool]] = (None, {})
        self._stamps: dict[str, tuple[int, int] | None] = {}
        self._next_check = 0.0
        self._reloading = False
        self._listed_under: dict[tuple[str, frozenset[str]], tuple[frozenset[str], list[str]]] = {}
        self._update_lock = threading.Lock()
        self._update_generation = 0
        self._last_results: list[UpdateResult] | None = None
        for category in ORDER:
            self.load(category)

    # -- storage
    def _path(self, category: str) -> Path:
        return self.directory / f"{category}.txt"

    def load(self, category: str) -> int:
        path = self._path(category)
        downloaded: frozenset[str] = frozenset()
        stamp = _file_stamp(path)
        if stamp is not None:
            downloaded = frozenset(parse_blocklist(path.read_text(errors="replace")))
        with self._lock:
            self._downloaded[category] = downloaded
            self._domains[category] = downloaded | _builtin(category)
            self._stamps[category] = stamp
        return len(downloaded)

    def downloaded_count(self, category: str) -> int:
        """Domains from the downloaded list only (0 when it has never been fetched)."""
        with self._lock:
            return len(self._downloaded.get(category, ()))

    def file_age_seconds(self, category: str) -> float | None:
        stamp = _file_stamp(self._path(category))
        return None if stamp is None else max(0.0, time.time() - stamp[0] / 1e9)

    def reload_if_changed(self) -> list[str]:
        """Re-read any category file another process rewrote. Safe against ``replace``."""
        reloaded: list[str] = []
        for category in ORDER:
            path = self._path(category)
            stamp = _file_stamp(path)
            with self._lock:
                if stamp is None or stamp == self._stamps.get(category):
                    continue
                expected = self._stamps.get(category)
            downloaded = frozenset(parse_blocklist(path.read_text(errors="replace")))
            with self._lock:
                if self._stamps.get(category) != expected:
                    continue
                self._downloaded[category] = downloaded
                self._domains[category] = downloaded | _builtin(category)
                self._stamps[category] = stamp
            reloaded.append(category)
        return reloaded

    def _reload_worker(self) -> None:
        try:
            self.reload_if_changed()
        except Exception:
            logger.exception("Category list reload failed")
        finally:
            self._reloading = False

    def _maybe_reload(self) -> None:
        now = time.monotonic()
        if now < self._next_check:
            return
        self._next_check = now + _bl.RELOAD_CHECK_SECONDS
        if self._reloading:
            return
        for category in ORDER:
            stamp = _file_stamp(self._path(category))
            if stamp is not None and stamp != self._stamps.get(category):
                self._reloading = True
                threading.Thread(target=self._reload_worker, daemon=True).start()
                return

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
            self._stamps[category] = _file_stamp(self._path(category))

    def count(self, category: str) -> int:
        with self._lock:
            return len(self._domains.get(category, ()))

    def listed_under(self, category: str, parents: frozenset[str]) -> list[str]:
        """Names on a list that are one of ``parents`` or sit below one. Looks through the
        whole list, so it is only for pages, and the result is kept until the list changes."""
        with self._lock:
            domains = self._domains.get(category, frozenset())
            kept = self._listed_under.get((category, parents))
        if kept is not None and kept[0] is domains:
            return kept[1]
        below = tuple(f".{parent}" for parent in parents)
        found = sorted(name for name in domains if name in parents or name.endswith(below))
        with self._lock:
            self._listed_under = {(category, parents): (domains, found)}
        return found

    def sample_domains(self, category: str, limit: int = 3) -> list[str]:
        """A few listed domains (stable order), for self-tests."""
        with self._lock:
            return heapq.nsmallest(limit, self._domains.get(category, ()))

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
        self._maybe_reload()
        with self._lock:
            domains = self._domains.get(category, frozenset())
        for candidate in query_suffixes(domain):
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
        """Categories worth downloading: malware plus anything switched on anywhere.

        That includes a person without devices yet: the list is there when they get one."""
        wanted = [cat.THREAT]
        settings: dict[str, str] = {}
        overridden: set[str] = set()
        if conn is not None:
            from backend.db import models

            settings = models.get_settings(conn)
            overridden = {
                row["category"] for row in conn.execute(
                    """SELECT category FROM device_category_overrides WHERE mode = 'on'
                       UNION SELECT category FROM person_category_choices WHERE mode = 'on'"""
                ).fetchall()
            }
        choices = household_choices(settings)
        for category in ORDER[1:]:
            if (choices[category] or category in overridden) and SOURCES.get(category):
                wanted.append(category)
        return wanted

    def update(self, categories: list[str] | None = None, timeout: float = DOWNLOAD_TIMEOUT,
               force: bool = False) -> list[UpdateResult]:
        """Download each requested category. A failed, empty or suspiciously small
        download keeps the old list. Concurrent callers are serialised."""
        generation = self._update_generation
        with self._update_lock:
            if self._update_generation != generation and self._last_results is not None:
                return list(self._last_results)
            results = self._update(categories, timeout, force)
            self._last_results = results
            self._update_generation += 1
        return list(results)

    def _update(self, categories: list[str] | None, timeout: float, force: bool
                ) -> list[UpdateResult]:
        results: list[UpdateResult] = []
        for category in categories or [c for c in ORDER if SOURCES.get(c)]:
            merged: set[str] = set()
            category_results: list[UpdateResult] = []
            for source in SOURCES.get(category, []):
                try:
                    domains = parse_blocklist(_download(source.url, timeout=timeout))
                    if not domains:
                        raise UnsafeListError(
                            "the downloaded list was empty",
                            "That list had no usable entries, so it was ignored.",
                        )
                    merged |= domains
                    category_results.append(UpdateResult(source.url, len(domains), "ok"))
                except Exception as exc:
                    logger.warning("Category list update failed for %s: %s", source.url, exc)
                    category_results.append(UpdateResult(
                        source.url, 0, "error", str(exc)[:500],
                        friendly_update_error(source.url, exc),
                    ))
            if merged:
                previous = self.downloaded_count(category)
                if any(r.status != "ok" for r in category_results):
                    with self._lock:
                        merged |= self._downloaded.get(category, frozenset())
                elif not force and too_small_to_swap(previous, len(merged)):
                    note = (f"new list has {len(merged):,} domains, far fewer than the "
                            f"{previous:,} we already have")
                    logger.warning("Category list update refused: %s", note)
                    category_results = [UpdateResult(
                        r.source, 0, "error", note,
                        "The new list looked far smaller than the current one, so we kept "
                        "the current one.") for r in category_results]
                    results.extend(category_results)
                    continue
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
