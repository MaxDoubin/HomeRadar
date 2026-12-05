"""Rule tables and matching helpers for the device classifier.

Matching is token based: every field (hostname, model, friendly name, ...) is split on
``[^a-z0-9]`` and rule patterns match whole tokens, never arbitrary substrings.

Pattern syntax (each pattern is a space separated sequence of consecutive tokens):

* ``word``      the token must equal ``word``
* ``word*``     the token must start with ``word`` (use only for distinctive prefixes)
* ``re:expr``   the token must fully match the regular expression
* ``~word``     substring of a token; only allowed for distinctive words of 7+ chars
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Callable, Optional

# --------------------------------------------------------------------------- tokens

_SPLIT = re.compile(r"[^a-z0-9]+")


def tokenize(text: Optional[str]) -> list[str]:
    if not text:
        return []
    return [token for token in _SPLIT.split(str(text).lower()) if token]


class _Pattern:
    __slots__ = ("text", "substring", "parts")

    def __init__(self, text: str) -> None:
        self.text = text
        self.substring: Optional[str] = None
        self.parts: list[Callable[[str], bool]] = []
        if text.startswith("~"):
            word = text[1:]
            if len(word) < 7:
                raise ValueError(f"substring pattern too short: {text}")
            self.substring = word
            return
        for part in text.split(" "):
            self.parts.append(_compile_part(part))

    def label(self) -> str:
        return self.text.lstrip("~").replace("re:", "").replace("*", "")

    def matches(self, tokens: list[str]) -> bool:
        if self.substring is not None:
            return any(self.substring in token for token in tokens)
        size = len(self.parts)
        for start in range(len(tokens) - size + 1):
            if all(self.parts[i](tokens[start + i]) for i in range(size)):
                return True
        return False


def _compile_part(part: str) -> Callable[[str], bool]:
    if part.startswith("re:"):
        regex = re.compile(part[3:])
        return lambda token: regex.fullmatch(token) is not None
    if part.endswith("*"):
        prefix = part[:-1]
        return lambda token: token.startswith(prefix)
    return lambda token: token == part


@lru_cache(maxsize=None)
def compile_pattern(text: str) -> _Pattern:
    return _Pattern(text)


# --------------------------------------------------------------------- signal classes

# Independent signal classes. Ports, mDNS services and SSDP data are reliable; the
# vendor (OUI) is weaker; names are the least reliable because users rename devices.
CLASS_WEIGHT = {"port": 1.0, "mdns": 1.0, "ssdp": 1.0, "vendor": 0.8, "name": 0.75}
CLASS_RAW_CAP = 14  # max raw points one class may contribute to one category

# Earlier wins ties (explicit, not alphabetical).
CATEGORY_PRIORITY = (
    "game_console", "doorbell", "iot_camera", "thermostat", "smart_plug",
    "smart_home_hub", "smart_speaker", "streaming_device", "smart_tv", "phone",
    "tablet", "wearable", "nas", "computer", "printer", "media_server",
    "access_point", "router", "network_switch", "server", "virtual_machine",
    "iot_device",
)

# ------------------------------------------------------------------------- vendors

_VENDOR_DROP = {"inc", "ltd", "co", "corp", "corporation", "llc", "gmbh", "limited",
                "company", "ag", "sa", "plc", "bv", "b", "v", "com", "the"}

# normalized vendor prefix -> canonical key
VENDOR_ALIASES: dict[str, str] = {
    "amazon technologies": "amazon", "amazon": "amazon",
    "google": "google", "nest labs": "nest", "nest": "nest",
    "signify": "hue", "philips lighting": "hue", "philips hue": "hue",
    "sony interactive": "sony interactive", "sony": "sony",
    "apple": "apple", "samsung": "samsung", "microsoft": "microsoft",
    "hewlett packard enterprise": "hpe", "hewlett packard": "hp", "hp": "hp",
    "intel": "intel", "dell": "dell", "lenovo": "lenovo",
    "framework computer": "framework", "raspberry pi": "raspberry pi",
    "vmware": "vmware", "virtualbox": "virtualbox", "innotek": "virtualbox",
    "parallels": "parallels", "xen": "xen",
    "synology": "synology", "qnap": "qnap", "asustor": "asustor",
    "western digital": "western digital",
    "brother": "brother", "epson": "epson", "seiko epson": "epson", "xerox": "xerox",
    "lexmark": "lexmark", "kyocera": "kyocera", "ricoh": "ricoh", "canon": "canon",
    "hikvision": "hikvision", "hangzhou hikvision": "hikvision", "dahua": "dahua",
    "zhejiang dahua": "dahua", "axis communications": "axis", "axis": "axis",
    "reolink": "reolink", "amcrest": "amcrest", "wyze": "wyze", "arlo": "arlo",
    "ring": "ring", "ubiquiti": "ubiquiti", "aruba": "aruba", "ruckus": "ruckus",
    "netgear": "netgear", "tp link": "tp-link", "d link": "d-link", "arris": "arris",
    "eero": "eero", "cisco": "cisco", "juniper": "juniper", "mikrotik": "mikrotik",
    "roku": "roku", "vizio": "vizio", "tcl": "tcl", "hisense": "hisense",
    "lg electronics": "lg", "lg": "lg", "sonos": "sonos", "bose": "bose",
    "ecobee": "ecobee", "espressif": "espressif", "tuya": "tuya", "shelly": "shelly",
    "allterco": "shelly", "nintendo": "nintendo", "valve": "valve", "garmin": "garmin",
    "fitbit": "fitbit", "belkin": "belkin", "xiaomi": "xiaomi", "huawei": "huawei",
}

# canonical key -> (display brand, ((category, vendor-only points), ...))
VENDOR_INFO: dict[str, tuple[str, tuple[tuple[str, int], ...]]] = {
    "amazon": ("Amazon", ()), "google": ("Google", ()), "nest": ("Google", ()),
    "hue": ("Philips Hue", (("smart_home_hub", 7),)),
    "sony interactive": ("Sony", (("game_console", 9),)), "sony": ("Sony", ()),
    "apple": ("Apple", ()), "samsung": ("Samsung", ()), "microsoft": ("Microsoft", ()),
    "hp": ("HP", (("printer", 2), ("computer", 2))),
    "hpe": ("HPE", (("computer", 2), ("server", 3))),
    "intel": ("Intel", (("computer", 2),)), "dell": ("Dell", (("computer", 3),)),
    "lenovo": ("Lenovo", (("computer", 3),)),
    "framework": ("Framework", (("computer", 4),)),
    "raspberry pi": ("Raspberry Pi", (("computer", 6),)),
    "vmware": ("VMware", (("virtual_machine", 9),)),
    "virtualbox": ("VirtualBox", (("virtual_machine", 9),)),
    "parallels": ("Parallels", (("virtual_machine", 9),)),
    "xen": ("Xen", (("virtual_machine", 9),)),
    "synology": ("Synology", (("nas", 9),)), "qnap": ("QNAP", (("nas", 9),)),
    "asustor": ("Asustor", (("nas", 9),)),
    "western digital": ("Western Digital", (("nas", 3),)),
    "brother": ("Brother", (("printer", 7),)), "epson": ("Epson", (("printer", 7),)),
    "xerox": ("Xerox", (("printer", 7),)), "lexmark": ("Lexmark", (("printer", 7),)),
    "kyocera": ("Kyocera", (("printer", 7),)), "ricoh": ("Ricoh", (("printer", 7),)),
    "canon": ("Canon", (("printer", 4),)),
    "hikvision": ("Hikvision", (("iot_camera", 8),)),
    "dahua": ("Dahua", (("iot_camera", 8),)), "axis": ("Axis", (("iot_camera", 8),)),
    "reolink": ("Reolink", (("iot_camera", 8),)),
    "amcrest": ("Amcrest", (("iot_camera", 8),)), "wyze": ("Wyze", (("iot_camera", 5),)),
    "arlo": ("Arlo", (("iot_camera", 7),)), "ring": ("Ring", (("doorbell", 8),)),
    "ubiquiti": ("Ubiquiti", (("access_point", 5),)),
    "aruba": ("Aruba", (("access_point", 7),)), "ruckus": ("Ruckus", (("access_point", 7),)),
    "netgear": ("Netgear", (("router", 3),)), "tp-link": ("TP-Link", (("router", 3),)),
    "d-link": ("D-Link", (("router", 3),)), "arris": ("Arris", (("router", 3),)),
    "eero": ("eero", (("router", 7),)), "cisco": ("Cisco", (("router", 5),)),
    "juniper": ("Juniper", (("router", 5),)), "mikrotik": ("MikroTik", (("router", 5),)),
    "roku": ("Roku", (("streaming_device", 10),)),
    "vizio": ("Vizio", (("smart_tv", 7),)), "tcl": ("TCL", (("smart_tv", 7),)),
    "hisense": ("Hisense", (("smart_tv", 7),)), "lg": ("LG", (("smart_tv", 3),)),
    "sonos": ("Sonos", (("smart_speaker", 9),)), "bose": ("Bose", (("smart_speaker", 7),)),
    "ecobee": ("Ecobee", (("thermostat", 10),)),
    "espressif": ("Espressif", (("iot_device", 6),)), "tuya": ("Tuya", (("iot_device", 6),)),
    "shelly": ("Shelly", (("iot_device", 6),)),
    "nintendo": ("Nintendo", (("game_console", 9),)), "valve": ("Valve", (("game_console", 8),)),
    "garmin": ("Garmin", (("wearable", 7),)), "fitbit": ("Fitbit", (("wearable", 8),)),
    "belkin": ("Belkin", ()), "xiaomi": ("Xiaomi", ()), "huawei": ("Huawei", ()),
}

_ALIAS_ORDER = sorted(VENDOR_ALIASES, key=len, reverse=True)


def normalize_vendor(vendor: Optional[str]) -> Optional[str]:
    """Map a raw OUI/manufacturer string to a canonical vendor key, or None."""
    tokens = [t for t in tokenize(vendor) if t not in _VENDOR_DROP]
    if not tokens:
        return None
    norm = " ".join(tokens)
    for alias in _ALIAS_ORDER:
        if norm == alias or norm.startswith(alias + " "):
            return VENDOR_ALIASES[alias]
    return None


# Rule tuple: (patterns, category, points, brand, product_family)
Rule = tuple[tuple[str, ...], str, int, Optional[str], Optional[str]]

# ---------------------------------------------------------------------- name rules

NAME_RULES: tuple[Rule, ...] = (
    # phones
    (("iphone*",), "phone", 12, "Apple", "iPhone"),
    (("android re:[0-9a-f]{6,16}",), "phone", 11, None, None),
    (("android",), "phone", 7, None, None),
    (("re:pixel\\d+\\w*", "pixel re:\\d+\\w*"), "phone", 11, "Google", "Pixel"),
    (("galaxy s*", "galaxy a*", "galaxy z*", "galaxy note*", "sm g*", "sm a*", "sm s*",
      "sm n*", "sm f*", "sm m*", "re:sm[gasnfm]\\d{3}\\w*"), "phone", 11, "Samsung", "Galaxy"),
    (("galaxy",), "phone", 8, "Samsung", "Galaxy"),
    (("oneplus*",), "phone", 11, "OnePlus", "OnePlus"),
    (("redmi*",), "phone", 11, "Xiaomi", "Redmi"),
    (("oppo*",), "phone", 10, "OPPO", None),
    (("realme*",), "phone", 10, "realme", None),
    (("phone",), "phone", 8, None, None),
    # tablets
    (("ipad*",), "tablet", 12, "Apple", "iPad"),
    (("galaxy tab*", "sm t*", "sm x*", "sm p*", "re:sm[txp]\\d{3}\\w*"),
     "tablet", 12, "Samsung", "Galaxy Tab"),
    (("kindle*",), "tablet", 11, "Amazon", "Kindle"),
    (("fire tablet", "firetablet*", "re:kf[a-z]{3,6}"), "tablet", 11, "Amazon", "Fire Tablet"),
    (("fire hd", "firehd*"), "tablet", 11, "Amazon", "Fire Tablet"),
    (("lenovo tab", "lenovotab*"), "tablet", 11, "Lenovo", None),
    (("tablet",), "tablet", 8, None, None),
    # streaming
    (("apple tv", "appletv*"), "streaming_device", 12, "Apple", "Apple TV"),
    (("~chromecast",), "streaming_device", 12, "Google", "Chromecast"),
    (("google tv", "googletv*"), "streaming_device", 11, "Google", "Google TV"),
    (("fire tv", "firetv*",
      "re:aft(?:mm|ss|ka|b|n|s|t|r|gazl|krt|bamr|east|ltmr|lft|ma|dn)\\w*"),
     "streaming_device", 12, "Amazon", "Fire TV"),
    (("roku*",), "streaming_device", 12, "Roku", "Roku"),
    (("android tv", "androidtv*"), "streaming_device", 12, None, "Android TV"),
    (("shield tv", "nvidia shield"), "streaming_device", 11, "NVIDIA", "Shield"),
    # smart tv
    (("smart tv", "smarttv*"), "smart_tv", 11, None, None),
    (("bravia*",), "smart_tv", 11, "Sony", "Bravia"),
    (("webos*", "lgwebos*"), "smart_tv", 11, "LG", "webOS"),
    (("tizen*",), "smart_tv", 10, "Samsung", "Samsung TV"),
    (("samsung tv", "samsungtv*", "tv samsung"), "smart_tv", 11, "Samsung", "Samsung TV"),
    (("vizio*",), "smart_tv", 11, "Vizio", None),
    (("hisense*",), "smart_tv", 11, "Hisense", None),
    (("tcl",), "smart_tv", 8, "TCL", None),
    (("tv",), "smart_tv", 7, None, None),
    # game consoles
    (("xbox*",), "game_console", 12, "Microsoft", "Xbox"),
    (("playstation*",), "game_console", 12, "Sony", "PlayStation"),
    (("ps5*",), "game_console", 12, "Sony", "PS5"),
    (("ps4*",), "game_console", 12, "Sony", "PS4"),
    (("nintendo*",), "game_console", 12, "Nintendo", "Nintendo Switch"),
    (("steam deck", "steamdeck*"), "game_console", 12, "Valve", "Steam Deck"),
    # speakers
    (("homepod*",), "smart_speaker", 14, "Apple", "HomePod"),
    (("sonos*",), "smart_speaker", 14, "Sonos", "Sonos"),
    (("echo", "echodot*", "echoshow*", "echo dot", "echo show", "echo studio", "echo pop",
      "echo flex", "echo auto", "echo input", "echo spot"),
     "smart_speaker", 14, "Amazon", "Echo"),
    (("alexa",), "smart_speaker", 6, None, None),
    (("google home*", "googlehome*"), "smart_speaker", 14, "Google", "Google Home"),
    (("nest mini", "nestmini*", "google home mini", "home mini"),
     "smart_speaker", 14, "Google", "Nest Mini"),
    (("nest audio", "nestaudio*"), "smart_speaker", 14, "Google", "Nest Audio"),
    (("nest hub*", "nesthub*"), "smart_speaker", 14, "Google", "Nest Hub"),
    (("bose*",), "smart_speaker", 10, "Bose", None),
    (("speaker",), "smart_speaker", 8, None, None),
    # hubs
    (("homeassistant*", "home assistant", "hassio*"), "smart_home_hub", 12,
     "Home Assistant", "Home Assistant"),
    (("hue bridge", "huebridge*"), "smart_home_hub", 12, "Philips Hue", "Hue"),
    (("philips hue", "hue"), "smart_home_hub", 8, "Philips Hue", "Hue"),
    (("smartthings*",), "smart_home_hub", 12, "Samsung", "SmartThings"),
    (("hubitat*", "homebridge*", "openhab*", "~zigbee2mqtt"), "smart_home_hub", 11, None, None),
    (("home hub",), "smart_home_hub", 8, None, None),
    # thermostats
    (("nest thermostat",), "thermostat", 12, "Google", "Nest Thermostat"),
    (("~thermostat",), "thermostat", 10, None, None),
    (("ecobee*",), "thermostat", 12, "Ecobee", "ecobee"),
    (("tstat*",), "thermostat", 9, None, None),
    # plugs / iot
    (("smart plug", "smartplug*", "smart outlet"), "smart_plug", 11, None, None),
    (("kasa",), "smart_plug", 10, "TP-Link", "Kasa"),
    (("re:hs1\\d{2}\\w*", "re:kp\\d{3}\\w*", "re:ep\\d{2}\\w*"), "smart_plug", 11,
     "TP-Link", "Kasa"),
    (("tapo p*", "re:tapop\\d+\\w*"), "smart_plug", 11, "TP-Link", "Tapo"),
    (("tapo c*", "re:tapoc\\d+\\w*"), "iot_camera", 11, "TP-Link", "Tapo"),
    (("tapo l*", "re:tapol\\d+\\w*"), "iot_device", 10, "TP-Link", "Tapo"),
    (("tapo",), "iot_device", 7, "TP-Link", "Tapo"),
    (("wemo*",), "smart_plug", 10, "Belkin", "Wemo"),
    (("shelly plug", "shellyplug*"), "smart_plug", 11, "Shelly", "Shelly Plug"),
    (("meross*",), "smart_plug", 8, "Meross", None),
    (("nest protect", "nestprotect*"), "iot_device", 11, "Google", "Nest Protect"),
    (("esp32*", "esp8266*", "espressif*", "esp re:[0-9a-f]{6}", "re:esp[0-9a-f]{6}"),
     "iot_device", 9, "Espressif", None),
    (("tuya*", "wled*", "tasmota*", "shelly*"), "iot_device", 9, None, None),
    # wearables
    (("apple watch", "applewatch*"), "wearable", 12, "Apple", "Apple Watch"),
    (("watch", "re:watch\\d+", "wearable*"), "wearable", 12, None, None),
    (("fitbit*",), "wearable", 12, "Fitbit", "Fitbit"),
    (("garmin*",), "wearable", 9, "Garmin", None),
    # computers
    (("~macbook",), "computer", 12, "Apple", "MacBook"),
    (("imac*",), "computer", 12, "Apple", "iMac"),
    (("macmini*", "mac mini", "mac studio", "macstudio*", "mac pro"), "computer", 12,
     "Apple", "Mac"),
    (("mac",), "computer", 8, "Apple", "Mac"),
    (("desktop", "laptop"), "computer", 10, None, "Windows PC"),
    (("pc", "windows pc"), "computer", 7, None, "Windows PC"),
    (("~thinkpad",), "computer", 11, "Lenovo", "ThinkPad"),
    (("~chromebook",), "computer", 11, "Google", "Chromebook"),
    (("~raspberrypi", "raspberry pi", "rpi"), "computer", 12, "Raspberry Pi", "Raspberry Pi"),
    (("~workstation", "notebook"), "computer", 8, None, None),
    (("surface*",), "computer", 9, "Microsoft", "Surface"),
    (("inspiron*", "latitude*", "xps", "optiplex*"), "computer", 9, "Dell", None),
    (("elitebook*", "probook*", "zbook*", "pavilion*"), "computer", 10, "HP", "HP Laptop"),
    # NAS
    (("synology*", "diskstation*"), "nas", 12, "Synology", "Synology"),
    (("re:ds\\d{3}\\w*",), "nas", 9, "Synology", "Synology"),
    (("qnap*",), "nas", 12, "QNAP", "QNAP"),
    (("nas",), "nas", 12, None, None),
    (("truenas*", "freenas*", "unraid*", "openmediavault*", "omv"), "nas", 11, None, None),
    (("mycloud*",), "nas", 11, "Western Digital", "My Cloud"),
    # printers
    (("~printer",), "printer", 12, None, None),
    (("~officejet", "~laserjet", "~deskjet", "re:npi[0-9a-f]{6}", "re:hp[0-9a-f]{6}"),
     "printer", 12, "HP", "HP Printer"),
    (("epson*",), "printer", 11, "Epson", None),
    (("brother", "re:brw[0-9a-f]{12}"), "printer", 11, "Brother", None),
    (("canon", "pixma*"), "printer", 11, "Canon", None),
    (("ricoh*", "xerox*", "lexmark*", "kyocera*"), "printer", 11, None, None),
    (("mfp",), "printer", 9, None, None),
    # cameras / doorbells
    (("camera*", "ipcam*", "webcam*"), "iot_camera", 11, None, None),
    (("cam",), "iot_camera", 9, None, None),
    (("wyze cam", "wyzecam*"), "iot_camera", 12, "Wyze", "Wyze Cam"),
    (("reolink*", "~hikvision", "dahua*", "amcrest*"), "iot_camera", 11, None, None),
    (("eufycam*", "eufy cam"), "iot_camera", 11, "Eufy", None),
    (("arlo",), "iot_camera", 10, "Arlo", None),
    (("nest cam", "nestcam*"), "iot_camera", 12, "Google", "Nest Cam"),
    (("dvr", "nvr"), "iot_camera", 8, None, None),
    (("~doorbell",), "doorbell", 12, None, None),
    (("ring",), "doorbell", 8, "Ring", "Ring"),
    (("ring doorbell", "ringdoorbell*"), "doorbell", 12, "Ring", "Ring"),
    (("nest doorbell", "nest hello"), "doorbell", 12, "Google", "Nest Doorbell"),
    # network gear
    (("router*", "firewall*", "openwrt*", "pfsense*", "opnsense*"), "router", 11, None, None),
    (("gateway",), "router", 8, None, None),
    (("dream machine", "udm*"), "router", 11, "Ubiquiti", "Dream Machine"),
    (("mikrotik*",), "router", 10, "MikroTik", None),
    (("archer*",), "router", 10, "TP-Link", "Archer"),
    (("deco",), "router", 8, "TP-Link", "Deco"),
    (("eero*",), "router", 10, "eero", "eero"),
    (("orbi*",), "router", 10, "Netgear", "Orbi"),
    (("fritz*",), "router", 10, "AVM", "FRITZ!Box"),
    (("nest wifi",), "router", 10, "Google", "Nest Wifi"),
    (("access point", "accesspoint*", "unifi ap", "wireless ap"), "access_point", 11, None, None),
    (("switch",), "network_switch", 7, None, None),
    (("unifi switch",), "network_switch", 11, "Ubiquiti", None),
    # servers / media
    (("plex", "plexmediaserver*"), "media_server", 11, "Plex", "Plex"),
    (("jellyfin*", "emby*"), "media_server", 11, None, None),
    (("kodi*",), "media_server", 9, "Kodi", None),
    (("server",), "server", 8, None, None),
    (("proxmox*", "esxi*"), "server", 10, None, None),
    (("homelab*", "home lab"), "server", 8, None, None),
    (("docker*",), "server", 7, None, None),
    (("pihole*", "pi hole"), "server", 9, "Pi-hole", "Pi-hole"),
)

# --------------------------------------------------------------------- mDNS services
# Substring match on the dotted service type (leading "_" keeps it boundary-safe).

SERVICE_RULES: tuple[Rule, ...] = (
    (("_ipp.", "_ipps.", "_printer.", "_pdl-datastream.", "_scanner."), "printer", 11,
     None, None),
    (("_googlecast.",), "streaming_device", 4, "Google", None),
    (("_androidtvremote",), "streaming_device", 11, None, "Android TV"),
    (("_airplay.",), "streaming_device", 6, "Apple", "AirPlay"),
    (("_raop.",), "smart_speaker", 5, None, None),
    (("_sonos.",), "smart_speaker", 12, "Sonos", "Sonos"),
    (("_amzn-wplay.", "_amzn-alexa."), "smart_speaker", 8, "Amazon", "Echo"),
    (("_spotify-connect.",), "smart_speaker", 4, None, None),
    (("_rtsp.",), "iot_camera", 9, None, None),
    (("_axis-video.",), "iot_camera", 11, "Axis", None),
    (("_home-assistant.",), "smart_home_hub", 12, "Home Assistant", "Home Assistant"),
    (("_hue.",), "smart_home_hub", 12, "Philips Hue", "Hue"),
    (("_hap.", "_homekit."), "iot_device", 7, None, None),
    (("_matter.", "_matterc."), "iot_device", 6, None, None),
    (("_plexmediasvr.",), "media_server", 12, "Plex", "Plex"),
    (("_apple-mobdev",), "phone", 6, "Apple", None),
    (("_workstation.",), "computer", 5, None, None),
    (("_smb.",), "computer", 3, None, None),
)

# ------------------------------------------------------------------------- SSDP

SSDP_RULES: tuple[Rule, ...] = (
    (("internetgatewaydevice", "wandevice", "wanconnectiondevice", "wanipconnection",
      "wancommoninterfaceconfig"), "router", 12, None, None),
    (("miniupnpd*",), "router", 4, None, None),
    (("mediarenderer",), "streaming_device", 3, None, None),
    (("dial",), "streaming_device", 4, None, None),
    (("roku*",), "streaming_device", 11, "Roku", "Roku"),
    (("chromecast*", "eureka*"), "streaming_device", 9, "Google", "Chromecast"),
    (("appletv*",), "streaming_device", 11, "Apple", "Apple TV"),
    (("mediaserver",), "media_server", 3, None, None),
    (("minidlna*", "plex*", "jellyfin*", "serviio*"), "media_server", 8, None, None),
    (("printer",), "printer", 10, None, None),
    (("camera", "networkcamera*", "digital security camera"), "iot_camera", 9, None, None),
    (("xbox*",), "game_console", 11, "Microsoft", "Xbox"),
    (("playstation*",), "game_console", 11, "Sony", "PlayStation"),
    (("tizen*",), "smart_tv", 9, "Samsung", "Samsung TV"),
    (("samsung",), "smart_tv", 3, "Samsung", None),
    (("webos*",), "smart_tv", 10, "LG", "webOS"),
    (("bravia*",), "smart_tv", 10, "Sony", "Bravia"),
    (("sonos*", "zoneplayer"), "smart_speaker", 11, "Sonos", "Sonos"),
    (("homepod*",), "smart_speaker", 11, "Apple", "HomePod"),
    (("ipbridge*",), "smart_home_hub", 12, "Philips Hue", "Hue"),
    (("wemo*",), "smart_plug", 10, "Belkin", "Wemo"),
    (("synology*", "diskstation*", "qnap*"), "nas", 10, None, None),
    (("fritz*", "mikrotik*"), "router", 10, None, None),
    (("windows",), "computer", 4, "Microsoft", "Windows PC"),
)

# SSDP manufacturers whose MediaRenderer is almost always a TV.
TV_MAKERS = frozenset({"samsung", "lg"})

# ---------------------------------------------------------------------------- ports
# port -> (category, points, description, brand, family)

PORT_RULES: dict[int, tuple[str, int, str, Optional[str], Optional[str]]] = {
    515: ("printer", 8, "LPD printing", None, None),
    554: ("iot_camera", 10, "RTSP video", None, None),
    631: ("printer", 9, "IPP printing", None, None),
    1400: ("smart_speaker", 6, "speaker control", "Sonos", "Sonos"),
    1883: ("iot_device", 5, "MQTT", None, None),
    3000: ("smart_tv", 3, "webOS control", "LG", "webOS"),
    3001: ("smart_tv", 4, "webOS control (TLS)", "LG", "webOS"),
    3074: ("game_console", 8, "Xbox Live", "Microsoft", "Xbox"),
    3389: ("computer", 8, "Remote Desktop", None, None),
    3689: ("media_server", 5, "media sharing", None, None),
    5357: ("printer", 4, "web services discovery", None, None),
    5555: ("streaming_device", 5, "Android Debug Bridge", None, None),
    5900: ("computer", 5, "VNC", None, None),
    7000: ("streaming_device", 4, "AirPlay", "Apple", "AirPlay"),
    8001: ("smart_tv", 7, "Samsung TV control", "Samsung", "Samsung TV"),
    8002: ("smart_tv", 7, "Samsung TV control (TLS)", "Samsung", "Samsung TV"),
    8008: ("streaming_device", 4, "Cast control", "Google", None),
    8009: ("streaming_device", 4, "Cast transport", "Google", None),
    8060: ("streaming_device", 11, "Roku control", "Roku", "Roku"),
    8123: ("smart_home_hub", 12, "Home Assistant", "Home Assistant", "Home Assistant"),
    8554: ("iot_camera", 7, "RTSP alternate", None, None),
    8883: ("iot_device", 5, "secure MQTT", None, None),
    9000: ("smart_speaker", 4, "media control", None, None),
    9100: ("printer", 10, "raw printing", None, None),
    9295: ("game_console", 11, "PlayStation Remote Play", "Sony", "PlayStation"),
    9296: ("game_console", 11, "PlayStation Remote Play", "Sony", "PlayStation"),
    9297: ("game_console", 11, "PlayStation Remote Play", "Sony", "PlayStation"),
    32400: ("media_server", 12, "Plex", "Plex", "Plex"),
    37777: ("iot_camera", 11, "Dahua camera", "Dahua", None),
    62078: ("phone", 11, "iOS sync", "Apple", None),
}

# Tokens that make an otherwise unidentified randomized-MAC device look like a phone.
MOBILE_HINT_PATTERNS = (
    "phone", "mobile", "android", "galaxy", "pixel", "oneplus*", "redmi*", "iphone*",
    "oppo*", "realme*", "huawei*", "xiaomi*", "motorola*", "re:[sazm]\\d{2}\\w*",
)
MOBILE_HINT_SERVICES = ("_companion-link", "_apple-mobdev", "_rdlink")
