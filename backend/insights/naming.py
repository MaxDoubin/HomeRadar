"""Device naming (Group A / A4 fills this in)."""
from __future__ import annotations


def device_name_fields(device: dict) -> dict:
    """Return ``display_name`` and ``uses_private_address`` for a device row."""
    vendor = device.get("vendor")
    private = vendor == "Private / randomized MAC"
    name = (
        device.get("custom_name")
        or device.get("hostname")
        or device.get("model")
        or (None if private else vendor)
        or "Unknown device"
    )
    return {"display_name": name, "uses_private_address": private}
