"""Match device makers against CISA's Known Exploited Vulnerabilities catalog.

The catalog (stored locally in ``cisa_kev`` by backend.monitor.cisa_kev) lists
vulnerabilities attackers are actively exploiting, keyed by vendor and
product. Home Radar usually knows only a device's *manufacturer* (from its MAC
address), not its exact model or firmware, so every result here is phrased as
"products from this maker", never "this device is vulnerable".

Matching is intentionally strict: a device vendor string only matches when it
normalizes to one of the curated brands below, and the catalog side matches the
same brand by exact normalized vendor name. Network-chip makers (Espressif,
Realtek, Qualcomm, ...) are never matched, because the MAC address of a smart
plug or laptop often names the Wi-Fi chip's maker rather than the product's.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from backend.db import models
from backend.insights import device_display_name
from backend.insights.naming import friendly_vendor, identity_fields

SAMPLE_FLAG = "cisa_kev_catalog_is_sample"

# brand key -> (display name, device-vendor prefixes, catalog vendor names)
BRANDS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "tplink": ("TP-Link", ("tplink",), ("TP-Link",)),
    "netgear": ("NETGEAR", ("netgear",), ("NETGEAR",)),
    "dlink": ("D-Link", ("dlink",), ("D-Link",)),
    "asus": ("ASUS", ("asus",), ("ASUS",)),
    "zyxel": ("Zyxel", ("zyxel",), ("Zyxel",)),
    "linksys": ("Linksys", ("linksys", "ciscolinksys", "belkinlinksys"), ("Linksys",)),
    "cisco": ("Cisco", ("cisco",), ("Cisco",)),
    "ubiquiti": ("Ubiquiti", ("ubiquiti",), ("Ubiquiti",)),
    "mikrotik": ("MikroTik", ("mikrotik", "routerboard"), ("MikroTik",)),
    "draytek": ("DrayTek", ("draytek",), ("DrayTek",)),
    "tenda": ("Tenda", ("tenda",), ("Tenda",)),
    "synology": ("Synology", ("synology",), ("Synology",)),
    "qnap": ("QNAP", ("qnap",), ("QNAP",)),
    "hikvision": ("Hikvision", ("hikvision",), ("Hikvision",)),
    "dahua": ("Dahua", ("dahua",), ("Dahua",)),
    "reolink": ("Reolink", ("reolink",), ("Reolink",)),
    "geovision": ("GeoVision", ("geovision",), ("GeoVision",)),
    "samsung": ("Samsung", ("samsung",), ("Samsung",)),
    "apple": ("Apple", ("apple",), ("Apple",)),
    "google": ("Google", ("google",), ("Google",)),
    "microsoft": ("Microsoft", ("microsoft",), ("Microsoft",)),
    "fortinet": ("Fortinet", ("fortinet",), ("Fortinet",)),
    "dell": ("Dell", ("dell",), ("Dell",)),
    "gigabyte": ("GIGABYTE", ("gigabyte",), ("GIGABYTE",)),
    "lenovo": ("Lenovo", ("lenovo",), ("Lenovo",)),
    "lg": ("LG", ("lgelectronics",), ("LG",)),
    "sony": ("Sony", ("sony",), ("Sony",)),
    "roku": ("Roku", ("roku",), ("Roku",)),
    "amazon": ("Amazon", ("amazon",), ("Amazon",)),
    "xiaomi": ("Xiaomi", ("xiaomi",), ("Xiaomi",)),
    "huawei": ("Huawei", ("huawei",), ("Huawei",)),
    "belkin": ("Belkin", ("belkin",), ("Belkin",)),
}

CHIP_MAKERS = (
    "espressif", "realtek", "mediatek", "qualcomm", "broadcom", "intel", "murata",
    "azurewave", "honhai", "foxconn", "liteon", "texasinstruments", "siliconlabs",
    "marvell", "nordicsemiconductor", "cypress", "infineon", "nxp", "ampak",
    "universalglobalscientific", "armlimited",
)

_LOCATION_WORDS = frozenset({
    "hangzhou", "zhejiang", "shenzhen", "guangdong", "guangzhou", "beijing",
    "shanghai", "fujian", "xiamen", "dongguan", "suzhou", "nanjing",
})

_PREFIX_TO_BRAND = sorted(
    ((prefix, key) for key, (_, prefixes, _) in BRANDS.items() for prefix in prefixes),
    key=lambda item: -len(item[0]),
)


def normalize_vendor(value: str | None) -> str:
    """Lowercase, drop punctuation and leading city/province names, join tokens."""
    tokens = re.findall(r"[a-z0-9]+", (value or "").lower())
    while tokens and tokens[0] in _LOCATION_WORDS:
        tokens.pop(0)
    return "".join(tokens)


def is_chip_maker(vendor: str | None) -> bool:
    compact = normalize_vendor(vendor)
    return bool(compact) and (compact == "arm" or compact.startswith(CHIP_MAKERS))


def brand_for_vendor(vendor: str | None) -> str | None:
    """Return the curated brand key for a device vendor string, or None."""
    compact = normalize_vendor(vendor)
    if not compact or is_chip_maker(vendor):
        return None
    for prefix, key in _PREFIX_TO_BRAND:
        if compact.startswith(prefix):
            return key
    return None


_CATALOG_VENDOR_TO_BRAND = {
    normalize_vendor(name): key for key, (_, _, names) in BRANDS.items() for name in names
}


def brand_for_catalog_vendor(vendor_project: str | None) -> str | None:
    return _CATALOG_VENDOR_TO_BRAND.get(normalize_vendor(vendor_project))


# Only these kinds of devices are checked: they are the ones whose own firmware
# CISA's list is about. Phones, laptops, consoles and unknown devices are not.
RECENT_MONTHS = 24

# device_type (as the fingerprinter names it) -> (category, plural-ready label)
_TYPE_CATEGORY = {
    "router": "router",
    "access_point": "router",
    "iot_camera": "camera",
    "camera": "camera",
    "doorbell": "camera",
    "nas": "nas",
    "smart_tv": "tv",
    "tv": "tv",
    "streaming_device": "tv",
    "printer": "printer",
}
_CATEGORY_LABEL = {
    "router": "router",
    "camera": "camera",
    "nas": "NAS",
    "tv": "TV or streaming-device",
    "printer": "printer",
}

# Product / vulnerability-name words that tie a catalog entry to a device kind.
_CATEGORY_KEYWORDS = {
    "router": r"routers?|gateways?|modems?|wireless|wi-?fi|access points?|firewalls?|vpn|multiple devices"
    r"|multiple routers|\bdir-\w+|\brt-\w+|\btl-\w+|\bwr\d+|\bar\d+",
    "camera": r"cameras?|ipc|nvr|dvr|video|surveillance|webcam|ip cam",
    "nas": r"nas|diskstation|dsm|qts|quts|storage|photo station|file station",
    "tv": r"tv|tizen|webos|roku|streaming|android tv|fire os|set-top",
    "printer": r"printers?|mfp|laserjet|officejet|multifunction|print",
}

# Brands whose products are essentially all one device kind, so any catalog
# entry for them is relevant to that kind. Everyone else must match by keyword
# (a Samsung TV is not a Galaxy phone).
_SPECIALIST_BRANDS = {
    "tplink": "router", "netgear": "router", "dlink": "router", "zyxel": "router",
    "linksys": "router", "ubiquiti": "router", "mikrotik": "router", "draytek": "router",
    "tenda": "router", "synology": "nas", "qnap": "nas", "hikvision": "camera",
    "dahua": "camera", "reolink": "camera", "geovision": "camera", "roku": "tv",
}


def device_category(device_type: str | None) -> str | None:
    return _TYPE_CATEGORY.get((device_type or "").strip().lower())


def _entry_matches_category(entry: dict, category: str, brand_key: str) -> bool:
    if _SPECIALIST_BRANDS.get(brand_key) == category:
        return True
    text = f"{entry.get('product') or ''} {entry.get('vulnerability_name') or ''}".lower()
    return re.search(rf"(?<![a-z0-9])(?:{_CATEGORY_KEYWORDS[category]})(?![a-z0-9])", text) is not None


def _is_recent(entry: dict, today: date) -> bool:
    if (entry.get("ransomware_use") or "").lower() == "known":
        return True
    try:
        added = date.fromisoformat(str(entry.get("date_added"))[:10])
    except ValueError:
        return False
    return added >= today - timedelta(days=round(RECENT_MONTHS * 30.44))


def relevant_entries(entries: list[dict], category: str, brand_key: str, today: date | None = None) -> list[dict]:
    today = today or date.today()
    return [
        item for item in entries
        if _entry_matches_category(item, category, brand_key) and _is_recent(item, today)
    ]


def catalog_meta(conn) -> dict:
    row = conn.execute("SELECT COUNT(*) AS size, MAX(updated_at) AS updated FROM cisa_kev").fetchone()
    size = int(row["size"] or 0)
    # An explicit flag written when the demo sample is seeded (and cleared by a
    # real download), never inferred from the catalog's size.
    is_sample = size > 0 and models.get_setting(conn, SAMPLE_FLAG) == "true"
    return {
        "catalog_size": size,
        "catalog_updated_at": row["updated"],
        "last_updated": row["updated"],
        "catalog_is_sample": is_sample,
    }


def _catalog_by_brand(conn) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    rows = conn.execute(
        """SELECT cve_id, vendor_project, product, vulnerability_name, date_added, ransomware_use
           FROM cisa_kev"""
    ).fetchall()
    for row in rows:
        brand = brand_for_catalog_vendor(row["vendor_project"])
        if brand:
            grouped.setdefault(brand, []).append(dict(row))
    for entries in grouped.values():
        entries.sort(key=lambda item: (item["date_added"] or "", item["cve_id"]), reverse=True)
    return grouped


def _device_entry(
    device: dict, catalog: dict[str, list[dict]], is_sample: bool = False, today: date | None = None
) -> dict:
    vendor = device.get("vendor")  # the raw registry text: what the matching rules are written for
    brand_key = brand_for_vendor(vendor)
    brand_entries = catalog.get(brand_key, []) if brand_key else []
    brand = BRANDS[brand_key][0] if brand_key else None
    category = device_category(device.get("device_type"))
    entries: list[dict] = []
    action = None
    if not vendor:
        status, advice = "no_vendor", "Home Radar doesn't know who made this device yet."
    elif is_chip_maker(vendor):
        status = "chip_maker"
        advice = (
            f"{friendly_vendor(vendor)} makes network chips used inside many brands' products, so it doesn't "
            "identify this device's brand. Home Radar doesn't match it against the catalog."
        )
    elif not brand_key:
        status, advice = "unknown_brand", "Home Radar couldn't match this maker to the CISA catalog."
    elif category is None:
        status = "nothing_relevant"
        advice = (
            "Nothing relevant to check for this device. Home Radar only matches CISA's list of "
            "actively exploited vulnerabilities against routers, cameras, NAS drives, TVs and printers."
        )
    else:
        label = _CATEGORY_LABEL[category]
        entries = relevant_entries(brand_entries, category, brand_key, today)
        if entries:
            status = "catalog_matches"
            noun = "issue" if len(entries) == 1 else "issues"
            source = "From a demo sample of CISA's catalog: " if is_sample else ""
            advice = (
                f"{source}{len(entries)} recent actively-exploited {label} {noun} from {brand}. "
                "That doesn't mean this device is affected, but check for firmware updates."
            )
            action = "Check for firmware updates"
        elif is_sample and not brand_entries:
            status = "not_in_sample"
            advice = (
                f"The demo sample of CISA's catalog doesn't cover {brand}. "
                "Download the full catalog from Settings for a real check."
            )
        else:
            status = "no_known"
            advice = f"CISA lists no recent actively exploited {label} issues from {brand}."
    return {
        **identity_fields(device),
        "device_id": device["id"],
        "name": device_display_name(device),
        "vendor": friendly_vendor(vendor),
        "brand": brand,
        "device_category": category,
        "status": status,
        "kev_count": len(entries),
        "total_brand_entries": len(brand_entries),
        "action": action,
        "recent": [
            {
                "cve_id": item["cve_id"],
                "product": item["product"],
                "vulnerability_name": item["vulnerability_name"],
                "date_added": item["date_added"],
                "known_ransomware_use": (item["ransomware_use"] or "").lower() == "known",
            }
            for item in entries[:5]
        ],
        "advice": advice,
    }


_EMPTY_MESSAGE = (
    "The CISA catalog hasn't been downloaded yet. Update it from Settings to check your devices."
)


def check_household(conn, devices: list[dict] | None = None) -> dict:
    meta = catalog_meta(conn)
    if not meta["catalog_size"]:
        return {"status": "catalog_empty", "message": _EMPTY_MESSAGE, **meta, "devices": []}
    catalog = _catalog_by_brand(conn)
    devices = [
        _device_entry(device, catalog, meta["catalog_is_sample"])
        for device in (devices if devices is not None else models.list_devices(conn))
    ]
    devices.sort(key=lambda item: (-item["kev_count"], item["name"]))
    return {
        "status": "ok",
        **meta,
        "devices_with_matches": sum(1 for item in devices if item["kev_count"]),
        "devices": devices,
    }


def check_device(conn, device: dict) -> dict:
    meta = catalog_meta(conn)
    if not meta["catalog_size"]:
        return {"status": "catalog_empty", "message": _EMPTY_MESSAGE, **meta, "device": None}
    entry = _device_entry(device, _catalog_by_brand(conn), meta["catalog_is_sample"])
    return {"status": "ok", **meta, "device": entry}
