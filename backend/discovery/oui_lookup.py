"""MAC OUI (Organizationally Unique Identifier) vendor lookup.

Fully offline and thread-safe. Vendors come from a bundled table
(``backend/discovery/data/oui_vendors.json``, mapping 6-hex-digit OUI ->
vendor name) that is loaded lazily, once, under a lock. A small built-in
table of consumer brands overrides it so the obvious cases always resolve.
Nothing here ever touches the network.

Regenerating the bundled table: take an IEEE-style ``OUI:Vendor`` text file
(for example the ``mac-vendors.txt`` cache shipped by the ``mac-vendor-lookup``
package, or one derived from https://standards-oui.ieee.org/oui/oui.txt), strip
trailing corporate suffixes (Inc., Ltd., Co., Corp., LLC, GmbH ...), and dump
``{"F01898": "Apple", ...}`` as compact JSON (sorted keys, no whitespace).

Randomized (locally administered) MACs identify no vendor: ``lookup_vendor``
returns None for them; use ``is_randomized_mac`` to detect them.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

# Legacy label written to old DB rows; never returned by lookup_vendor anymore.
RANDOMIZED_LABEL = "Private / randomized MAC"

_DATA_FILE = Path(__file__).parent / "data" / "oui_vendors.json"

_FALLBACK_OUI = {
    "F0:18:98": "Apple",
    "AC:BC:32": "Apple",
    "3C:06:30": "Apple",
    "B8:27:EB": "Raspberry Pi Foundation",
    "DC:A6:32": "Raspberry Pi Foundation",
    "00:1A:11": "Google",
    "F4:F5:D8": "Google",
    "18:B4:30": "Nest Labs",
    "FC:A1:83": "Amazon",
    "44:65:0D": "Amazon",
    "68:37:E9": "Amazon",
    "A0:02:DC": "Amazon",
    "00:16:6C": "Samsung",
    "00:17:88": "Philips (Hue)",
    "EC:B5:FA": "Philips (Hue)",
    "5C:AA:FD": "Sonos",
    "B0:C5:54": "D-Link",
    "50:C7:BF": "TP-Link",
    "00:0C:29": "VMware",
    "00:50:56": "VMware",
    "08:00:27": "Oracle VirtualBox",
    "00:11:32": "Synology",
    "24:0A:C4": "Espressif",
    "24:6F:28": "Espressif",
    "30:AE:A4": "Espressif",
    "84:F3:EB": "Espressif",
    "78:8A:20": "Ubiquiti",
    "FC:EC:DA": "Ubiquiti",
    "24:A4:3C": "Ubiquiti",
    "00:14:22": "Dell",
}

_table: dict[str, str] | None = None
_table_lock = threading.Lock()


def _fallback_table() -> dict[str, str]:
    return {prefix.replace(":", ""): vendor for prefix, vendor in _FALLBACK_OUI.items()}


def _load_table() -> dict[str, str]:
    """Read the bundled JSON table, overlaid with the fallback entries."""
    with open(_DATA_FILE, encoding="utf-8") as handle:
        data = json.load(handle)
    table = {str(k).upper(): str(v) for k, v in data.items()}
    table.update(_fallback_table())
    return table


def _get_table() -> dict[str, str]:
    global _table
    table = _table
    if table is not None:
        return table
    with _table_lock:
        if _table is None:
            try:
                _table = _load_table()
            except Exception:
                logger.warning("OUI table failed to load; using fallback entries", exc_info=True)
                # Failure is not cached: the next call retries the real load.
                return _fallback_table()
        return _table


def normalize_mac(mac: str) -> str | None:
    compact = re.sub(r"[^0-9a-fA-F]", "", mac or "")
    if len(compact) != 12:
        return None
    return ":".join(compact[index:index + 2] for index in range(0, 12, 2)).upper()


def is_randomized_mac(mac: str) -> bool:
    """True for valid unicast locally-administered MACs (phone-style privacy MACs).

    Docker's 02:42:* is locally administered but not a privacy MAC, so False.
    """
    normalized = normalize_mac(mac) if isinstance(mac, str) else None
    if normalized is None:
        return False
    first_octet = int(normalized[:2], 16)
    if first_octet & 0x01 or not first_octet & 0x02:
        return False
    return not normalized.startswith("02:42")


def is_placeholder_vendor(value: str | None) -> bool:
    """True for None/''/'Unknown'/the legacy randomized label (case-insensitive)."""
    if value is None:
        return True
    return str(value).strip().lower() in ("", "unknown", RANDOMIZED_LABEL.lower())


def lookup_vendor(mac: str) -> str | None:
    """Best-effort vendor name for a MAC address, or None if unknown."""
    normalized = normalize_mac(mac) if isinstance(mac, str) else None
    if normalized is None:
        return None
    first_octet = int(normalized[:2], 16)
    if first_octet & 0x01 or first_octet & 0x02:
        return None  # multicast or locally administered: no vendor
    return _get_table().get(normalized[:8].replace(":", ""))
