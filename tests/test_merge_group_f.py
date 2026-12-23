"""Behaviour that only exists once Group F (hardening) is combined with groups A-E."""
from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from backend import quarantine
from backend.db import models

REMOTE = ("192.168.1.77", 51234)


def test_paired_remote_browser_gets_full_status_and_new_pages(app, auth_headers):
    """F trims /status and /health for strangers only: a token keeps every field."""
    with TestClient(app, client=REMOTE) as remote:
        trimmed = remote.get("/status").json()
        assert set(trimmed) == {"status", "dns_enabled"}
        full = remote.get("/status", headers=auth_headers).json()
        assert {"device_count", "open_alert_count", "security_score", "security_grade"} <= set(full)
        health = remote.get("/health", headers=auth_headers).json()
        assert {"disk", "blocklists", "write"} <= set(health)
        assert set(remote.get("/health").json()) <= {"status", "database", "dns"}
        for path in ("/protection/status", "/internet-health/status", "/dashboard"):
            assert remote.get(path, headers=auth_headers).status_code == 200, path


def test_local_browser_and_kiosk_get_full_status(client):
    status = client.get("/status").json()  # what kiosk/status-display.html reads
    assert {"device_count", "open_alert_count", "security_score"} <= set(status)
    assert client.get("/protection/status").status_code == 200
    assert client.get("/internet-health/status").status_code == 200


def test_alerts_keep_group_fields_through_pagination(client, auth_headers, db_path):
    with models.get_conn(db_path) as conn:
        quarantine.set_mode(conn, "block")  # the device below is really held for approval
        device_id = models.upsert_device(conn, "AA:BB:CC:00:99:01", "192.168.1.90", "cam", "Acme")
        models.create_alert_once(conn, device_id, "warning", "Odd traffic", "first")
        models.create_alert_once(conn, device_id, "warning", "Odd traffic", "again")
        models.create_alert(conn, device_id, "critical", "Port exposed", "x")
        models.create_alert(conn, None, "info", "FYI", "y")
        models.create_alert(conn, device_id, "warning", quarantine.ALERT_TITLE, "held")
    everything = client.get("/alerts").json()
    assert len(everything) >= 3
    page = client.get("/alerts", params={"limit": 1, "offset": 0}).json()
    assert len(page) == 1 and page[0]["id"] == everything[0]["id"]
    assert client.get("/alerts", params={"limit": 1, "offset": 1}).json()[0]["id"] == everything[1]["id"]
    warnings = client.get("/alerts", params={"severity": "warning"}).json()
    odd = next(a for a in warnings if a["title"] == "Odd traffic")
    assert all(a["severity"] == "warning" for a in warnings)
    assert odd["alert_key"] and odd["occurrence_count"] == 2  # Group A dedupe fields
    held = [a for a in warnings if a["title"] == quarantine.ALERT_TITLE]
    assert held and {x["id"] for x in held[0]["actions"]} == {"approve", "block"}  # Group C decoration
    assert client.get("/alerts", params={"severity": "nope"}).status_code == 422
    patched = client.patch(f"/alerts/{odd['id']}", headers=auth_headers, json={"resolved": True}).json()
    assert patched["is_resolved"] is True and patched["device"]["id"] == device_id  # Group A
    assert client.patch(f"/alerts/{2**63}", headers=auth_headers, json={"resolved": True}).status_code == 422


def test_summary_split_comes_from_the_covering_index_scan(db_path):
    with models.get_conn(db_path) as conn:
        columns = [row[2] for row in conn.execute("PRAGMA index_info(idx_traffic_created_cover)")]
        assert columns[0] == "created_at" and "block_category" in columns
        for domain, blocked, category in (
            ("ads.example", 1, "ads"), ("bad.example", 1, "malware"), ("ok.example", 0, None),
        ):
            models.log_traffic(conn, device_id=None, domain=domain, was_blocked=bool(blocked), block_category=category)
        summary = models.traffic_summary(conn, hours=24)
    assert summary["queries"] == 3 and summary["blocked"] == 2
    assert summary["threats_blocked"] + summary["trackers_blocked"] + summary["other_blocked"] == 2
    bucket = summary["timeline"][-1]
    assert bucket["threats"] + bucket["trackers"] + bucket["other"] == 2


def test_older_covering_index_is_rebuilt_with_block_category(tmp_path):
    path = str(tmp_path / "f-dev.db")
    models.init_db(path)
    raw = sqlite3.connect(path)
    raw.execute("DROP INDEX idx_traffic_created_cover")
    raw.execute(
        "CREATE INDEX idx_traffic_created_cover ON traffic_logs("
        "created_at, domain, was_blocked, device_id, bytes_sent, bytes_received)"
    )
    raw.commit()
    raw.close()
    models.init_db(path)
    with sqlite3.connect(path) as conn:
        columns = [row[2] for row in conn.execute("PRAGMA index_info(idx_traffic_created_cover)")]
    assert "block_category" in columns
