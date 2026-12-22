"""Human-friendly device names.

``display_name`` precedence: custom name, friendly hostname, model string,
"<Vendor> <device type>", then "Unknown device". A randomized-MAC placeholder
is never used as a vendor in a name; ``uses_private_address`` tells the UI to
say "uses a private Wi-Fi address" instead.
"""
from __future__ import annotations

import ipaddress
import re
import unicodedata

PRIVATE_VENDOR = "Private / randomized MAC"
UNKNOWN_NAME = "Unknown device"
PRIVATE_ADDRESS_PHRASE = "uses a private Wi-Fi address"

TYPE_NOUNS = {
    "access_point": "access point",
    "camera": "camera",
    "computer": "computer",
    "doorbell": "doorbell",
    "game_console": "game console",
    "iot_camera": "camera",
    "iot_device": "smart device",
    "media_server": "media server",
    "nas": "NAS",
    "network_switch": "network switch",
    "phone": "phone",
    "printer": "printer",
    "router": "router",
    "server": "server",
    "smart_home_hub": "smart home hub",
    "smart_plug": "smart plug",
    "smart_speaker": "smart speaker",
    "smart_tv": "TV",
    "streaming_device": "streaming device",
    "tablet": "tablet",
    "thermostat": "thermostat",
    "virtual_machine": "virtual machine",
    "wearable": "wearable",
}

# The capitals deviceTypeLabel() in frontend/src/insights.js uses, so an alert calls
# a device type what the dashboard calls it.
_TYPE_CAPITALS = {"iot": "IoT", "tv": "TV", "nas": "NAS"}


def device_type_words(device_type) -> str:
    """"iot_device" -> "IoT device", "smart_tv" -> "smart TV", for the middle of a sentence."""
    words = str(device_type or "unknown").lower().replace("_", " ").split()
    return " ".join(_TYPE_CAPITALS.get(word, word) for word in words)


def with_article(words: str) -> str:
    """"IoT device" -> "an IoT device", "NAS" -> "a NAS"."""
    return f"{'an' if words[:1].lower() in tuple('aeiou') else 'a'} {words}"


_JUNK_HOSTNAMES = {"unknown", "localhost", "none", "null", "n/a", "na", "*", "?", "-", "(unknown)", "unnamed"}
_HOST_SUFFIX = re.compile(r"\.(local|lan|home|localdomain|internal|home\.arpa|fritz\.box)\.?$", re.I)
_APPLE_NAME = re.compile(
    r"^([A-Za-z]+s?)-(iPhone|iPad|iPod|MacBook(?:-(?:Pro|Air))?|iMac|Mac-(?:mini|Pro|Studio)|Apple-Watch|Apple-TV)$"
)
_MAC_LIKE = re.compile(r"^([0-9a-f]{2}[:\-.]){5}[0-9a-f]{2}$|^[0-9a-f]{12}$", re.I)
_VENDOR_NOISE = re.compile(
    r"[,.]|\b(co|corp|corporation|inc|incorporated|ltd|limited|llc|gmbh|ag|bv|sa|plc|"
    r"electronics|technologies|technology|labs|international|holdings|group|company|"
    r"communications|systems)\b",
    re.I,
)


def _s(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def uses_private_address(device: dict) -> bool:
    if _s(device.get("vendor")) == PRIVATE_VENDOR or device.get("mac_randomized"):
        return True
    mac = re.sub(r"[^0-9a-fA-F]", "", _s(device.get("mac")))
    if len(mac) == 12:
        return int(mac[1], 16) in (2, 6, 10, 14)
    return False


def clean_hostname(value) -> str | None:
    """Return a presentable hostname, or None when it is junk."""
    name = clean_custom_name(_s(value))
    if not name:
        return None
    name = _HOST_SUFFIX.sub("", name).strip()
    if not name or name.lower() in _JUNK_HOSTNAMES or _MAC_LIKE.match(name):
        return None
    try:
        ipaddress.ip_address(name)
        return None
    except ValueError:
        pass
    if re.fullmatch(r"[\d.\-_:]+", name):
        return None
    match = _APPLE_NAME.match(name)
    if match:
        name = name.replace("-", " ")
    return name[:MAX_PRESENTED_NAME].strip() or None


def _vendor_label(vendor) -> str | None:
    text = _s(vendor)
    if not text or text == PRIVATE_VENDOR or text.lower() in _JUNK_HOSTNAMES:
        return None
    label = re.sub(r"\s+", " ", _VENDOR_NOISE.sub(" ", text)).strip()
    return label or text


def _is_chip_maker(vendor) -> bool:
    from backend.insights.vulnerabilities import is_chip_maker

    return is_chip_maker(vendor)


def _vendor_type_name(device: dict) -> str | None:
    vendor = _vendor_label(device.get("vendor"))
    noun = TYPE_NOUNS.get(_s(device.get("device_type")).lower())
    if vendor and noun:
        return vendor if noun.lower() in vendor.lower() else f"{vendor} {noun}"
    if vendor and not _is_chip_maker(device.get("vendor")):
        # "Unnamed" says this is our description, not a name somebody gave it.
        return f"Unnamed {vendor} device"
    if noun:
        return noun[0].upper() + noun[1:]
    return None


# Characters that render as blank but are not whitespace or control characters.
_BLANK_FILLERS = {"\u115f", "\u1160", "\u3164", "\uffa0", "\u2800", "\u180e"}
MAX_PRESENTED_NAME = 64


def clean_custom_name(value) -> str:
    """NFC-normalise, strip control/format characters, collapse whitespace."""
    text = unicodedata.normalize("NFC", str(value or ""))
    out = []
    for ch in text:
        if ch.isspace() or ch in _BLANK_FILLERS:
            out.append(" ")
        elif not unicodedata.category(ch).startswith("C"):
            out.append(ch)
    text = "".join(out)
    return re.sub(r" +", " ", text).strip()


def compute_display_name(device: dict) -> str:
    custom = clean_custom_name(device.get("custom_name"))
    if custom:
        return custom
    friendly = clean_hostname(device.get("friendly_name"))
    if friendly:
        return friendly
    host = clean_hostname(device.get("hostname"))
    if host:
        return host
    model = clean_hostname(device.get("model"))
    if model:
        return model
    return _vendor_type_name(device) or UNKNOWN_NAME


def device_name_fields(device: dict) -> dict:
    """Return ``display_name`` and ``uses_private_address`` for a device dict."""
    return {
        "display_name": compute_display_name(device),
        "uses_private_address": uses_private_address(device),
    }
