"""Which devices have a bedtime, and when their internet turns off or back on."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from backend.db import models
from backend.dns.policy import (
    household_now,
    in_window,
    is_valid_clock,
    schedule_window,
    timezone_for,
)
from backend.insights import device_display_name


def _clock(value: time | datetime) -> str:
    hour = value.hour % 12 or 12
    return f"{hour}:{value.minute:02d} {'AM' if value.hour < 12 else 'PM'}"


def next_change(start: time, end: time, now: datetime) -> datetime:
    """When the quiet-hours window next opens or closes, as a real local time.

    The boundary is computed as a naive wall-clock time and only then placed on
    ``now``'s timezone. A boundary that falls in a spring-forward gap (it never
    happens that day) moves forward to the first real time after the gap, and an
    ambiguous fall-back boundary resolves to its first occurrence.
    """
    wall = now.replace(tzinfo=None)
    active = in_window(start, end, wall.time())
    boundary = end if active else start
    candidate = datetime.combine(wall.date(), boundary.replace(microsecond=0, tzinfo=None))
    if candidate <= wall:
        candidate += timedelta(days=1)
    zone = now.tzinfo
    if zone is None:
        return candidate
    placed = candidate.replace(tzinfo=zone, fold=0)
    # A UTC round trip turns a non-existent wall time into the real moment it maps to.
    return placed.astimezone(timezone.utc).astimezone(zone)


def timezone_info(conn) -> tuple[str, str]:
    """Return ``(timezone name, source)`` exactly as the DNS proxy resolves it."""
    _, name, source = timezone_for(models.get_setting(conn, "household_timezone"))
    return name, source


def device_bedtime(policy: dict, device: dict, now: datetime) -> dict | None:
    """Describe one device's bedtime, or None when it has no schedule or pause."""
    paused = not policy.get("internet_enabled", True)
    window = schedule_window(policy)
    configured = policy.get("block_start") or policy.get("block_end")
    invalid = bool(configured) and not (
        is_valid_clock(policy.get("block_start")) and is_valid_clock(policy.get("block_end"))
    )
    start_text, end_text = policy.get("block_start"), policy.get("block_end")
    same = (
        not invalid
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
        "device_id": device["id"],
        "name": device_display_name(device),
        "block_start": policy.get("block_start") if window else None,
        "block_end": policy.get("block_end") if window else None,
        "internet_enabled": not paused,
        "active_now": paused,
        "next_change_at": None,
        "schedule_valid": not (invalid or same),
    }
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
    start, end = window
    active = in_window(start, end, now.time().replace(tzinfo=None))
    change = next_change(start, end, now)
    entry["active_now"] = active
    entry["next_change_at"] = change.isoformat()
    entry["summary"] = f"Offline until {_clock(change)}" if active else f"Goes offline at {_clock(start)}"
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
