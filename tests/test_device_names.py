from __future__ import annotations

from backend.alerts.email_digest import build_digest
from backend.db import models
from backend.discovery.scan_runner import create_new_device_alert
from backend.insights import device_display_name
from backend.insights.naming import device_name_fields

PRIV = "Private / randomized MAC"


def name(**kw):
    return device_name_fields(kw)["display_name"]


def test_precedence_ladder():
    d = {"custom_name": "Dad's TV", "hostname": "tv.local", "model": "QN90", "vendor": "Samsung", "device_type": "smart_tv"}
    assert name(**d) == "Dad's TV"
    d["custom_name"] = None
    assert name(**d) == "tv"
    d["hostname"] = None
    assert name(**d) == "QN90"
    d["model"] = None
    assert name(**d) == "Samsung TV"
    assert name() == "Unknown device"


def test_junk_hostnames_fall_through():
    for junk in ("", "  ", "unknown", "localhost", "192.168.1.5", "AA:BB:CC:DD:EE:FF", "aabbccddeeff"):
        assert name(hostname=junk, vendor="Apple Inc.", device_type="phone") == "Apple phone"
    assert name(hostname="android-1a2b3c4d") == "android-1a2b3c4d"
    assert name(hostname="Kristinas-iPhone.lan") == "Kristinas iPhone"


def test_private_mac_never_a_name_and_flagged():
    f = device_name_fields({"vendor": PRIV, "mac": "02:11:22:33:44:55"})
    assert f == {"display_name": "Device (private address)", "vendor_name": None, "uses_private_address": True}
    assert "randomized" not in name(vendor=PRIV, device_type="phone")
    assert name(vendor=PRIV, device_type="phone") == "Phone (private address)"
    # Who made it is known from something better than the address: say that instead.
    assert name(brand="Samsung", device_type="phone", mac_randomized=1) == "Samsung phone"
    assert device_name_fields({"vendor": "Acme", "mac": "DA:11:22:33:44:55"})["uses_private_address"]
    assert not device_name_fields({"vendor": "Acme", "mac": "D8:11:22:33:44:55"})["uses_private_address"]
    assert not device_name_fields({"vendor": "Acme"})["uses_private_address"]


def test_vendor_type_naming():
    assert name(vendor="Samsung Electronics Co.,Ltd", device_type="smart_tv") == "Samsung TV"
    assert name(vendor="Apple, Inc.", device_type="phone") == "Apple phone"
    assert name(vendor="Synology NAS", device_type="nas") == "Synology NAS"
    assert name(vendor="Espressif Inc.", device_type="iot_device") == "Espressif smart device"
    assert name(vendor="Espressif Inc.", device_type="unknown") == "Unknown device"
    assert name(vendor="Acme", device_type="unknown") == "Unnamed Acme device"


def test_display_name_helper_handles_none_and_sparse():
    assert device_display_name(None) == "Unrecognized device"
    assert device_display_name({"vendor": "Netgear", "device_type": "router"}) == "Netgear router"


def _add(db_path, **kw):
    args = dict(mac="AA:BB:CC:DD:EE:01", ip="192.168.1.20", hostname="host1", vendor="Acme")
    args.update(kw)
    with models.get_conn(db_path) as conn:
        return models.upsert_device(conn, args.pop("mac"), args.pop("ip"), args.pop("hostname"), args.pop("vendor"), **args)


def test_rename_requires_auth(client, db_path):
    did = _add(db_path)
    assert client.patch(f"/devices/{did}/name", json={"name": "x"}).status_code in (401, 403)


def test_rename_set_clear_and_survives_rediscovery(client, db_path, auth_headers):
    did = _add(db_path)
    r = client.patch(f"/devices/{did}/name", json={"name": "  Kitchen \n\t cam‮ "}, headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["display_name"] == "Kitchen cam"
    assert r.json()["custom_name"] == "Kitchen cam"
    assert r.json()["hostname"] == "host1"
    _add(db_path, hostname="other", vendor="Other")
    for path in (f"/devices/{did}",):
        assert client.get(path).json()["display_name"] == "Kitchen cam"
    assert [d for d in client.get("/devices").json() if d["id"] == did][0]["display_name"] == "Kitchen cam"
    with models.get_conn(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM events WHERE event_type='renamed'").fetchone()[0] == 1
    for blank in (None, "", "   \n"):
        r = client.patch(f"/devices/{did}/name", json={"name": blank}, headers=auth_headers)
        assert r.status_code == 200
        assert r.json()["custom_name"] is None
        assert r.json()["display_name"] == "other"


def test_rename_validation(client, db_path, auth_headers):
    did = _add(db_path)
    assert client.patch(f"/devices/{did}/name", json={"name": "x" * 41}, headers=auth_headers).status_code == 422
    assert client.patch(f"/devices/{did}/name", json={"name": "x" * 65}, headers=auth_headers).status_code == 422
    assert client.patch(f"/devices/{did}/name", json={"name": "x" * 40}, headers=auth_headers).status_code == 200
    assert client.patch("/devices/9999/name", json={"name": "a"}, headers=auth_headers).status_code == 404


def test_dashboard_devices_have_display_name(client, db_path):
    _add(db_path, vendor=PRIV, hostname=None, mac="02:00:00:00:00:01")
    body = client.get("/dashboard").json()
    devices = body["devices"]
    assert devices and all("display_name" in d for d in devices)
    assert devices[0]["display_name"] == "Device (private address)"
    assert devices[0]["uses_private_address"] is True


def test_digest_uses_display_name(db_path):
    _add(db_path, hostname=None, vendor="Samsung Electronics Co.,Ltd", device_type="smart_tv")
    with models.get_conn(db_path) as conn:
        models.set_device_custom_name(conn, 1, "Den TV")
        _, body = build_digest(conn)
    assert "- Den TV (TV, " in body  # the kind in words, not the stored "smart_tv"


def test_new_device_alert_text(db_path):
    did = _add(db_path)
    info = {"hostname": None, "model": None, "vendor": PRIV, "device_type": "phone",
            "mac": "02:11:22:33:44:55", "ip": "192.168.1.9", "confidence": 0.5,
            "mac_randomized": True}
    with models.get_conn(db_path) as conn:
        aid = create_new_device_alert(conn, did, info)
        desc = conn.execute("SELECT description FROM alerts WHERE id=?", (aid,)).fetchone()[0]
    assert "Private / randomized" not in desc
    assert "private (randomized) Wi-Fi address" in desc


def test_traffic_rows_have_device_name(db_path):
    did = _add(db_path, hostname=None, vendor="Netgear", device_type="router")
    with models.get_conn(db_path) as conn:
        models.log_traffic(conn, device_id=did, domain="example.com")
        models.log_traffic(conn, device_id=None, domain="orphan.example")
        rows = {r["domain"]: r for r in models.list_traffic(conn)}
    assert rows["example.com"]["device_name"] == "Netgear router"
    assert rows["orphan.example"]["device_name"] is None
    assert rows["example.com"]["vendor"] == "Netgear"


def test_hostname_and_model_are_sanitised():
    assert name(hostname="Evil‮\x07name\n.local") == "Evilname"
    assert name(hostname="​ㅤ", vendor="Acme") == "Unnamed Acme device"
    assert name(hostname="h" * 300) == "h" * 64
    assert name(model="Pix\x00el 7") == "Pixel 7"
    assert name(hostname="x\ud800y") == "xy"


def test_custom_name_blank_fillers_and_nfc():
    from backend.insights.naming import clean_custom_name

    assert clean_custom_name("ㅤ⠀ ​") == ""
    assert clean_custom_name("Café") == "Café"
    assert clean_custom_name("a b") == "a b"


def test_rename_lone_surrogate_and_invisible_only(client, db_path, auth_headers):
    did = _add(db_path)
    r = client.patch(f"/devices/{did}/name", content='{"name": "ab\\ud800c"}',
                     headers={**auth_headers, "content-type": "application/json"})
    assert r.status_code == 200 and r.json()["custom_name"] == "abc"
    r = client.patch(f"/devices/{did}/name", json={"name": "ㅤ​"}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["custom_name"] is None
    assert client.patch(f"/devices/{did}/name", json={"name": 5}, headers=auth_headers).status_code == 422
