"""Household insight reports built from data Home Radar already records."""
from __future__ import annotations

from backend.insights.naming import compute_display_name


def device_display_name(device: dict | None) -> str:
    """Same naming as the dashboard, so reports and UI agree."""
    if not device:
        return "Unrecognized device"
    return compute_display_name(dict(device))
