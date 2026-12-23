"""Which devices have a bedtime, and when it starts and ends.

A device is not taken off the network at bedtime: it stays on the Wi-Fi and the websites the family
always allows still open, so the summaries here only speak of the bedtime itself.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from backend.db import models
from backend.dns.policy import (
    PAUSE_FOREVER,
    active_span,
    has_weekly_schedule,
    household_now,
    in_window,
    is_valid_clock,
    next_window_change,
    night_window,
    parse_instant,
    pause_active,
    schedule_window,
    timezone_for,
    upcoming_window,
)
from backend.insights import device_display_name
from backend.insights.naming import identity_fields


def _clock(value: time | datetime) -> str:
    hour = value.hour % 12 or 12
    return f"{hour}:{value.minute:02d} {'AM' if value.hour < 12 else 'PM'}"


def _real_local_time(value: datetime, zone) -> datetime:
    """Place a wall-clock time on ``zone``; a time inside a spring-forward gap
    moves forward to the first real moment, a fall-back overlap uses its first
    occurrence."""
    placed = value.replace(tzinfo=zone, fold=0)
    return placed.astimezone(timezone.utc).astimezone(zone)


def next_change(start: time, end: time, now: datetime) -> datetime:
    """When the quiet-hours window next opens or closes, as a real local time."""
    wall = now.replace(tzinfo=None)
    active = in_window(start, end, wall.time())
    boundary = end if active else start
    candidate = datetime.combine(wall.date(), boundary.replace(microsecond=0, tzinfo=None))
    if candidate <= wall:
        candidate += timedelta(days=1)
    if now.tzinfo is None:
        return candidate
    return _real_local_time(candidate, now.tzinfo)


def timezone_info(conn) -> tuple[str, str]:
    """Return ``(timezone name, source)`` exactly as the DNS proxy resolves it."""
    _, name, source = timezone_for(models.get_setting(conn, "household_timezone"))
    return name, source


# Any one school night (a Monday) and any one weekend night (a Saturday).
_SAMPLE_NIGHTS = (("school", date(2024, 1, 1)), ("weekend", date(2024, 1, 6)))


def bedtime_nights(policy: dict) -> list[dict]:
    """The whole schedule, so a screen can show it without guessing.

    One ``every`` entry when all nights are alike, else one entry per kind of
    night that has a bedtime.
    """
    windows = [(kind, night_window(policy, night)) for kind, night in _SAMPLE_NIGHTS]
    if windows[0][1] is not None and windows[0][1] == windows[1][1]:
        windows = [("every", windows[0][1])]
    return [
        {"when": kind, "start": window[0].strftime("%H:%M"), "end": window[1].strftime("%H:%M")}
        for kind, window in windows
        if window is not None
    ]


def device_bedtime(policy: dict, device: dict, now: datetime) -> dict | None:
    """Describe one device's bedtime, or None when it has no schedule or pause.

    With weekly fields, block_start/block_end report the window that is active
    now, or else the next one to open (school-night vs weekend, see
    backend.dns.policy.WEEKEND_NIGHTS).
    """
    hard_paused = not policy.get("internet_enabled", True)
    timed_paused = pause_active(policy, now)
    paused = hard_paused or timed_paused
    weekly = has_weekly_schedule(policy)
    window = upcoming_window(policy, now) if weekly else schedule_window(policy)
    configured = policy.get("block_start") or policy.get("block_end")
    invalid = bool(configured) and not (
        is_valid_clock(policy.get("block_start")) and is_valid_clock(policy.get("block_end"))
    ) and not weekly
    start_text, end_text = policy.get("block_start"), policy.get("block_end")
    same = (
        not invalid
        and not weekly
        and window is None
        and bool(start_text)
        and bool(end_text)
        and is_valid_clock(start_text)
        and is_valid_clock(end_text)
        and time.fromisoformat(str(start_text)) == time.fromisoformat(str(end_text))
    )
    if not paused and not window and not invalid and not same:
        return None
    entry = {
        **identity_fields(device),
        "device_id": device["id"],
        "name": device_display_name(device),
        "block_start": window[0].isoformat() if window and weekly else (policy.get("block_start") if window else None),
        "block_end": window[1].isoformat() if window and weekly else (policy.get("block_end") if window else None),
        "internet_enabled": not hard_paused,
        "active_now": paused,
        "next_change_at": None,
        "schedule_valid": not (invalid or same),
        "weekly": weekly,
        "nights": bedtime_nights(policy),
        "paused_until": None,
    }
    if timed_paused:
        until = parse_instant(policy.get("paused_until"))
        indefinite = policy.get("paused_until") == PAUSE_FOREVER
        if until is not None and not indefinite:
            entry["paused_until"] = until.astimezone(now.tzinfo).isoformat() if now.tzinfo else until.isoformat()
            entry["next_change_at"] = entry["paused_until"]
    if paused:
        entry["summary"] = "Internet paused"
        return entry
    if invalid:
        entry["block_start"] = policy.get("block_start")
        entry["block_end"] = policy.get("block_end")
        entry["summary"] = "Bedtime isn't working: the times aren't valid"
        return entry
    if same:
        entry["block_start"] = start_text
        entry["block_end"] = end_text
        entry["summary"] = "Bedtime isn't working: the start and end times are the same"
        entry["message"] = (
            "Bedtime starts and ends at the same time, so it never blocks anything. "
            "Pick different times, or pause the device to block it all day."
        )
        return entry
    if window is None:
        return None
    span = active_span(policy, now)
    active = span is not None
    change = next_window_change(policy, now)
    if change is not None and now.tzinfo is not None:
        change = _real_local_time(change.replace(tzinfo=None), now.tzinfo)
    entry["active_now"] = active
    entry["next_change_at"] = change.isoformat() if change else None
    if active and change:
        entry["summary"] = f"Bedtime until {_clock(change)}"
    else:
        entry["summary"] = f"Bedtime starts at {_clock(window[0])}"
    return entry


def list_bedtimes(conn, now: datetime | None = None) -> dict:
    name, source = timezone_info(conn)
    now = now or household_now(models.get_setting(conn, "household_timezone"))
    rows = conn.execute(
        """SELECT devices.*, device_policies.device_id AS policy_device_id
           FROM device_policies JOIN devices ON devices.id = device_policies.device_id"""
    ).fetchall()
    entries = []
    for row in rows:
        device = dict(row)
        entry = device_bedtime(models.get_device_policy(conn, device["id"]), device, now)
        if entry:
            entries.append(entry)
    entries.sort(key=lambda item: (not item["active_now"], item["name"]))
    return {"timezone": name, "timezone_source": source, "now": now.isoformat(), "devices": entries}
