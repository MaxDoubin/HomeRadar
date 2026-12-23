"""Keep the sample household active while a demo runs.

The household is filled once, at start. A real device keeps asking for websites, and Home
Radar calls a device protected only while it does, so every ten minutes each simulated
device asks for a few more. The answers come from the same check as "Check a website": a
tablet that was just paused is shown as blocked, not as happily browsing.

Nothing is looked up or sent; these are rows with the usual "simulated" marker.
"""
from __future__ import annotations

import random
from collections.abc import Callable
from datetime import datetime, timedelta

from backend.dns import categories
from backend.insights import demo_household

EVERY = timedelta(minutes=10)
_DAY = timedelta(hours=24)


def add_recent_activity(conn, check: Callable[[str, int], dict], now: datetime) -> int:
    """Bring the demo's devices up to ``now``; returns the number of lookups added.

    ``check(domain, device_id)`` says what Home Radar would do with that lookup. A gap
    (the laptop was asleep) is filled at the household's usual pace. Devices a visitor
    removed stay removed.
    """
    conn.execute(
        "UPDATE devices SET last_seen = ? WHERE discovery_sources = '[\"demo\"]' AND last_seen < ?",
        (now.isoformat(), now.isoformat()),
    )
    ids = {row["mac"]: row["id"] for row in conn.execute("SELECT id, mac FROM devices")}
    rows = []
    for device in demo_household._DEVICES:
        device_id = ids.get(device.mac)
        if device_id is None:
            continue
        newest = conn.execute(
            "SELECT MAX(created_at) FROM traffic_logs WHERE device_id = ? AND threat_reason = ?",
            (device_id, demo_household.DEMO_MARKER),
        ).fetchone()[0]
        gap = min(now - datetime.fromisoformat(newest), _DAY) if newest else EVERY
        if gap < EVERY:
            continue
        rows += _lookups(device, device_id, gap, check, now)
    conn.executemany(
        """INSERT INTO traffic_logs (
               device_id, domain, bytes_sent, bytes_received, was_blocked,
               threat_level, threat_reason, query_type, block_category, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, 'A', ?, ?)""",
        rows,
    )
    return len(rows)


def _lookups(device, device_id: int, gap: timedelta, check, now: datetime) -> list[tuple]:
    usually_blocked = {name for name, _, blocked in device.domains if blocked}
    names = random.choices(  # nosec B311: demo data, not security-sensitive
        [name for name, _, _ in device.domains],
        weights=[weight for _, weight, _ in device.domains],
        k=max(1, round(device.queries * (gap / _DAY))),
    )
    answers = {name: check(name, device_id) for name in set(names)}
    rows = []
    for index, name in enumerate(names):
        answer = answers[name]
        # The lists may still be downloading: known trackers are blocked meanwhile, as in
        # the first day of data, unless the family allowed them.
        blocked = answer["blocked"] or (name in usually_blocked and not answer["allowed_by"])
        category = (answer["category"] or demo_household._block_category(name)) if blocked else None
        # The newest one is from this moment, so the next pass measures its gap from here.
        ago = gap * random.random() if index else timedelta(0)  # nosec B311: demo data
        rows.append((
            device_id, name, random.randint(60, 90),  # nosec B311: demo data
            0 if blocked else random.randint(90, 400),  # nosec B311: demo data
            int(blocked), "warning" if categories.is_threat(category) else "none", demo_household.DEMO_MARKER,
            category, (now - ago).isoformat(),
        ))
    return rows
