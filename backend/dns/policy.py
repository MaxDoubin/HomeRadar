"""Per-device DNS internet policy with custom domains and quiet-hour schedules."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.dns.blocklists import normalize_domain, query_suffixes

logger = logging.getLogger("homeradar.policy")


@dataclass(frozen=True)
class PolicyDecision:
    blocked: bool
    reason: str | None = None


def normalize_rule(entry: object) -> str | None:
    """Canonical form of one stored allow/block rule, or None if it is unusable.

    Rules are suffix rules: ``x.com`` covers ``x.com`` and everything under it. Older
    versions (and imported backups) could store the same intent as ``*.x.com`` or
    ``.x.com``; the API refuses those spellings now, but a rule saved before then must
    keep working instead of silently never matching (DNS-FZ-03), so they are read as
    the suffix rule they meant. Nothing is rewritten in the database: reading the
    rule tolerantly also covers restored backups and never destroys what was typed.
    """
    if not isinstance(entry, str):
        return None
    clean = normalize_domain(entry)
    if clean is not None:
        return clean
    text = entry.strip()
    if text.startswith("*."):
        return normalize_domain(text[2:])
    if text.startswith("."):
        return normalize_domain(text[1:])
    return None


def _entry_set(entries: object) -> set[str]:
    if isinstance(entries, str):  # a single rule stored bare instead of in a list
        entries = [entries]
    if not isinstance(entries, (list, tuple, set, frozenset)):
        return set()  # null / damaged rule list: no rules, never a crash per lookup
    return {entry for entry in (normalize_rule(e) for e in entries) if entry}


def _domain_matches(domain: str, entries: object, lenient: bool = False) -> bool:
    """Does ``domain`` equal or sit under any of ``entries``?

    The default is strict (used for allow lists): a name with an unusable label never
    matches, so a malformed query cannot be allowed. ``lenient=True`` (block rules)
    ignores unusable leading labels so ``x y.evil.com`` is still caught by ``evil.com``.
    """
    suffixes = query_suffixes(domain, strict=not lenient)
    return bool(suffixes) and not _entry_set(entries).isdisjoint(suffixes)


def _blocked_match(domain: str, entries: object) -> bool:
    return _domain_matches(domain, entries, lenient=True)


def _parse_time(value: str | None) -> time | None:
    if not value:
        return None
    try:
        parsed = time.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    # Schedules are household wall-clock times. A stored or imported value that
    # carries a UTC offset ("21:00Z", "21:00+02:00") must not reach the naive
    # comparisons below (aware vs naive raises TypeError on every query for that
    # device), and it must not switch the rule off either: keep the clock digits
    # and drop the offset, so the quiet hours stay enforced.
    return parsed.replace(tzinfo=None)


def is_valid_clock(value: str | None) -> bool:
    """True for a real wall-clock time such as "21:00" or "07:30:00".

    A time with a UTC offset is not a wall-clock time, so new input carrying one
    is refused here even though evaluation tolerates such a value if it is
    already stored.
    """
    if not value:
        return False
    try:
        return time.fromisoformat(value).tzinfo is None
    except (TypeError, ValueError):
        return False


def schedule_window(policy: dict | None) -> tuple[time, time] | None:
    """Return a policy's (start, end) quiet hours, or None if it has none.

    Equal start and end times describe an empty window rather than a 24-hour
    one; pausing a device all day is what ``internet_enabled = false`` is for.
    """
    if not policy:
        return None
    start = _parse_time(policy.get("block_start"))
    end = _parse_time(policy.get("block_end"))
    if start is None or end is None or start == end:
        return None
    return start, end


def in_window(start: time, end: time, current: time) -> bool:
    """True when ``current`` falls in [start, end), wrapping past midnight."""
    if start < end:
        return start <= current < end
    return current >= start or current < end


def resolve_timezone(name: str | None) -> tzinfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning("Unknown household timezone %r; using the system clock", name)
        return None


def household_now(timezone_name: str | None = None) -> datetime:
    """Current time in the household's timezone.

    Quiet hours are wall-clock times ("21:00"), so they must be read in the
    family's timezone. A container's system clock is often UTC, so an explicit
    household setting (or HOMERADAR_TIMEZONE) wins over the system timezone.
    """
    zone = timezone_for(timezone_name)[0]
    return datetime.now(zone) if zone else datetime.now().astimezone()


def timezone_for(timezone_name: str | None = None) -> tuple[tzinfo | None, str, str]:
    """Resolve ``(zone, name, source)``: household setting, then
    HOMERADAR_TIMEZONE, then TZ, then the system clock.

    TZ is resolved through zoneinfo (backed by the bundled tzdata package)
    rather than trusted to libc, because slim container images often lack the
    system zone files and would silently fall back to UTC.
    """
    # The household's own choice first and alone: this runs for every lookup.
    zone = resolve_timezone(timezone_name) if timezone_name else None
    if zone is not None:
        return zone, str(timezone_name), "household"
    for source in ("HOMERADAR_TIMEZONE", "TZ"):
        name = os.environ.get(source)
        zone = resolve_timezone(name) if name else None
        if zone is not None:
            return zone, str(name), "environment"
    return None, str(datetime.now().astimezone().tzname()), "system"


def next_schedule_change(start: time, end: time, now: datetime) -> datetime:
    """When the quiet-hours window next opens or closes, in ``now``'s timezone."""
    active = in_window(start, end, now.time().replace(tzinfo=None))
    boundary = end if active else start
    candidate = now.replace(
        hour=boundary.hour, minute=boundary.minute, second=boundary.second, microsecond=0
    )
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


# -- Group C: family (timed pauses and weekly bedtimes) ----------------------
# A timed pause is stored as a UTC instant (``paused_until``) and compared at
# decision time, so it expires on its own with no background job. An
# open-ended "until resumed" pause uses this far-future sentinel.
PAUSE_FOREVER = "9999-12-31T23:59:59+00:00"

# Night-of-week mapping for weekly bedtimes. A "night" is named for the evening
# it follows: 02:00 on Saturday belongs to Friday night, and so does a bedtime
# that only starts at 00:30. Python weekday(): Mon=0 ... Sun=6.
#   school nights  = Sun, Mon, Tue, Wed, Thu evenings (weekday 6, 0, 1, 2, 3)
#   weekend nights = Fri, Sat evenings                (weekday 4, 5)
WEEKEND_NIGHTS = frozenset({4, 5})
SMALL_HOURS_END = time(6)  # a window starting before this is a late bedtime, not a morning


def parse_instant(value: str | None) -> datetime | None:
    """Parse a stored ISO timestamp into an aware UTC datetime."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def pause_active(policy: dict | None, now: datetime | None = None) -> bool:
    """True while a timed pause (``paused_until``) is still in the future."""
    until = parse_instant((policy or {}).get("paused_until"))
    if until is None:
        return False
    return until > (now or household_now()).astimezone(timezone.utc)


def has_weekly_schedule(policy: dict | None) -> bool:
    policy = policy or {}
    return any(policy.get(key) for key in ("school_start", "school_end", "weekend_start", "weekend_end"))


def night_window(policy: dict | None, night: date) -> tuple[time, time] | None:
    """The window of ``night`` (see WEEKEND_NIGHTS), or None.

    With weekly fields set, school-night and weekend pairs are used (a missing
    or invalid pair falls back to the legacy single block_start/block_end).
    Without them, every night uses the legacy window unchanged.
    """
    if not policy:
        return None
    legacy = schedule_window(policy)
    if not has_weekly_schedule(policy):
        return legacy
    prefix = "weekend" if night.weekday() in WEEKEND_NIGHTS else "school"
    start = _parse_time(policy.get(f"{prefix}_start"))
    end = _parse_time(policy.get(f"{prefix}_end"))
    if start is None or end is None:
        return legacy
    if start == end:
        return None
    return start, end


def _span(night: date, window: tuple[time, time]) -> tuple[datetime, datetime]:
    """Naive wall-clock [open, close) for the window of ``night``."""
    start, end = window
    if start < SMALL_HOURS_END and start < end:
        night += timedelta(days=1)  # Friday night's 00:30 is on Saturday's date
    opens = datetime.combine(night, start)
    closes = datetime.combine(night + timedelta(days=1 if end <= start else 0), end)
    return opens, closes


def active_span(policy: dict | None, now: datetime) -> tuple[datetime, datetime, tuple[time, time]] | None:
    """The quiet-hours span containing ``now`` (naive wall-clock), if any."""
    wall = now.replace(tzinfo=None)
    for night in (wall.date() - timedelta(days=1), wall.date()):
        window = night_window(policy, night)
        if window:
            opens, closes = _span(night, window)
            if opens <= wall < closes:
                return opens, closes, window
    return None


def next_window_change(policy: dict | None, now: datetime) -> datetime | None:
    """When quiet hours next open or close (aware, in ``now``'s timezone)."""
    wall = now.replace(tzinfo=None)
    best: datetime | None = None
    for offset in range(-1, 9):
        night = wall.date() + timedelta(days=offset)
        window = night_window(policy, night)
        if not window:
            continue
        for boundary in _span(night, window):
            if boundary > wall and (best is None or boundary < best):
                best = boundary
    if best is None:
        return None
    return best.replace(tzinfo=now.tzinfo)


def upcoming_window(policy: dict | None, now: datetime) -> tuple[time, time] | None:
    """The active window, else the next one that will open."""
    span = active_span(policy, now)
    if span:
        return span[2]
    wall = now.replace(tzinfo=None)
    for offset in range(-1, 9):  # at 00:10 last night's 00:30 is still ahead
        night = wall.date() + timedelta(days=offset)
        window = night_window(policy, night)
        if window and _span(night, window)[0] > wall:
            return window
    return None


def evaluate_policy(policy: dict | None, domain: str, now: datetime | None = None) -> PolicyDecision:
    if not policy:
        return PolicyDecision(False)
    if not policy.get("internet_enabled", True):
        return PolicyDecision(True, "internet paused for device")
    if pause_active(policy, now):
        return PolicyDecision(True, "internet paused for device")
    if _domain_matches(domain, policy.get("allowed_domains", [])):
        return PolicyDecision(False)
    if _blocked_match(domain, policy.get("blocked_domains", [])):
        return PolicyDecision(True, "custom device domain rule")

    span = active_span(policy, now or household_now())
    if span:
        start, end = span[2]
        return PolicyDecision(True, f"scheduled pause {start.isoformat()}-{end.isoformat()}")
    return PolicyDecision(False)
