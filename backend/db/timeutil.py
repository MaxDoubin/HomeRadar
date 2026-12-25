"""Timestamp helpers that keep time-range predicates index-friendly (Group F).

Every ``created_at`` column written by Home Radar holds
``datetime.now(timezone.utc).isoformat()`` (``YYYY-MM-DDTHH:MM:SS[.ffffff]+00:00``).
Strings in that shape sort lexically in chronological order, so
``created_at >= ?`` against a cutoff produced by :func:`cutoff_iso` can seek a
B-tree index, unlike ``julianday(created_at) >= julianday('now', ?)`` which must
evaluate a function on every row.

Format note: rows written by SQLite's ``CURRENT_TIMESTAMP`` (``YYYY-MM-DD
HH:MM:SS``) would sort slightly *before* an ISO ``T`` timestamp of the same day
(space < ``T``). The schema declares no such defaults and no code path writes
them, so the dominant ISO format is used for all cutoffs; a legacy space-format
row on the exact cutoff day could be treated as marginally older than it is.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


def cutoff_iso(
    *,
    days: float = 0,
    hours: float = 0,
    minutes: float = 0,
    now: datetime | None = None,
) -> str:
    """ISO-8601 UTC string for ``now - (days + hours + minutes)``, as stored."""
    moment = now or datetime.now(timezone.utc)
    return (moment - timedelta(days=days, hours=hours, minutes=minutes)).isoformat()
