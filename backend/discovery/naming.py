"""Friendly-name selection for discovered devices.

The goal is a human name ("Living Room TV", "Jonas iPhone") instead of a vendor
string. Candidates come from the richest source first: Cast/SSDP/AirPlay names,
then the mDNS host name, then a validated DHCP/reverse-DNS host name.
"""
from __future__ import annotations

import ipaddress
import re

from backend.insights.naming import clean_announced

_JUNK_NAMES = {
    "", "localhost", "_gateway", "gateway", "unknown", "none", "null", "android",
    "router", "modem",
}
_SUFFIX_RE = re.compile(r"\.(local|lan|home|localdomain|internal|home\.arpa|fritz\.box)\.?$", re.I)
_UUID_TAIL_RE = re.compile(r"[-_ ]?(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{12,32})$", re.I)
_IP_LIKE_RE = re.compile(r"^(?:ip[-_])?\d{1,3}[-.]\d{1,3}[-.]\d{1,3}[-.]\d{1,3}(?:\..*)?$", re.I)


def is_junk_hostname(name: str | None) -> bool:
    """True for names that carry no identity (IP-looking, localhost, _gateway...)."""
    if not name:
        return True
    value = name.strip().rstrip(".").lower()
    if value in _JUNK_NAMES or value.endswith(".in-addr.arpa") or value.endswith(".ip6.arpa"):
        return True
    if _IP_LIKE_RE.match(value):
        return True
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def clean_name(raw: str | None) -> str | None:
    """Normalize a raw hostname/instance name into display text, or None if junk."""
    if not raw:
        return None
    value = clean_announced(raw, 160).rstrip(".")
    value = _SUFFIX_RE.sub("", value)
    value = _UUID_TAIL_RE.sub("", value).strip(" -_")
    if is_junk_hostname(value):
        return None
    if re.search(r"\s", value) is None:
        value = re.sub(r"[-_]+", " ", value).strip()
    value = re.sub(r"\s+", " ", value)
    return value[:80] or None


def best_friendly_name(
    observation: dict | None, hostname: str | None
) -> tuple[str | None, str | None]:
    """Return (friendly_name, source) using Cast/SSDP > mDNS > hostname priority."""
    observation = observation or {}
    properties = observation.get("properties") or {}
    candidates: list[tuple[str, str | None]] = [
        ("cast", properties.get("fn")),
        ("ssdp", observation.get("friendly_name")),
    ]
    candidates += [("mdns", name) for name in observation.get("friendly_names") or []]
    candidates += [
        ("mdns_host", observation.get("server_name")),
        ("hostname", hostname),
    ]
    for source, raw in candidates:
        cleaned = clean_name(raw)
        if cleaned:
            return cleaned, source
    return None, None
