"""Family profiles: people, device assignment, timed pauses and weekly bedtimes.

Everything a person "does" to their devices goes through
:func:`apply_person_settings_to_devices`, which writes the existing per-device
policy mechanism (``device_policies``) and, for the kinds of websites to block, the
existing per-device overrides (see ``backend/category_choices.py``).

Timed pauses store a UTC instant (``paused_until``) that the DNS policy
compares at decision time, so no background job is needed for expiry.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, time, timedelta, timezone

from backend import category_choices, features
from backend.db import models
from backend.dns import category_lists
from backend.dns.policy import PAUSE_FOREVER, household_now, parse_instant, pause_active
from backend.insights.naming import identity_fields

ROLES = ("kid", "teen", "adult", "guest")
DURATIONS = ("15m", "1h", "tomorrow", "until_resumed")
DEFAULT_WAKE_TIME = "07:00"
SCHEDULE_FIELDS = ("school_start", "school_end", "weekend_start", "weekend_end")
ONLINE_WINDOW_MINUTES = 10
ACTIVE_BUCKET_MINUTES = 5


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def wake_time(conn) -> time:
    """Household wake time (setting ``wake_time``, default 07:00)."""
    raw = models.get_setting(conn, "wake_time", DEFAULT_WAKE_TIME) or DEFAULT_WAKE_TIME
    try:
        return time.fromisoformat(raw)
    except ValueError:
        return time.fromisoformat(DEFAULT_WAKE_TIME)


def compute_pause_until(duration: str, now: datetime, wake: time) -> str:
    """UTC ISO instant at which a pause started at aware ``now`` ends.

    15m / 1h are absolute durations (added in UTC, so DST never skews them).
    ``tomorrow`` is the next wall-clock ``wake`` time in ``now``'s timezone
    strictly after ``now`` (so 02:00 pauses until 07:00 the same morning).
    """
    if duration not in DURATIONS:
        raise ValueError(f"duration must be one of {', '.join(DURATIONS)}")
    if duration == "until_resumed":
        return PAUSE_FOREVER
    utc_now = now.astimezone(timezone.utc)
    if duration == "15m":
        return (utc_now + timedelta(minutes=15)).isoformat()
    if duration == "1h":
        return (utc_now + timedelta(hours=1)).isoformat()
    candidate = datetime.combine(now.date(), wake, tzinfo=now.tzinfo)
    if candidate.astimezone(timezone.utc) <= utc_now:
        candidate = datetime.combine(now.date() + timedelta(days=1), wake, tzinfo=now.tzinfo)
    return candidate.astimezone(timezone.utc).isoformat()


def pause_view(paused_until: str | None, now: datetime) -> dict:
    """API view of a pause: expired pauses read as not paused.

    ``paused_until`` carries the household's own offset, like the bedtimes, so
    every screen shows the same time whatever clock the browser is set to.
    """
    active = pause_active({"paused_until": paused_until}, now)
    indefinite = active and paused_until == PAUSE_FOREVER
    until = parse_instant(paused_until) if active and not indefinite else None
    return {
        "paused": active,
        "paused_until": until.astimezone(now.tzinfo).isoformat() if until else None,
        "paused_indefinitely": indefinite,
    }


# --- people ---------------------------------------------------------------

def people(conn, rows, now: datetime | None = None) -> list[dict]:
    """``person_dict`` of several people, with one look at the household for all of them."""
    from backend import features, person_state, services  # late: they ask about this module

    now = now or household_now(models.get_setting(conn, "household_timezone"))
    rows = list(rows)
    states = person_state.internet_states(conn, services.dns_proxy, [row["id"] for row in rows], now)
    extras = features.person_extras(conn)
    return [
        {**_stored_person(conn, row, now), "internet_state": states[row["id"]], "extras": extras.get(row["id"], {})}
        for row in rows
    ]


def person_dict(conn, row, now: datetime | None = None) -> dict:
    """A person as every page and app gets them. ``internet_state``: backend/person_state.py;
    ``extras``: {feature: what a feature file adds}."""
    return people(conn, [row], now)[0]


def _stored_person(conn, row, now: datetime) -> dict:
    person = dict(row)
    person["schedule"] = {key: person.pop(key) for key in SCHEDULE_FIELDS}
    person.update(pause_view(person.pop("paused_until"), now))
    person["device_ids"] = [
        r["id"] for r in conn.execute(
            "SELECT id FROM devices WHERE person_id = ? ORDER BY id", (person["id"],)
        ).fetchall()
    ]
    choices = category_choices.person_modes(conn, person["id"])
    household = category_lists.household_choices(
        {category_lists.SETTING_KEY: models.get_setting(conn, category_lists.SETTING_KEY) or ""}
    )
    person["category_choices"] = choices
    person["blocked_categories"] = category_choices.blocked_for_person(household, choices)
    person["differing_devices"] = category_choices.differing_devices(
        conn, person["id"], household, choices
    )
    return person


def get_person(conn, person_id: int):
    return conn.execute("SELECT * FROM people WHERE id = ?", (person_id,)).fetchone()


def name_taken(conn, name: str, exclude_id: int | None = None) -> bool:
    row = conn.execute(
        "SELECT id FROM people WHERE lower(name) = lower(?) AND id IS NOT ?", (name, exclude_id)
    ).fetchone()
    return row is not None


# --- fan-out --------------------------------------------------------------

def _ensure_policy_row(conn, device_id: int) -> None:
    conn.execute(
        """INSERT OR IGNORE INTO device_policies (device_id, internet_enabled, updated_at)
           VALUES (?, 1, ?)""",
        (device_id, _now_iso()),
    )


def apply_person_settings_to_devices(conn, person_id: int) -> int:
    """Write a person's schedule, pause and category choices onto each of their devices.

    The single fan-out point: add future per-device settings here. Returns the
    number of devices updated.
    """
    person = get_person(conn, person_id)
    if person is None:
        return 0
    device_ids = [
        r["id"] for r in conn.execute("SELECT id FROM devices WHERE person_id = ?", (person_id,))
    ]
    for device_id in device_ids:
        _ensure_policy_row(conn, device_id)
        conn.execute(
            """UPDATE device_policies SET
                   school_start = ?, school_end = ?, weekend_start = ?, weekend_end = ?,
                   schedule_source = 'person', paused_until = ?, pause_source = ?,
                   updated_at = ?
               WHERE device_id = ?""",
            (
                person["school_start"], person["school_end"],
                person["weekend_start"], person["weekend_end"],
                person["paused_until"], "person" if person["paused_until"] else None,
                _now_iso(), device_id,
            ),
        )
    category_choices.apply_person_modes(conn, person_id, device_ids)
    return len(device_ids)


def set_person_categories(
    conn, person_id: int, modes: Mapping[str, str | None],
    device_choices: Iterable[tuple[int, str, str]] = (),
) -> None:
    """Choose what to block for a person (``None`` = same as home), on all their devices.

    The later choice wins, so this also replaces what one of the devices had chosen for
    itself in these categories. Only the categories are written: a pause set on a single
    device must survive a change of what the person may visit.

    ``device_choices`` (device, category, mode) are given back to those devices afterwards,
    which is how an undo restores what a device had chosen for itself. A device that has
    left the person since, or a category that is not being changed, is ignored.
    """
    category_choices.save_person_modes(conn, person_id, modes)
    conn.execute("UPDATE people SET updated_at = ? WHERE id = ?", (_now_iso(), person_id))
    device_ids = [
        r["id"] for r in conn.execute("SELECT id FROM devices WHERE person_id = ?", (person_id,))
    ]
    category_choices.apply_person_modes(conn, person_id, device_ids, over_own=modes)
    for device_id, category, mode in device_choices:
        if device_id in device_ids and category in modes:
            category_choices.set_device_mode(conn, device_id, category, mode)


def clear_person_effects(conn, device_ids: list[int]) -> None:
    """Remove person-driven weekly schedule, pause and category choices from these devices.

    Device-level pauses and the legacy single bedtime are left untouched, and a category
    choice the device had before it joined the person comes back.
    """
    category_choices.clear_person_modes(conn, device_ids)
    for device_id in device_ids:
        conn.execute(
            """UPDATE device_policies SET
                   school_start = NULL, school_end = NULL,
                   weekend_start = NULL, weekend_end = NULL, schedule_source = NULL
               WHERE device_id = ? AND schedule_source = 'person'""",
            (device_id,),
        )
        conn.execute(
            """UPDATE device_policies SET paused_until = NULL, pause_source = NULL
               WHERE device_id = ? AND pause_source = 'person'""",
            (device_id,),
        )
    features.clear_person_effects(conn, device_ids)


def assign_devices(conn, person_id: int, device_ids: list[int], *, replace: bool = False) -> None:
    """Assign devices to a person (one person per device, moving if needed)."""
    wanted = sorted(set(device_ids))
    if replace:
        current = {r["id"] for r in conn.execute("SELECT id FROM devices WHERE person_id = ?", (person_id,))}
        unassign_devices(conn, sorted(current - set(wanted)))
    # Devices moving from another person lose that person's effects first. Devices this
    # person already had keep any choice made for them alone since.
    joining = [
        device_id for device_id in wanted if conn.execute(
            "SELECT 1 FROM devices WHERE id = ? AND person_id IS NOT ?", (device_id, person_id)
        ).fetchone()
    ]
    clear_person_effects(conn, joining)
    for device_id in joining:
        conn.execute("UPDATE devices SET person_id = ? WHERE id = ?", (person_id, device_id))
    category_choices.apply_person_modes(
        conn, person_id, joining, over_own=category_choices.CHOICES
    )
    apply_person_settings_to_devices(conn, person_id)


def unassign_devices(conn, device_ids: list[int]) -> None:
    clear_person_effects(conn, device_ids)
    for device_id in device_ids:
        conn.execute("UPDATE devices SET person_id = NULL WHERE id = ?", (device_id,))


def delete_person(conn, person_id: int) -> None:
    ids = [r["id"] for r in conn.execute("SELECT id FROM devices WHERE person_id = ?", (person_id,))]
    unassign_devices(conn, ids)
    for table, entry in features.tables().items():
        if entry.person:
            conn.execute(f"DELETE FROM {table} WHERE {entry.person} = ?", (person_id,))  # nosec B608
    conn.execute("DELETE FROM people WHERE id = ?", (person_id,))


# --- pauses ---------------------------------------------------------------

def pause_person(conn, person_id: int, duration: str, now: datetime | None = None) -> str:
    now = now or household_now(models.get_setting(conn, "household_timezone"))
    until = compute_pause_until(duration, now, wake_time(conn))
    conn.execute(
        "UPDATE people SET paused_until = ?, updated_at = ? WHERE id = ?",
        (until, _now_iso(), person_id),
    )
    apply_person_settings_to_devices(conn, person_id)
    return until


def resume_person(conn, person_id: int) -> None:
    conn.execute(
        "UPDATE people SET paused_until = NULL, updated_at = ? WHERE id = ?", (_now_iso(), person_id)
    )
    apply_person_settings_to_devices(conn, person_id)


def pause_device(conn, device_id: int, duration: str, now: datetime | None = None) -> str:
    now = now or household_now(models.get_setting(conn, "household_timezone"))
    until = compute_pause_until(duration, now, wake_time(conn))
    _ensure_policy_row(conn, device_id)
    conn.execute(
        "UPDATE device_policies SET paused_until = ?, pause_source = 'device', updated_at = ? WHERE device_id = ?",
        (until, _now_iso(), device_id),
    )
    return until


def resume_device(conn, device_id: int) -> None:
    conn.execute(
        "UPDATE device_policies SET paused_until = NULL, pause_source = NULL, updated_at = ? WHERE device_id = ?",
        (_now_iso(), device_id),
    )


# --- summary --------------------------------------------------------------

def person_summary(conn, person_id: int, now: datetime | None = None) -> dict:
    """Today's picture for one person.

    "Today" is the household-timezone calendar day. ``active_minutes_today`` is
    an ESTIMATE: DNS lookups are the only activity signal we have, so we count
    the distinct 5-minute buckets of the day that contain at least one
    non-blocked lookup from any of the person's devices, times 5. Quiet
    background chatter therefore overcounts slightly; real use undercounts
    reading time between lookups.
    """
    now = now or household_now(models.get_setting(conn, "household_timezone"))
    start_utc = datetime.combine(now.date(), time(0), tzinfo=now.tzinfo).astimezone(timezone.utc)
    end_utc = datetime.combine(
        now.date() + timedelta(days=1), time(0), tzinfo=now.tzinfo
    ).astimezone(timezone.utc)
    devices = [
        dict(r) for r in conn.execute(
            "SELECT * FROM devices WHERE person_id = ? ORDER BY id", (person_id,),
        )
    ]
    devices = [
        {"id": d["id"], "ip": d["ip"], "last_seen": d["last_seen"], **identity_fields(d)} for d in devices
    ]
    ids = [d["id"] for d in devices]
    online_cutoff = now.astimezone(timezone.utc) - timedelta(minutes=ONLINE_WINDOW_MINUTES)
    for device in devices:
        seen = parse_instant(device["last_seen"])
        device["online"] = bool(seen and seen >= online_cutoff)
    buckets: set[int] = set()
    blocked = 0
    alerts = 0
    if ids:
        marks = ",".join("?" * len(ids))
        for row in conn.execute(
            f"SELECT created_at, was_blocked FROM traffic_logs WHERE device_id IN ({marks})",  # nosec B608
            ids,
        ):
            at = parse_instant(row["created_at"])
            if at is None or not (start_utc <= at < end_utc):
                continue
            if row["was_blocked"]:
                blocked += 1
            else:
                buckets.add(int(at.timestamp() // (ACTIVE_BUCKET_MINUTES * 60)))
        alerts = conn.execute(
            f"SELECT COUNT(*) FROM alerts WHERE is_resolved = 0 AND device_id IN ({marks})",  # nosec B608
            ids,
        ).fetchone()[0]
    from backend import features  # late: a feature file may ask about this module

    return features.person_summary(conn, person_id, {
        "person": person_dict(conn, get_person(conn, person_id), now),
        "devices": devices,
        "devices_total": len(devices),
        "online_now": sum(1 for d in devices if d["online"]),
        "active_minutes_today": len(buckets) * ACTIVE_BUCKET_MINUTES,
        "active_minutes_method": (
            f"distinct {ACTIVE_BUCKET_MINUTES}-minute buckets with an allowed DNS lookup, "
            "household-timezone day (estimate)"
        ),
        "blocked_lookups_today": blocked,
        "open_alerts": alerts,
    })
