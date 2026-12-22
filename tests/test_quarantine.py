"""Approve-before-access quarantine and guest passes (no network)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from dnslib import DNSRecord, RCODE

from backend import quarantine
from backend.db import models
from backend.dns.blocklists import BlocklistManager
from backend.dns.proxy import DNSProxy
from backend.discovery.scan_runner import create_new_device_alert

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _no_real_network_identity(monkeypatch):
    monkeypatch.setattr(quarantine, "_gateway_ips", lambda: {"10.0.0.1"})
    monkeypatch.setattr(quarantine, "_local_ips", lambda: {"10.0.0.2"})


@pytest.fixture
def qclient(app, monkeypatch, db_path):
    import functools

    from fastapi.testclient import TestClient

    with TestClient(app) as test_client:
        yield test_client


def _add(db_path, mac, ip, device_type="unknown"):
    with models.get_conn(db_path) as conn:
        return models.upsert_device(
            conn, mac=mac, ip=ip, hostname="gadget", vendor=None, device_type=device_type
        )


def _mode(db_path, mode):
    with models.get_conn(db_path) as conn:
        quarantine.set_mode(conn, mode, now=T0)


def test_default_off_and_new_device_not_quarantined(db_path):
    with models.get_conn(db_path) as conn:
        assert quarantine.get_settings(conn)["mode"] == "off"
        assert "off by default" in quarantine.get_settings(conn)["explanation"]
    device_id = _add(db_path, "AA:00:00:00:00:01", "10.0.0.50")
    with models.get_conn(db_path) as conn:
        assert quarantine.is_quarantined(conn, device_id) is False


def test_new_device_quarantined_only_when_on_and_exemptions(db_path):
    """Only the real gateway address and the appliance are exempt. Looking like a router
    is not enough: the type comes from what a device announces about itself."""
    pre = _add(db_path, "AA:00:00:00:00:02", "10.0.0.51")
    _mode(db_path, "block")
    new = _add(db_path, "AA:00:00:00:00:03", "10.0.0.52")
    gateway_ip = _add(db_path, "AA:00:00:00:00:04", "10.0.0.1")
    router = _add(db_path, "AA:00:00:00:00:05", "10.0.0.60", device_type="router")
    myself = _add(db_path, "AA:00:00:00:00:06", "10.0.0.2")
    with models.get_conn(db_path) as conn:
        assert quarantine.is_quarantined(conn, new) is True
        assert quarantine.is_quarantined(conn, router) is True
        for exempt in (pre, gateway_ip, myself):
            assert quarantine.is_quarantined(conn, exempt) is False
        assert quarantine.get_settings(conn)["activated_at"] == T0.isoformat()
        # Turning it off releases everyone.
        quarantine.set_mode(conn, "off")
        assert quarantine.is_quarantined(conn, new) is False
        types = [r["event_type"] for r in conn.execute("SELECT event_type FROM events")]
        assert "device_quarantined" in types


def test_router_type_counts_only_when_the_gateway_is_unknown(db_path, monkeypatch):
    """Holding the real router could take the home offline, so when the system cannot say
    which device it is, one that looks like a router is let in, with a warning."""
    monkeypatch.setattr(quarantine, "_gateway_ips", lambda: set())
    _mode(db_path, "block")
    router = _add(db_path, "AA:00:00:00:00:15", "10.0.0.60", device_type="router")
    phone = _add(db_path, "AA:00:00:00:00:16", "10.0.0.61", device_type="phone")
    with models.get_conn(db_path) as conn:
        assert quarantine.is_quarantined(conn, router) is False
        assert quarantine.is_quarantined(conn, phone) is True
        create_new_device_alert(
            conn, router, {"device_type": "router", "ip": "10.0.0.60", "mac": "AA:00:00:00:00:15",
                           "mac_randomized": True, "hostname": "my-router"})
        assert models.list_alerts(conn)[0]["severity"] == "warning"


@pytest.mark.parametrize("platform, output", [
    ("darwin", "   route to: default\ndestination: default\n    gateway: 192.168.1.1\n  interface: en0\n"),
    ("win32", "IPv4-Routentabelle\n     0.0.0.0          0.0.0.0      192.168.1.1     192.168.1.50     25\n"),
])
def test_gateway_is_found_on_desktop_systems(monkeypatch, platform, output):
    monkeypatch.undo()
    calls = []

    def run(command, **_kwargs):
        calls.append(command)
        return type("Done", (), {"stdout": output})()

    monkeypatch.setattr(quarantine, "_gateway_ips_linux", lambda: set())
    monkeypatch.setattr(quarantine, "_gateway_cache", (0.0, frozenset()))
    monkeypatch.setattr(quarantine.sys, "platform", platform)
    monkeypatch.setattr(quarantine.subprocess, "run", run)
    assert quarantine._gateway_ips() == {"192.168.1.1"}
    assert quarantine._gateway_ips() == {"192.168.1.1"}
    assert len(calls) == 1  # remembered for a while


def test_approve_lifts_and_block_stays_blocked(db_path):
    _mode(db_path, "block")
    a = _add(db_path, "AA:00:00:00:00:07", "10.0.0.53")
    b = _add(db_path, "AA:00:00:00:00:08", "10.0.0.54")
    with models.get_conn(db_path) as conn:
        models.set_device_authorization(conn, a, 1)
        models.set_device_authorization(conn, b, 2)
        assert quarantine.is_quarantined(conn, a) is False
        assert quarantine.is_quarantined(conn, b) is True
        assert models.get_device(conn, b)["is_authorized"] == 2
        assert "device_approved" in [r["event_type"] for r in conn.execute("SELECT event_type FROM events")]


def test_guest_pass_expiry_lazy_and_sweep(db_path):
    _mode(db_path, "block")
    device = _add(db_path, "AA:00:00:00:00:09", "10.0.0.55")
    with models.get_conn(db_path) as conn:
        quarantine.start_guest_pass(conn, device, 2, now=T0)
        assert quarantine.is_quarantined(conn, device, now=T0 + timedelta(hours=1)) is False
        listed = quarantine.list_waiting(conn, now=T0 + timedelta(hours=1))[0]
        assert listed["status"] == "guest_pass"
        assert listed["guest_pass_remaining_seconds"] == 3600
        # Lazy: expired pass quarantines again before any sweep has run.
        assert quarantine.is_quarantined(conn, device, now=T0 + timedelta(hours=3)) is True
        assert quarantine.expire_guest_passes(conn, now=T0 + timedelta(hours=3)) == [device]
        assert quarantine.expire_guest_passes(conn, now=T0 + timedelta(hours=4)) == []
        events = [r["event_type"] for r in conn.execute("SELECT event_type FROM events")]
        assert "guest_pass_started" in events and "guest_pass_expired" in events
        with pytest.raises(ValueError):
            quarantine.start_guest_pass(conn, device, 0)
        with pytest.raises(ValueError):
            quarantine.start_guest_pass(conn, device, 169)


def test_alert_text_and_actions(db_path):
    _mode(db_path, "block")
    device = _add(db_path, "AA:00:00:00:00:0A", "10.0.0.56")
    info = {"hostname": "Kitchen Cam", "model": None, "vendor": None, "ip": "10.0.0.56",
            "mac": "AA:00:00:00:00:0A", "device_type": "camera", "confidence": 0.5}
    with models.get_conn(db_path) as conn:
        create_new_device_alert(conn, device, info)
        alerts = quarantine.decorate_alerts(conn, models.list_alerts(conn))
    alert = alerts[0]
    assert alert["title"] == "New device waiting for approval"
    assert "Kitchen Cam joined your network and is waiting for approval; it has no internet until you approve it." in alert["description"]
    assert [a["id"] for a in alert["actions"]] == ["approve", "block"]
    assert alert["actions"][0]["body"] == {"state": 1}
    assert alert["actions"][1]["body"] == {"state": 2}


def test_alert_unchanged_when_off(db_path):
    device = _add(db_path, "AA:00:00:00:00:0B", "10.0.0.57")
    info = {"hostname": "Lamp", "model": None, "vendor": None, "ip": "10.0.0.57",
            "mac": "AA:00:00:00:00:0B", "device_type": "light", "confidence": 0.5}
    with models.get_conn(db_path) as conn:
        create_new_device_alert(conn, device, info)
        alert = quarantine.decorate_alerts(conn, models.list_alerts(conn))[0]
    assert alert["title"] == "New device connected"
    assert "actions" not in alert


def test_dns_blocked_with_quarantine_category(patched_db, db_path, tmp_path):
    _mode(db_path, "block")
    device = _add(db_path, "AA:00:00:00:00:0C", "10.0.0.58")
    proxy = DNSProxy(BlocklistManager(tmp_path / "blocklist.txt"), dynamic_upstream=False)
    response = proxy._process(DNSRecord.question("clean.example", "A").pack(), "10.0.0.58")
    assert DNSRecord.parse(response).header.rcode == RCODE.NXDOMAIN
    with models.get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM traffic_logs WHERE device_id = ?", (device,)).fetchone()
    assert row["was_blocked"] == 1
    assert row["threat_reason"] == "waiting for approval"
    assert row["block_category"] == "quarantine"


def test_guest_limited_fans_out_to_device_policy(db_path):
    _mode(db_path, "guest_limited")
    device = _add(db_path, "AA:00:00:00:00:0D", "10.0.0.59")
    with models.get_conn(db_path) as conn:
        allowed = quarantine.dns_decision(conn, device, "clean.example")
        assert allowed is not None and allowed.blocked is False
        conn.execute(
            "INSERT INTO device_policies (device_id, internet_enabled, updated_at) VALUES (?, 0, 'x')",
            (device,),
        )
        paused = quarantine.dns_decision(conn, device, "clean.example")
        assert paused.blocked is True and paused.reason == "internet paused for device"
        assert quarantine.dns_decision(conn, None, "x.example") is None


def test_endpoints_auth_and_flow(qclient, auth_headers, db_path):
    assert qclient.get("/settings/quarantine").json()["mode"] == "off"
    assert qclient.put("/settings/quarantine", json={"mode": "block"}).status_code == 401
    assert qclient.put("/settings/quarantine", json={"mode": "nope"}, headers=auth_headers).status_code == 422
    body = qclient.put("/settings/quarantine", json={"mode": "block"}, headers=auth_headers).json()
    assert body["mode"] == "block" and body["activated_at"] and body["explanation"]

    device = _add(db_path, "AA:00:00:00:00:0E", "10.0.0.61")
    assert qclient.post(f"/devices/{device}/guest-pass", json={"hours": 2}).status_code == 401
    assert qclient.delete(f"/devices/{device}/guest-pass").status_code == 401
    assert qclient.post(f"/devices/{device}/guest-pass", json={"hours": 0}, headers=auth_headers).status_code == 422
    assert qclient.post("/devices/9999/guest-pass", json={"hours": 2}, headers=auth_headers).status_code == 404
    ok = qclient.post(f"/devices/{device}/guest-pass", json={"hours": 2}, headers=auth_headers)
    assert ok.status_code == 200 and ok.json()["guest_pass_until"]
    listed = qclient.get("/quarantine/devices").json()
    assert listed[0]["id"] == device and listed[0]["status"] == "guest_pass"
    assert listed[0]["guest_pass_remaining_seconds"] > 0
    assert qclient.delete(f"/devices/{device}/guest-pass", headers=auth_headers).json()["ended"] is True
    assert qclient.get("/quarantine/devices").json()[0]["status"] == "waiting"
    qclient.patch(f"/devices/{device}/authorization", json={"state": 1}, headers=auth_headers)
    assert qclient.get("/quarantine/devices").json() == []
    # Not waiting any more: guest pass is refused.
    assert qclient.post(f"/devices/{device}/guest-pass", json={"hours": 2}, headers=auth_headers).status_code == 409
