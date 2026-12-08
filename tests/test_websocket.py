"""Tests for the /ws real-time dashboard snapshot endpoint."""
from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect

from backend.db import models


@pytest.fixture
def seeded(client, db_path):
    with models.get_conn(db_path) as conn:
        device_a = models.upsert_device(
            conn, mac="AA:BB:CC:DD:EE:01", ip="192.168.1.50",
            hostname="host1", vendor="Vendor1", device_type="computer", confidence=0.8,
        )
        device_b = models.upsert_device(
            conn, mac="AA:BB:CC:DD:EE:02", ip="192.168.1.51",
            hostname="host2", vendor="Vendor2", device_type="phone", confidence=0.6,
        )
        open_alert = models.create_alert(conn, device_a, "warning", "Open alert", "still open")
        resolved_alert = models.create_alert(conn, device_b, "info", "Resolved alert", "already handled")
        models.resolve_alert(conn, resolved_alert, True)
    return {
        "device_a": device_a,
        "device_b": device_b,
        "open_alert": open_alert,
        "resolved_alert": resolved_alert,
    }


def test_snapshot_reflects_seeded_devices_and_unresolved_alerts_only(client, seeded):
    with client.websocket_connect("/ws") as ws:
        snapshot = ws.receive_json()

    assert snapshot["type"] == "snapshot"
    assert snapshot["status"]["device_count"] == 2
    assert snapshot["status"]["open_alert_count"] == 1
    assert len(snapshot["devices"]) == 2
    assert len(snapshot["alerts"]) == 1
    assert snapshot["alerts"][0]["id"] == seeded["open_alert"]
    assert "traffic" in snapshot


def test_snapshot_caps_alerts_at_25(client, db_path, seeded):
    with models.get_conn(db_path) as conn:
        for index in range(30):
            models.create_alert(conn, seeded["device_a"], "info", f"Alert {index}")

    with client.websocket_connect("/ws") as ws:
        snapshot = ws.receive_json()

    assert snapshot["status"]["open_alert_count"] == 31  # 30 new + 1 from seeded fixture
    assert len(snapshot["alerts"]) == 25


def test_second_snapshot_reflects_db_mutation(client, db_path, seeded):
    with client.websocket_connect("/ws") as ws:
        first = ws.receive_json()
        assert first["status"]["open_alert_count"] == 1

        # Resolve the open alert in between snapshots, then nudge the server
        # loop past its `await websocket.receive_text()` wait so it re-sends
        # a snapshot without waiting out the real ~3s timeout.
        with models.get_conn(db_path) as conn:
            models.resolve_alert(conn, seeded["open_alert"], True)
        ws.send_text("x")

        second = ws.receive_json()

    assert second["type"] == "snapshot"
    assert second["status"]["open_alert_count"] == 0
    assert second["alerts"] == []


def test_connect_with_valid_token_succeeds(client, auth_token):
    with client.websocket_connect(f"/ws?token={auth_token}") as ws:
        snapshot = ws.receive_json()
    assert snapshot["type"] == "snapshot"


def test_connect_with_invalid_token_is_rejected(client, auth_token):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws?token=wrongvalue") as ws:
            ws.receive_json()


def test_connect_with_no_token_param_still_succeeds(client):
    """Back-compat: omitting ?token entirely must keep working with no auth."""
    with client.websocket_connect("/ws") as ws:
        snapshot = ws.receive_json()
    assert snapshot["type"] == "snapshot"


# --- the snapshot carries the same alerts and status as the REST API ------


@pytest.fixture
def waiting_device(client, db_path):
    """A device that joined after 'approve new devices' was switched on."""
    from backend import quarantine

    with models.get_conn(db_path) as conn:
        quarantine.set_mode(conn, "block")
        device_id = models.upsert_device(
            conn, mac="AA:BB:CC:DD:EE:99", ip="192.168.1.99",
            hostname="new-phone", vendor="Vendor9", device_type="phone", confidence=0.5,
        )
        quarantine.on_new_device(conn, device_id, "192.168.1.99", "phone")
        title, text = quarantine.new_device_alert_text(conn, device_id, "new-phone", "A new device joined.")
        alert_id = models.create_alert(conn, device_id, "warning", title, text)
    return {"device_id": device_id, "alert_id": alert_id}


def _actions(alerts, alert_id):
    return next(alert for alert in alerts if alert["id"] == alert_id).get("actions")


def test_snapshot_alerts_keep_the_approve_and_block_actions(client, waiting_device):
    """Regression: the dashboard replaces its alert list with every snapshot, so a
    snapshot without ``actions`` made Approve/Block vanish seconds after loading."""
    rest = _actions(client.get("/alerts").json(), waiting_device["alert_id"])
    assert [action["id"] for action in rest] == ["approve", "block"]

    with client.websocket_connect("/ws") as ws:
        first = ws.receive_json()
        ws.send_text("x")
        second = ws.receive_json()

    for snapshot in (first, second):
        assert _actions(snapshot["alerts"], waiting_device["alert_id"]) == rest
    path = f"/devices/{waiting_device['device_id']}/authorization"
    assert {(action["method"], action["path"]) for action in rest} == {("PATCH", path)}


def test_snapshot_and_dashboard_agree_on_alerts_and_status_fields(client, seeded, waiting_device):
    dashboard = client.get("/dashboard").json()
    with client.websocket_connect("/ws") as ws:
        snapshot = ws.receive_json()

    assert snapshot["alerts"] == dashboard["alerts"]
    assert _actions(dashboard["alerts"], waiting_device["alert_id"])
    # Every status field the first page load shows must keep arriving live.
    assert set(snapshot["status"]) == set(dashboard["status"])
    for field in ("security_grade", "blocklist_status", "threats_blocked", "trackers_blocked", "other_blocked"):
        assert field in snapshot["status"]
    assert snapshot["status"]["security_grade"] == dashboard["status"]["security_grade"]
    assert snapshot["blocklists"]["state"] == dashboard["blocklists"]["state"]


def test_ordinary_alerts_in_the_snapshot_get_no_actions(client, seeded):
    with client.websocket_connect("/ws") as ws:
        snapshot = ws.receive_json()
    assert "actions" not in snapshot["alerts"][0]


def test_snapshot_is_still_computed_off_the_event_loop_by_one_shared_function():
    """Group F's design stays: one to_thread computation, built by live_dashboard."""
    import inspect

    from backend.api import system_routes, websocket as ws

    assert "to_thread(dashboard_snapshot)" in inspect.getsource(ws._refresh)
    assert ws.live_dashboard is system_routes.live_dashboard
    assert "list_decorated_alerts" in inspect.getsource(system_routes.live_dashboard)
