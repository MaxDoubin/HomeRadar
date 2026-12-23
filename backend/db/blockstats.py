"""Classify blocked DNS lookups for statistics and scoring (Group A).

``traffic_logs.block_category`` says why a lookup was blocked (see
``backend/dns/categories.py``). Rows written before that column existed have
``NULL`` until ``backend/db/migrations.py`` labels them with ``legacy_category``;
until then a domain on the tracker table counts as a tracker block and anything else
as a threat block.
"""
from __future__ import annotations

from backend.dns import categories
from backend.insights.trackers import match_tracker

# ``threat_reason`` of rows made up for a demonstration. They are shown, but they are
# not something Home Radar did for this home.
SIMULATED_REASONS = ("Simulated household activity", "Simulated for demonstration")

# What 1.x wrote as the reason when the family's own rule for a device blocked a lookup.
_POLICY_REASONS = ("internet paused for device", "custom device domain rule")
_POLICY_REASON_PREFIX = "scheduled pause "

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


def legacy_category(domain: str | None, reason: str | None) -> str:
    """The category for a blocked row logged before categories existed.

    The rule is ``classify_block``'s, except where the row itself says that a bedtime, a
    pause or a household rule blocked it: calling that a stopped threat would be untrue.
    """
    if reason in _POLICY_REASONS or (reason or "").startswith(_POLICY_REASON_PREFIX):
        return categories.POLICY
    return categories.ADS_TRACKERS if classify_block(None, domain) == TRACKER else categories.THREAT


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
