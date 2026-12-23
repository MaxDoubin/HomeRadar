"""A line of the lookup history without the website.

``reduce_row`` is what is stored when a feature that decides about privacy fails: the family
may have chosen that names are not written down, so in doubt the name is left out.
"""
from __future__ import annotations

from datetime import datetime, timezone, tzinfo

from backend.dns import categories

# Never empty: several counts leave out lines without a name. Not among the most looked up
# websites; a page that lists single lookups says "Website not kept" instead (KIND).
NOT_KEPT = "name-not-kept.homeradar.invalid"
KIND = "not_kept"


def is_danger(row: dict) -> bool:
    """A lookup that a danger list is about."""
    return categories.is_threat(row.get("block_category")) or (row.get("threat_level") or "none") != "none"


def hour_of(moment: str, zone: tzinfo | None = None) -> str:
    """The stored moment, rounded down to the full hour on the household's clock."""
    at = datetime.fromisoformat(moment)
    at = (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(zone or timezone.utc)
    return at.replace(minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()


def reduce_row(row: dict, zone: tzinfo | None = None) -> dict:
    """Which device, and in which hour. Nothing else, unless a danger list is concerned."""
    if is_danger(row):
        return dict(row)
    return {
        **dict.fromkeys(row),
        "device_id": row["device_id"], "domain": NOT_KEPT, "block_category": KIND, "was_blocked": 0,
        "threat_level": "none", "bytes_sent": 0, "bytes_received": 0,
        "created_at": hour_of(row["created_at"], zone),
    }
