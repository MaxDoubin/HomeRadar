"""Every endpoint calls a device, and its maker, by the same name as the Devices page."""
from __future__ import annotations

import pytest

from backend.db import models
from backend.dns import categories
from backend.insights.naming import compute_display_name, display_names, friendly_vendor
from backend.insights.vulnerabilities import brand_for_vendor
from backend.monitor.traffic_analyzer import record_connection
from backend.monitor.threat_intel import Reputation

PLUG = dict(mac="24:0A:C4:00:00:01", ip="192.168.1.30", hostname=None, vendor="Espressif Inc.", device_type="iot_device")
PHONE = dict(mac="02:11:22:33:44:55", ip="192.168.1.31", hostname=None, vendor=None, device_type="phone")
LAPTOP = dict(mac="F8:75:A4:00:00:02", ip="192.168.1.32", hostname=None,
              vendor="LCFC(HeFei) Electronics Technology co., ltd", device_type="computer")
EXPECTED = {
    "Espressif smart device", "Phone (private address)", "Lenovo computer",
}


@pytest.fixture()
def client(app, db_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.api import insights_routes

    monkeypatch.setattr(insights_routes, "get_conn", lambda: models.get_conn(db_path))
    app.include_router(insights_routes.router)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def home(client, db_path, auth_headers):
    """Quarantine is on, so all three wait for approval; each made lookups that were blocked."""
    client.put("/settings/quarantine", json={"mode": "block"}, headers=auth_headers)
    ids = {}
    with models.get_conn(db_path) as conn:
        for device in (PLUG, PHONE, LAPTOP):
            device_id = models.upsert_device(conn, **device)
            ids[device["mac"]] = device_id
            models.log_traffic(conn, device_id=device_id, domain="bad.example.net", was_blocked=True,
                               block_category=categories.THREAT)
            models.log_traffic(conn, device_id=device_id, domain="google-analytics.com", was_blocked=True,
                               block_category=categories.ADS_TRACKERS)
            models.log_traffic(conn, device_id=device_id, domain="dns.google")
            models.set_device_policy(conn, device_id, block_start="21:00", block_end="07:00")
            models.create_alert(conn, device_id, "warning", "Something happened")
    return ids


@pytest.mark.parametrize("path, pick", [
    ("/devices", lambda body: [d["display_name"] for d in body]),
    ("/protection/status", lambda body: [d["name"] for d in body["devices"]]),
    ("/quarantine/devices", lambda body: [d["display_name"] for d in body]),
    ("/timeline?limit=200", lambda body: [i["device_name"] for i in body["items"] if i["device_id"]]),
    ("/traffic", lambda body: [r["device_name"] for r in body]),
    ("/privacy/report", lambda body: [d["name"] for d in body["devices"]]),
    ("/bedtime", lambda body: [d["name"] for d in body["devices"]]),
    ("/dns/bypass", lambda body: [d["name"] for d in body["devices_detected"]]),
])
def test_each_page_uses_the_devices_page_name(client, home, path, pick):
    response = client.get(path)
    assert response.status_code == 200, response.text
    assert set(pick(response.json())) == EXPECTED


def test_a_family_name_reaches_every_page_too(client, home, auth_headers):
    plug = home[PLUG["mac"]]
    client.patch(f"/devices/{plug}/name", json={"name": "Lamp"}, headers=auth_headers)
    protection = {d["device_id"]: d["name"] for d in client.get("/protection/status").json()["devices"]}
    waiting = {d["id"]: d["display_name"] for d in client.get("/quarantine/devices").json()}
    timeline = client.get(f"/timeline?device_id={plug}").json()["items"]
    assert protection[plug] == waiting[plug] == "Lamp"
    assert {item["device_name"] for item in timeline} == {"Lamp"}
    assert any(item["title"] == "Lamp joined your network" for item in timeline)


def test_weekly_highlights_name_the_new_devices(client, home):
    week = client.get("/timeline/weekly-summary").json()
    joined = next(line for line in week["highlights"] if "joined your network" in line)
    assert all(name in joined for name in EXPECTED)
    assert {device["display_name"] for device in week["devices"]} == EXPECTED


def test_the_weekly_summary_and_email_use_the_family_name(client, home, auth_headers):
    client.patch(f"/devices/{home[PLUG['mac']]}/name", json={"name": "Lamp"}, headers=auth_headers)
    week = client.get("/timeline/weekly-summary").json()
    joined = next(line for line in week["highlights"] if "joined your network" in line)
    assert "Lamp" in joined and "Lamp" in {device["display_name"] for device in week["devices"]}
    assert "- Lamp" in client.get("/digest/preview?language=es").json()["body"]


def test_sentences_come_with_the_device_they_name(client, home):
    """So a client can say our own "Espressif smart device" in the reader's language."""
    plug = home[PLUG["mac"]]
    items = client.get(f"/timeline?device_id={plug}").json()["items"]
    alerts = [a for a in client.get("/alerts").json() if a["device_id"] == plug]
    assert items and alerts
    for device in [entry["device"] for entry in items + alerts]:
        assert device["display_name"] == "Espressif smart device" and device["custom_name"] is None
        assert device["vendor"] == PLUG["vendor"] and device["device_type"] == "iot_device"


def test_vendor_is_the_registry_text_in_every_answer(client, home, db_path):
    with models.get_conn(db_path) as conn:
        conn.execute("INSERT INTO cisa_kev (cve_id, vendor_project, product, vulnerability_name, date_added, updated_at) "
                     "VALUES ('CVE-2024-0001', 'Netgear', 'R7000', 'A flaw', '2024-01-01', '2024-01-01')")
    for path in ("/vulnerabilities", "/privacy/report"):
        plug = next(d for d in client.get(path).json()["devices"] if d["device_id"] == home[PLUG["mac"]])
        assert (plug["vendor"], plug["vendor_name"]) == ("Espressif Inc.", "Espressif"), path


def test_suspicious_connection_alert_names_the_device(client, home, db_path):
    found = Reputation("203.0.113.9", "ip", True, 95, "AbuseIPDB", "reported")
    with models.get_conn(db_path) as conn:
        record_connection(conn, source_ip=PLUG["ip"], destination_ip="203.0.113.9", reputation=found)
        record_connection(conn, source_ip="192.168.1.77", destination_ip="203.0.113.9", reputation=found)
        texts = {row[0] for row in conn.execute(
            "SELECT description FROM alerts WHERE title LIKE 'Suspicious%'")}
    assert texts == {
        "Espressif smart device contacted 203.0.113.9; AbuseIPDB confidence 95%.",
        "192.168.1.77 contacted 203.0.113.9; AbuseIPDB confidence 95%.",  # no such device: only the address is known
    }


@pytest.mark.parametrize("raw, shown", [
    ("LCFC(HeFei) Electronics Technology co., ltd", "Lenovo"),
    ("Apple, Inc.", "Apple"),
    ("Amazon Technologies Inc.", "Amazon"),
    ("Samsung Electronics Co.,Ltd", "Samsung"),
    ("Hon Hai Precision Ind. Co.,Ltd.", "Foxconn"),
    ("Cisco-Linksys, LLC", "Linksys"),
    ("Motorola Mobility LLC, a Lenovo Company", "Motorola"),
    ("SHENZHEN BILIAN ELECTRONIC CO.\uff0cLTD", "Bilian"),
    ("GUANGDONG OPPO MOBILE TELECOMMUNICATIONS CORP.,LTD", "OPPO"),
    ("Integrated Device Technology (Malaysia) Sdn. Bhd.", "Integrated Device Technology"),
    ("China Mobile Group Device Co.,Ltd.", "China Mobile"),
    ("Analog Devices, Inc.", "Analog Devices"),
    ("Palo Alto Networks", "Palo Alto Networks"),
    ("IBM", "IBM"),
    ("Technology", "Technology"),  # never trimmed to nothing
    ("Private", None),
    ("IEEE Registration Authority", None),
    ("Private / randomized MAC", None),
    ("Unknown", None),
    ("  ", None),
    (None, None),
])
def test_friendly_vendor(raw, shown):
    assert friendly_vendor(raw) == shown


def test_friendly_vendor_is_bounded():
    assert len(friendly_vendor("word " * 60) or "") <= 40
    assert len(friendly_vendor("x" * 500) or "") <= 40


def test_raw_vendor_is_kept_for_matching(client, home, db_path):
    laptop = client.get(f"/devices/{home[LAPTOP['mac']]}").json()
    assert laptop["vendor"] == LAPTOP["vendor"] and laptop["vendor_name"] == "Lenovo"
    with models.get_conn(db_path) as conn:
        assert conn.execute("SELECT vendor FROM devices WHERE id = ?", (laptop["id"],)).fetchone()[0] == LAPTOP["vendor"]
    assert brand_for_vendor("LG Electronics (Mobile Communications)") == "lg"
    assert brand_for_vendor("LG") is None  # why matching must never be given the friendly name


def test_inventory_counts_one_maker_once(client, db_path):
    with models.get_conn(db_path) as conn:
        for n, vendor in enumerate(("Amazon", "Amazon Technologies Inc.", "Private", None)):
            models.upsert_device(conn, f"FC:A1:83:00:00:0{n}", f"10.0.0.{n + 2}", None, vendor)
    makers = client.get("/inventory/summary").json()["top_vendors"]
    assert makers == [{"vendor": "Amazon", "count": 2}, {"vendor": "Unknown", "count": 2}]


def test_brand_beats_the_chip_inside():
    assert compute_display_name({"vendor": "Espressif Inc.", "brand": "Shelly", "device_type": "smart_plug"}) == "Shelly smart plug"
    assert compute_display_name({"vendor": "Espressif Inc.", "brand": "Espressif", "device_type": "unknown"}) == "Unknown device"


@pytest.mark.parametrize("maker, shown", [
    ("Analog Devices, Inc.", "Analog Devices"),
    ("China Mobile Group Device Co.,Ltd.", "China Mobile device"),
    ("Some Device", "Some device"),
])
def test_device_is_not_said_twice(maker, shown):
    assert compute_display_name({"vendor": maker, "device_type": "unknown"}) == shown


def test_display_names_skips_unknown_ids(db_path, home):
    with models.get_conn(db_path) as conn:
        assert display_names(conn, [None, 9999]) == {}
        assert display_names(conn, [home[PLUG["mac"]], None]) == {home[PLUG["mac"]]: "Espressif smart device"}
