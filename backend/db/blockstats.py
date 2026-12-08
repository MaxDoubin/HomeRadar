"""Classify blocked DNS lookups for statistics and scoring (Group A).

``traffic_logs.block_category`` says why a lookup was blocked (see
``backend/dns/categories.py``). Rows written before that column existed have
``NULL``; for those, a domain on the tracker table counts as a tracker block and
anything else as a threat block.
"""
from __future__ import annotations

from backend.dns import categories
from backend.insights.trackers import match_tracker

THREAT = "threat"
TRACKER = "tracker"
OTHER = "other"


def classify_block(category: str | None, domain: str | None) -> str:
    """Return ``threat``, ``tracker`` or ``other`` for one blocked lookup."""
    if category == categories.THREAT:
        return THREAT
    if category == categories.ADS_TRACKERS:
        return TRACKER
    if category:
        return OTHER
    if domain and match_tracker(domain) is not None:
        return TRACKER
    return THREAT


def block_counts(conn, *, window_modifier: str, device_id: int | None = None) -> dict[str, int]:
    """Count blocked lookups in the window, split into threat/tracker/other."""
    query = """SELECT domain, block_category, COUNT(*) AS n FROM traffic_logs
               WHERE was_blocked = 1 AND julianday(created_at) >= julianday('now', ?)"""
    params: list = [window_modifier]
    if device_id is not None:
        query += " AND device_id = ?"
        params.append(device_id)
    query += " GROUP BY domain, block_category"
    counts = {THREAT: 0, TRACKER: 0, OTHER: 0}
    for row in conn.execute(query, params).fetchall():
        counts[classify_block(row["block_category"], row["domain"])] += int(row["n"])
    return counts
