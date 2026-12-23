"""Human-friendly device and maker names, the only place either is worked out.

``display_name`` precedence: custom name, friendly hostname, model string, then a
description Home Radar makes up: "<Maker> <device type>", or "<Type> (private
address)" when a hidden hardware address leaves the maker unknown, then "Unknown
device".

Everything that shows a device uses ``compute_display_name`` (or ``display_names``
for a list of ids), and everything that shows a maker uses ``friendly_vendor``, so
one device is never called two things. ``devices.vendor`` itself keeps the raw
registry text, because the classifier and the CISA matching read that.
"""
from __future__ import annotations

import ipaddress
import re
import unicodedata
from collections.abc import Iterable
from functools import lru_cache

from backend.discovery.classifier_data import VENDOR_INFO, normalize_vendor
from backend.discovery.oui_lookup import is_randomized_mac

PRIVATE_VENDOR = "Private / randomized MAC"
UNKNOWN_NAME = "Unknown device"
PRIVATE_ADDRESS_PHRASE = "uses a private Wi-Fi address"
PRIVATE_NAME = "{type} (private address)"

TYPE_NOUNS = {
    "access_point": "access point",
    "camera": "camera",
    "computer": "computer",
    "doorbell": "doorbell",
    "game_console": "game console",
    "iot_camera": "camera",
    "iot_device": "smart device",
    "laptop": "laptop",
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


def type_words(device_type) -> str:
    """"iot_device" -> "smart device": what a sentence calls a kind of device."""
    kind = str(device_type or "unknown").strip().lower()
    return TYPE_NOUNS.get(kind) or kind.replace("_", " ")


def with_article(words: str) -> str:
    """"access point" -> "an access point"."""
    return f"{'an' if words[:1].lower() in tuple('aeiou') else 'a'} {words}"


_JUNK_HOSTNAMES = {"unknown", "localhost", "none", "null", "n/a", "na", "*", "?", "-", "(unknown)", "unnamed"}
_HOST_SUFFIX = re.compile(r"\.(local|lan|home|localdomain|internal|home\.arpa|fritz\.box)\.?$", re.I)
_APPLE_NAME = re.compile(
    r"^([A-Za-z]+s?)-(iPhone|iPad|iPod|MacBook(?:-(?:Pro|Air))?|iMac|Mac-(?:mini|Pro|Studio)|Apple-Watch|Apple-TV)$"
)
_MAC_LIKE = re.compile(r"^([0-9a-f]{2}[:\-.]){5}[0-9a-f]{2}$|^[0-9a-f]{12}$", re.I)

# Makers families know that the classifier has no rule for (it only lists makers that
# hint at a device type). Keys are the first words of the registry name, lowercase.
_KNOWN_MAKERS = {
    "asustek": "ASUS", "asus": "ASUS", "avm": "AVM", "blackberry": "BlackBerry",
    "bskyb": "Sky", "buffalo": "Buffalo", "cisco linksys": "Linksys", "linksys": "Linksys",
    "d link": "D-Link", "fujitsu": "Fujitsu", "giga byte": "Gigabyte", "gigabyte": "Gigabyte",
    "h3c": "H3C", "new h3c": "H3C", "hon hai": "Foxconn", "foxconn": "Foxconn",
    "honor": "Honor", "htc": "HTC", "humax": "Humax", "infinix": "Infinix",
    "integrated device": "Integrated Device Technology",
    "itel": "itel", "lcfc": "Lenovo", "lite on": "Lite-On", "liteon": "Lite-On",
    "motorola": "Motorola", "nokia": "Nokia", "oneplus": "OnePlus", "oppo": "OPPO",
    "oracle virtualbox": "VirtualBox", "quanta": "Quanta", "realme": "realme",
    "rim": "BlackBerry", "routerboard": "MikroTik", "sagemcom": "Sagemcom", "sharp": "Sharp",
    "silicon laboratories": "Silicon Labs", "skyworth": "Skyworth", "tct mobile": "TCL",
    "tecno": "Tecno", "texas instruments": "Texas Instruments", "toshiba": "Toshiba",
    "vivo": "vivo", "zte": "ZTE", "zyxel": "Zyxel",
}
_KNOWN_MAKER_ORDER = sorted(_KNOWN_MAKERS, key=len, reverse=True)
# Registry rows that name no maker at all.
_NOT_A_MAKER = {"private", "ieee registration authority", "unknown"}
_PLACES = {
    "beijing", "chongqing", "dongguan", "fujian", "guangdong", "guangzhou", "hangzhou",
    "nanjing", "shanghai", "shenzhen", "sichuan", "suzhou", "xiamen", "zhejiang",
}
# Company forms and filler that end a registry name ("Co., Ltd", "Technologies Inc.").
_COMPANY_WORDS = {
    "a/s", "ab", "ag", "as", "b.v", "bhd", "bv", "co", "company", "corp", "corporate",
    "corporation", "device", "electronic", "electronics", "gmbh", "group", "holding", "holdings", "inc",
    "incorporated", "ind", "international", "kg", "l.l.c", "labs", "limited", "llc", "lt", "ltd",
    "n.v", "nv", "oy", "oyj", "plc", "pte", "pty", "s.a", "s.p.a", "s.r.l", "sa", "sas", "sdn",
    "spa", "srl", "communication", "communications", "systems", "technologies", "technology", "&",
}
MAX_VENDOR_NAME = 40


def _s(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def uses_private_address(device: dict) -> bool:
    if _s(device.get("vendor")) == PRIVATE_VENDOR or device.get("mac_randomized"):
        return True
    return is_randomized_mac(_s(device.get("mac")))


def clean_hostname(value) -> str | None:
    """Return a presentable hostname, or None when it is junk."""
    name = clean_announced(_s(value))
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


def _starts_with_words(text: str, words: str) -> bool:
    return text == words or text.startswith(words + " ")


def _maker_part(text: str) -> str:
    """"Motorola Mobility LLC, a Lenovo Company" -> "Motorola Mobility LLC"; "LCFC(HeFei) Ltd" -> "LCFC Ltd"."""
    core = re.sub(r",\s+an?\s.*$", "", text, flags=re.I)
    return re.sub(r"\([^)]*\)?", " ", core).strip() or text


def _without_places(words: list[str]) -> list[str]:
    """Drop the city or province a registry name starts with, unless it is the whole name."""
    while len(words) > 1 and words[0].lower() in _PLACES:
        words = words[1:]
    return words


def _known_maker(text: str, core: str) -> str | None:
    """The household name of a maker Home Radar has a rule for."""
    joined = " ".join(_without_places(re.sub(r"[^a-z0-9]+", " ", core.lower()).split()))
    for known in _KNOWN_MAKER_ORDER:
        if _starts_with_words(joined, known):
            return _KNOWN_MAKERS[known]
    key = normalize_vendor(text) or normalize_vendor(joined)
    return VENDOR_INFO[key][0] if key else None


def _trim_company_words(core: str) -> str:
    """Any other maker: its registry name without the place, company form and shouting."""
    parts = [part for part in re.split(r"[\s,]+", core) if part.strip(".")]
    while len(parts) > 1 and parts[-1].lower().strip(".") in _COMPANY_WORDS:
        parts.pop()
    # "BILIAN" reads as a name in lower case; short names (IBM, 3COM) stay as they are.
    parts = [p.capitalize() if len(p) > 4 and p.isupper() and p.isalpha() else p for p in _without_places(parts)]
    while len(parts) > 1 and len(" ".join(parts)) > MAX_VENDOR_NAME:
        parts.pop()
    return " ".join(parts).rstrip(".,").strip()[:MAX_VENDOR_NAME].strip()


@lru_cache(maxsize=2048)
def _friendly_vendor(text: str) -> str | None:
    text = clean_custom_name(text.replace("\uff0c", ","))
    if not text or text == PRIVATE_VENDOR or text.lower() in _JUNK_HOSTNAMES | _NOT_A_MAKER:
        return None
    core = _maker_part(text)
    return _known_maker(text, core) or _trim_company_words(core) or None


def friendly_vendor(vendor) -> str | None:
    """The maker name a person would use ("Apple", not "Apple, Inc."), or None.

    None means nobody knows who made the device: an empty or placeholder value, or a
    registry row that hides its owner. For showing only; match on the raw value.
    """
    return _friendly_vendor(_s(vendor)[:200])


def _is_chip_maker(vendor) -> bool:
    from backend.insights.vulnerabilities import is_chip_maker

    return is_chip_maker(vendor)


def _description(device: dict) -> str:
    """What to call a device that has no name of its own."""
    noun = TYPE_NOUNS.get(_s(device.get("device_type")).lower())
    # The brand is what the classifier recognised (a Shelly plug), the vendor only who
    # made its network chip (Espressif), so the brand wins when there is one.
    maker = clean_custom_name(_s(device.get("brand")))[:MAX_VENDOR_NAME] or friendly_vendor(device.get("vendor"))
    if maker and noun:
        return maker if noun.lower() in maker.lower() else f"{maker} {noun}"
    if maker and not _is_chip_maker(maker):
        # "Analog Devices" already says so.
        return maker if maker.lower().endswith((" device", " devices")) else f"{maker} device"
    if uses_private_address(device):
        kind = noun or "device"
        return PRIVATE_NAME.format(type=kind[0].upper() + kind[1:])
    return noun[0].upper() + noun[1:] if noun else UNKNOWN_NAME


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


def clean_announced(value, limit: int = MAX_PRESENTED_NAME) -> str:
    """One short, single-line text from something a device says about itself.

    Every announced name and model goes through here where it enters (SSDP, mDNS,
    reverse DNS), so line breaks, invisible characters and links cannot reach an
    alert or the weekly email.
    """
    text = clean_custom_name(str(value or "")[: limit * 4])
    return text.replace("://", " ")[:limit].strip()


def _own_name(device: dict) -> str | None:
    """The name the family or the device itself chose, if there is one."""
    custom = clean_custom_name(device.get("custom_name"))
    if custom:
        return custom
    friendly = clean_hostname(device.get("friendly_name"))
    if friendly:
        return friendly
    host = clean_hostname(device.get("hostname"))
    if host:
        return host
    return clean_hostname(device.get("model"))


def has_own_name(device: dict) -> bool:
    """False when ``compute_display_name`` is a description Home Radar made up."""
    return _own_name(device) is not None


def compute_display_name(device: dict) -> str:
    return _own_name(device) or _description(device)


def device_name_fields(device: dict) -> dict:
    """The computed naming fields every device payload carries."""
    return {
        "display_name": compute_display_name(device),
        "vendor_name": friendly_vendor(device.get("vendor")),
        "uses_private_address": uses_private_address(device),
    }


# What a client needs to say a made-up description ("Espressif smart device") in the
# reader's own language: the same sources compute_display_name reads.
_IDENTITY_KEYS = ("custom_name", "friendly_name", "hostname", "model", "vendor", "brand", "device_type")


def identity_fields(device: dict) -> dict:
    """Naming fields for payloads that list devices without being device payloads."""
    return {**{key: device.get(key) for key in _IDENTITY_KEYS}, **device_name_fields(device)}


def identities(conn, device_ids: Iterable[int | None]) -> dict[int, dict]:
    """``{device id: naming fields}`` for the given ids; unknown ids are left out.

    Sent beside a sentence that names a device ("Espressif smart device joined your
    network"), so the dashboard knows whose words the name is: a description of ours it
    may put in the reader's language, or a name it must leave alone.
    """
    wanted = sorted({int(i) for i in device_ids if i is not None})
    found: dict[int, dict] = {}
    for start in range(0, len(wanted), 500):
        chunk = wanted[start:start + 500]
        marks = ",".join("?" * len(chunk))
        for row in conn.execute(f"SELECT * FROM devices WHERE id IN ({marks})", chunk):  # nosec B608 - placeholders only
            found[row["id"]] = identity_fields(dict(row))
    return found


def display_names(conn, device_ids: Iterable[int | None]) -> dict[int, str]:
    """``{device id: display name}`` for the given ids; unknown ids are left out."""
    return {device_id: named["display_name"] for device_id, named in identities(conn, device_ids).items()}
