"""Table-driven tests for the multi-signal device classifier."""
import pytest

from backend.discovery.classifier_data import normalize_vendor
from backend.discovery.device_fingerprint import classify, classify_details

# (id, kwargs for classify_details, expected device_type, expected brand, expected family)
# ``None`` for brand/family means "do not check".
ROWS = [
    # --- phones ---
    ("iphone-host-apple", dict(vendor="Apple, Inc.", hostname="Jonas-iPhone", open_ports=[62078]),
     "phone", "Apple", "iPhone"),
    ("iphone14-token-prefix", dict(vendor=None, hostname="iPhone14", open_ports=[]),
     "phone", "Apple", "iPhone"),
    ("android-hex-host", dict(vendor="Samsung Electronics Co.,Ltd", hostname="android-1a2b3c4d5e6f7a8b",
                              open_ports=[]), "phone", None, None),
    ("pixel-7", dict(vendor="Google, Inc.", hostname="Pixel-7", open_ports=[]),
     "phone", "Google", "Pixel"),
    ("galaxy-s23", dict(vendor="Samsung Electronics", hostname="Galaxy-S23", open_ports=[]),
     "phone", "Samsung", "Galaxy"),
    ("sm-g991b", dict(vendor=None, hostname="SM-G991B", open_ports=[]),
     "phone", "Samsung", "Galaxy"),
    ("oneplus", dict(vendor=None, hostname="OnePlus-9-Pro", open_ports=[]),
     "phone", "OnePlus", "OnePlus"),
    ("redmi", dict(vendor="Xiaomi Communications", hostname="Redmi-Note-11", open_ports=[]),
     "phone", "Xiaomi", "Redmi"),
    ("ios-sync-port-only", dict(vendor="Apple", hostname=None, open_ports=[62078]),
     "phone", "Apple", None),
    ("randomized-mobile-name", dict(vendor="Private / randomized MAC", hostname="Marias-Galaxy",
                                    open_ports=[], randomized_mac=True), "phone", None, None),
    ("randomized-mobile-service", dict(vendor=None, hostname=None, open_ports=[], randomized_mac=True,
                                       mdns_services=["_companion-link._tcp.local."]),
     "phone", None, None),
    # --- tablets ---
    ("ipad", dict(vendor="Apple", hostname="Annes-iPad", open_ports=[]),
     "tablet", "Apple", "iPad"),
    ("galaxy-tab", dict(vendor="Samsung", hostname="Galaxy-Tab-S8", open_ports=[]),
     "tablet", "Samsung", "Galaxy Tab"),
    ("sm-t-tablet", dict(vendor=None, hostname="SM-T870", open_ports=[]), "tablet", "Samsung", None),
    ("kindle", dict(vendor="Amazon Technologies Inc.", hostname="Kindle-Paperwhite", open_ports=[]),
     "tablet", "Amazon", "Kindle"),
    ("fire-tablet", dict(vendor="Amazon Technologies Inc.", hostname=None, open_ports=[],
                         model="KFTHWI"), "tablet", "Amazon", "Fire Tablet"),
    # --- computers ---
    ("macbook-pro", dict(vendor="Apple", hostname="Jonas-MacBook-Pro", open_ports=[]),
     "computer", "Apple", "MacBook"),
    ("macbook-joined", dict(vendor=None, hostname="JonasMacBookAir", open_ports=[]),
     "computer", "Apple", "MacBook"),
    ("imac", dict(vendor="Apple", hostname="Studio-iMac", open_ports=[]), "computer", "Apple", "iMac"),
    ("mac-mini", dict(vendor="Apple", hostname="Mac-mini", open_ports=[5900]),
     "computer", "Apple", "Mac"),
    ("windows-desktop", dict(vendor="Intel Corporate", hostname="DESKTOP-4F8K2LQ", open_ports=[3389]),
     "computer", None, "Windows PC"),
    ("windows-laptop", dict(vendor="Dell Inc.", hostname="LAPTOP-9QJ0T1", open_ports=[139, 445]),
     "computer", None, "Windows PC"),
    ("hp-laptop-name", dict(vendor="HP Inc.", hostname="LAPTOP-HP7D3", open_ports=[]),
     "computer", None, None),
    ("hp-elitebook-name", dict(vendor="Hewlett Packard", hostname="EliteBook-840", open_ports=[]),
     "computer", None, None),
    ("raspberry-pi-vendor", dict(vendor="Raspberry Pi Trading Ltd", hostname=None, open_ports=[]),
     "computer", "Raspberry Pi", None),
    ("raspberrypi-host", dict(vendor="Raspberry Pi Foundation", hostname="raspberrypi", open_ports=[22]),
     "computer", "Raspberry Pi", "Raspberry Pi"),
    ("thinkpad", dict(vendor="Lenovo", hostname="thinkpad-x1", open_ports=[]),
     "computer", "Lenovo", "ThinkPad"),
    ("vnc-port", dict(vendor=None, hostname=None, open_ports=[5900]), "computer", None, None),
    # --- NAS / servers / VMs ---
    ("synology-vendor-ports", dict(vendor="Synology Incorporated", hostname="DiskStation",
                                   open_ports=[5000, 5001]), "nas", "Synology", "Synology"),
    ("qnap-name", dict(vendor=None, hostname="QNAP-TS453", open_ports=[]), "nas", "QNAP", None),
    ("nas-token", dict(vendor=None, hostname="home-nas", open_ports=[]), "nas", None, None),
    ("proxmox", dict(vendor=None, hostname="proxmox01", open_ports=[22]), "server", None, None),
    ("vmware-vm", dict(vendor="VMware, Inc.", hostname=None, open_ports=[]),
     "virtual_machine", "VMware", None),
    # --- printers ---
    ("hp-printer-name", dict(vendor="HP Inc.", hostname="HP-LaserJet-Pro", open_ports=[9100]),
     "printer", "HP", None),
    ("hp-npi-hostname", dict(vendor="Hewlett Packard", hostname="NPI1A2B3C", open_ports=[631]),
     "printer", "HP", "HP Printer"),
    ("hp-printer-ports-only", dict(vendor="HP Inc.", hostname=None, open_ports=[9100, 631]),
     "printer", None, None),
    ("epson-ipp", dict(vendor="Seiko Epson Corporation", hostname=None, open_ports=[],
                       mdns_services=["_ipp._tcp.local."]), "printer", "Epson", None),
    ("brother-host", dict(vendor="Brother Industries, Ltd.", hostname="BRW0123456789AB", open_ports=[]),
     "printer", "Brother", None),
    # --- cameras ---
    ("rtsp-camera", dict(vendor=None, hostname=None, open_ports=[554]), "iot_camera", None, None),
    ("rtsp-alt-8554", dict(vendor=None, hostname=None, open_ports=[8554, 554]),
     "iot_camera", None, None),
    ("dahua-37777", dict(vendor="Zhejiang Dahua Technology", hostname=None, open_ports=[37777, 554]),
     "iot_camera", "Dahua", None),
    ("hikvision-vendor", dict(vendor="Hangzhou Hikvision Digital", hostname=None, open_ports=[554]),
     "iot_camera", "Hikvision", None),
    ("wyze-cam", dict(vendor="Wyze Labs", hostname="WyzeCam-V3", open_ports=[]),
     "iot_camera", "Wyze", "Wyze Cam"),
    ("tapo-camera", dict(vendor="TP-Link Technologies Co.,Ltd.", hostname="Tapo_C200", open_ports=[554]),
     "iot_camera", "TP-Link", "Tapo"),
    # --- doorbell / Ring ---
    ("ring-doorbell", dict(vendor="Ring LLC", hostname="Ring-Doorbell-Pro", open_ports=[]),
     "doorbell", "Ring", "Ring"),
    ("ring-vendor-only", dict(vendor="Ring LLC", hostname=None, open_ports=[]), "doorbell", "Ring", None),
    ("nest-doorbell", dict(vendor="Google", hostname="Nest-Doorbell", open_ports=[]),
     "doorbell", "Google", "Nest Doorbell"),
    # --- streaming ---
    ("roku-port-vendor", dict(vendor="Roku, Inc.", hostname=None, open_ports=[8060]),
     "streaming_device", "Roku", "Roku"),
    ("apple-tv", dict(vendor="Apple", hostname="Living-Room-Apple-TV", open_ports=[7000],
                      mdns_services=["_airplay._tcp.local."]), "streaming_device", "Apple", "Apple TV"),
    ("chromecast", dict(vendor="Google, Inc.", hostname="Chromecast-Ultra", open_ports=[8008, 8009],
                        mdns_services=["_googlecast._tcp.local."]),
     "streaming_device", "Google", "Chromecast"),
    ("google-tv", dict(vendor="Google", hostname="Google-TV-Streamer", open_ports=[8009]),
     "streaming_device", "Google", "Google TV"),
    ("fire-tv-model", dict(vendor="Amazon Technologies Inc.", hostname="amazon-1a2b3c", open_ports=[],
                           model="AFTMM"), "streaming_device", "Amazon", "Fire TV"),
    ("fire-tv-name", dict(vendor=None, hostname="Bedroom-Fire-TV", open_ports=[]),
     "streaming_device", "Amazon", "Fire TV"),
    ("adb-5555", dict(vendor=None, hostname=None, open_ports=[5555]), "streaming_device", None, None),
    ("android-tv-name", dict(vendor="Sony", hostname="Android-TV", open_ports=[8009]),
     "streaming_device", None, "Android TV"),
    # --- smart TVs ---
    ("samsung-tv-ports", dict(vendor="Samsung Electronics", hostname=None, open_ports=[8001, 8002]),
     "smart_tv", "Samsung", "Samsung TV"),
    ("samsung-tv-tizen-ssdp", dict(vendor="Samsung Electronics Co.,Ltd", hostname=None, open_ports=[],
                                   ssdp_server="SHP, UPnP/1.0, Samsung UPnP SDK/1.0 Tizen 6.5"),
     "smart_tv", "Samsung", None),
    ("samsung-mediarenderer-manufacturer", dict(vendor=None, hostname=None, open_ports=[],
                                                ssdp_manufacturer="Samsung Electronics",
                                                ssdp_device_type="urn:schemas-upnp-org:device:MediaRenderer:1"),
     "smart_tv", "Samsung", None),
    ("lg-webos-ports", dict(vendor="LG Electronics", hostname="lgwebostv", open_ports=[3000, 3001]),
     "smart_tv", "LG", "webOS"),
    ("lg-webos-ssdp", dict(vendor=None, hostname=None, open_ports=[],
                           ssdp_server="WebOS/4.1.0 UPnP/1.0"), "smart_tv", "LG", "webOS"),
    ("bravia", dict(vendor="Sony", hostname="BRAVIA-4K", open_ports=[]), "smart_tv", "Sony", "Bravia"),
    # --- consoles ---
    ("xbox-3074", dict(vendor="Microsoft Corporation", hostname="XboxOne", open_ports=[3074]),
     "game_console", "Microsoft", "Xbox"),
    ("xbox-port-only", dict(vendor=None, hostname=None, open_ports=[3074]),
     "game_console", None, None),
    ("ps5-ports", dict(vendor="Sony Interactive Entertainment Inc.", hostname="PS5-123",
                       open_ports=[9295, 9296, 9297]), "game_console", "Sony", "PS5"),
    ("ps4-name", dict(vendor=None, hostname="PS4-Living", open_ports=[]), "game_console", "Sony", "PS4"),
    ("switch-nintendo", dict(vendor="Nintendo Co.,Ltd", hostname="Nintendo-Switch", open_ports=[]),
     "game_console", "Nintendo", "Nintendo Switch"),
    # --- speakers ---
    ("echo-dot", dict(vendor="Amazon Technologies Inc.", hostname="Echo-Dot-3rd-Gen", open_ports=[],
                      mdns_services=["_amzn-wplay._tcp.local."]), "smart_speaker", "Amazon", "Echo"),
    ("alexa-echo-show", dict(vendor="Amazon Technologies Inc.", hostname=None, open_ports=[],
                             friendly_name="Kitchen Echo Show"), "smart_speaker", "Amazon", "Echo"),
    ("sonos-1400", dict(vendor="Sonos, Inc.", hostname="Sonos-5CAAFD", open_ports=[1400]),
     "smart_speaker", "Sonos", "Sonos"),
    ("sonos-ssdp-zoneplayer", dict(vendor=None, hostname=None, open_ports=[],
                                   ssdp_types=["urn:schemas-upnp-org:device:ZonePlayer:1"]),
     "smart_speaker", "Sonos", "Sonos"),
    ("homepod", dict(vendor="Apple", hostname="Kitchen-HomePod", open_ports=[],
                     mdns_services=["_airplay._tcp.local.", "_raop._tcp.local."]),
     "smart_speaker", "Apple", "HomePod"),
    ("nest-mini", dict(vendor="Google, Inc.", hostname="Google-Nest-Mini-abcd", open_ports=[8009],
                       mdns_services=["_googlecast._tcp.local."]),
     "smart_speaker", "Google", "Nest Mini"),
    ("nest-hub-model", dict(vendor="Google", hostname=None, open_ports=[8009], model="Google Nest Hub"),
     "smart_speaker", "Google", "Nest Hub"),
    # --- hubs / thermostats / plugs ---
    ("hue-bridge", dict(vendor="Signify B.V.", hostname="Philips-hue", open_ports=[80, 443],
                        ssdp_server="Linux/3.14.0 UPnP/1.0 IpBridge/1.55.0"),
     "smart_home_hub", "Philips Hue", "Hue"),
    ("nest-thermostat", dict(vendor="Nest Labs Inc.", hostname="Nest-Thermostat", open_ports=[]),
     "thermostat", "Google", "Nest Thermostat"),
    ("ecobee", dict(vendor="ecobee inc", hostname=None, open_ports=[]), "thermostat", "Ecobee", None),
    ("kasa-plug", dict(vendor="TP-Link Technologies Co.,Ltd.", hostname="Kasa-HS103", open_ports=[9999]),
     "smart_plug", "TP-Link", "Kasa"),
    ("kp115-model", dict(vendor="TP-Link", hostname=None, open_ports=[], model="KP115"),
     "smart_plug", "TP-Link", "Kasa"),
    ("tapo-plug", dict(vendor="TP-Link Systems Inc.", hostname="Tapo_P100", open_ports=[]),
     "smart_plug", "TP-Link", "Tapo"),
    ("tasmota", dict(vendor="Espressif Inc.", hostname="tasmota-4F2A", open_ports=[]),
     "iot_device", None, None),
    # --- network gear ---
    ("tplink-vendor-only", dict(vendor="TP-Link Technologies", hostname=None, open_ports=[]),
     "router", "TP-Link", None),
    ("router-name", dict(vendor="Netgear", hostname="router.lan", open_ports=[53, 80]),
     "router", None, None),
    ("ubiquiti-ap", dict(vendor="Ubiquiti Networks Inc.", hostname="UniFi-AP-Lounge", open_ports=[22]),
     "access_point", "Ubiquiti", None),
    # --- media server ---
    ("plex-port", dict(vendor=None, hostname="plex-box", open_ports=[32400]),
     "media_server", "Plex", "Plex"),
    # --- false positives that must NOT happen ---
    ("fp-jonas-macbook-not-nas", dict(vendor=None, hostname="Jonas-MacBook", open_ports=[]),
     "computer", None, None),
    ("fp-spring-iphone-not-doorbell", dict(vendor="Apple", hostname="Spring-iPhone", open_ports=[]),
     "phone", None, None),
    ("fp-duplex-printer-not-media", dict(vendor=None, hostname="Duplex-Printer", open_ports=[]),
     "printer", None, None),
    ("fp-kasandra-not-plug", dict(vendor=None, hostname="Kasandra", open_ports=[]),
     "unknown", None, None),
    ("fp-kasandra-laptop", dict(vendor=None, hostname="Kasandra-Laptop", open_ports=[]),
     "computer", None, None),
    ("fp-sterling-vendor", dict(vendor="Sterling Networks", hostname=None, open_ports=[]),
     "unknown", None, None),
    ("fp-herring-vendor", dict(vendor="Herring Electronics", hostname=None, open_ports=[]),
     "unknown", None, None),
    ("fp-dial-substring", dict(vendor=None, hostname=None, open_ports=[],
                               ssdp_server="Cardialink/1.0 UPnP/1.0 medial"),
     "unknown", None, None),
    ("fp-apple-vendor-only", dict(vendor="Apple, Inc.", hostname=None, open_ports=[]),
     "unknown", "Apple", None),
    ("fp-samsung-vendor-only", dict(vendor="Samsung Electronics", hostname=None, open_ports=[]),
     "unknown", "Samsung", None),
    ("fp-google-vendor-only", dict(vendor="Google, Inc.", hostname=None, open_ports=[]),
     "unknown", "Google", None),
    ("fp-hp-vendor-not-printer-for-laptop", dict(vendor="HP Inc.", hostname="DESKTOP-7HP2K", open_ports=[]),
     "computer", None, None),
    ("fp-randomized-no-signals", dict(vendor="Private / randomized MAC", hostname=None, open_ports=[],
                                      randomized_mac=True), "unknown", None, None),
    ("fp-randomized-non-mobile", dict(vendor=None, hostname="Jonas-MacBook", open_ports=[],
                                      randomized_mac=True), "computer", None, None),
    ("zero-signals", dict(vendor=None, hostname=None, open_ports=[]), "unknown", None, None),
]


@pytest.mark.parametrize("kwargs,expected,brand,family",
                         [pytest.param(r[1], r[2], r[3], r[4], id=r[0]) for r in ROWS])
def test_classification_table(kwargs, expected, brand, family):
    kwargs = dict(kwargs)
    vendor = kwargs.pop("vendor")
    hostname = kwargs.pop("hostname")
    ports = kwargs.pop("open_ports")
    result = classify_details(vendor, hostname, ports, **kwargs)
    assert result["device_type"] == expected, result
    if brand is not None:
        assert result["brand"] == brand, result
    if family is not None:
        assert result["product_family"] == family, result


def test_table_has_enough_rows():
    assert len(ROWS) >= 60


# ---------------------------------------------------------------- specific behaviours


def test_substring_only_for_long_tokens():
    assert classify(None, "JonasMacBook", []) == "computer"
    assert classify(None, "Jonas", []) == "unknown"
    assert classify(None, "Spring", []) == "unknown"
    assert classify(None, "Duplex", []) == "unknown"


def test_dial_matches_as_token_only():
    real = classify_details(None, None, [], ssdp_types=["urn:dial-multiscreen-org:service:dial:1"])
    assert real["device_type"] == "streaming_device"
    assert real["scores"]["streaming_device"] <= 5  # low weight


def test_mediarenderer_and_mediaserver_are_low_weight():
    renderer = classify_details(None, None, [], ssdp_types=["urn:schemas-upnp-org:device:MediaRenderer:1"])
    server = classify_details(None, None, [], ssdp_types=["urn:schemas-upnp-org:device:MediaServer:1"])
    assert renderer["scores"]["streaming_device"] <= 4
    assert server["scores"]["media_server"] <= 4
    # A real signal outweighs generic DLNA types.
    mixed = classify_details(None, None, [], ssdp_types=[
        "urn:schemas-upnp-org:device:MediaRenderer:1", "urn:schemas-upnp-org:device:Printer:1"])
    assert mixed["device_type"] == "printer"


def test_vendor_only_scores_are_mild():
    for vendor in ("TP-Link", "Netgear", "HP Inc.", "Intel Corporate"):
        result = classify_details(vendor, None, [])
        assert max(result["scores"].values()) <= 3, (vendor, result)
        assert result["confidence"] < 0.6


def test_new_fields_present_and_new_kwargs_accepted():
    result = classify_details(
        None, None, [], friendly_name="Den Roku", ssdp_model="Roku Ultra",
        ssdp_manufacturer="Roku, Inc.", ssdp_device_type="urn:roku-com:device:player:1",
        randomized_mac=False,
    )
    assert result["device_type"] == "streaming_device"
    assert result["brand"] == "Roku"
    assert result["product_family"] == "Roku"
    assert {"device_type", "confidence", "evidence", "scores", "brand", "product_family"} <= set(result)


# ----------------------------------------------------------------- vendor normalization


@pytest.mark.parametrize("raw,key", [
    ("Amazon Technologies Inc.", "amazon"),
    ("Amazon.com, Inc.", "amazon"),
    ("Google, Inc.", "google"),
    ("Signify B.V.", "hue"),
    ("Philips Lighting BV", "hue"),
    ("Sony Interactive Entertainment Inc.", "sony interactive"),
    ("TP-Link Technologies Co., Ltd.", "tp-link"),
    ("Ring LLC", "ring"),
    ("Hewlett Packard Enterprise", "hpe"),
    ("Hewlett Packard", "hp"),
    ("Sterling Networks", None),
    ("Herring Electronics", None),
    ("Private / randomized MAC", None),
    (None, None),
])
def test_normalize_vendor(raw, key):
    assert normalize_vendor(raw) == key


# ---------------------------------------------------------------- confidence behaviour


def test_single_signal_class_confidence_capped():
    cases = [
        classify_details(None, None, [9100]),
        classify_details(None, None, [554, 8554]),
        classify_details("Roku", None, []),
        classify_details(None, "Kitchen-HomePod", []),
        classify_details(None, None, [8060, 8008]),
    ]
    for result in cases:
        assert 0 < result["confidence"] <= 0.75, result


def test_two_independent_classes_can_exceed_cap():
    result = classify_details("Sonos, Inc.", "Sonos-Bedroom", [1400])
    assert result["device_type"] == "smart_speaker"
    assert result["confidence"] > 0.85


def test_same_class_stacking_does_not_lift_cap():
    # hostname + model + friendly name are all the "name" class.
    result = classify_details(None, "Echo-Dot", [], model="Echo Dot", friendly_name="Kitchen Echo")
    assert result["device_type"] == "smart_speaker"
    assert result["confidence"] <= 0.75


def test_unknown_without_evidence_has_zero_confidence():
    result = classify_details("Sterling Networks", "Jonas", [])
    assert result["device_type"] == "unknown"
    assert result["confidence"] == 0.0
    assert result["evidence"] == []


# --------------------------------------------------------------------------- tie-breaks


def test_tie_break_uses_explicit_priority_not_alphabetical():
    # MQTT (iot_device 5) vs media sharing (media_server 5): media_server has priority,
    # alphabetical-first would be iot_device and alphabetical-last would be media_server.
    result = classify_details(None, None, [1883, 3689])
    assert result["scores"]["iot_device"] == result["scores"]["media_server"]
    assert result["device_type"] == "media_server"


def test_tie_break_speaker_over_iot():
    result = classify_details(None, None, [1883, 9000, 8883])
    # iot_device = 10 (two MQTT ports) beats speaker 4, no tie: sanity check scoring.
    assert result["device_type"] == "iot_device"
    tie = classify_details(None, None, [1883, 1400])
    assert tie["scores"]["iot_device"] < tie["scores"]["smart_speaker"] or tie["device_type"] == "smart_speaker"
    assert tie["device_type"] == "smart_speaker"


def test_tie_break_is_stable_for_hp_vendor_only():
    first = classify_details("HP Inc.", None, [])
    second = classify_details("Hewlett Packard", None, [])
    assert first["device_type"] == second["device_type"] == "computer"
