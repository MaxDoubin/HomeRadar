"""Shared household activity log (Group C: family).

Every Group C feature (family profiles, new-device quarantine, activity
timeline) records notable actions through :func:`record_event` so the
timeline has one cheap, indexed source. Rows live in the existing ``events``
table; ``detail`` holds a short plain-English sentence and ``meta`` optional
JSON for structured fields (person id, duration, old/new values, ...).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def record_event(
    conn,
    event_type: str,
    detail: str,
    *,
    device_id: int | None = None,
    meta: dict[str, Any] | None = None,
    created_at: str | None = None,
) -> int:
    """Insert one activity row and return its id. Caller owns the transaction."""
    cur = conn.execute(
        """INSERT INTO events (device_id, event_type, detail, meta, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (
            device_id,
            event_type,
            detail,
            json.dumps(meta, sort_keys=True) if meta else None,
            created_at or _now(),
        ),
    )
    return int(cur.lastrowid or 0)
