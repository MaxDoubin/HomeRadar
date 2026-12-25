"""Group F1: Host/Origin hardening, pairing limiter, demo allow-list, log redaction."""
from __future__ import annotations

import logging
import threading
from unittest import mock

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import config, pairing
from backend.db import models
from backend.security import _RedactTokenFilter, demo_denies

REMOTE = ("203.0.113.7", 50000)
LOCAL_HDR = {"X-HomeRadar-Local": "1"}


def test_unknown_host_gets_421(client):
    assert client.get("/status", headers={"Host": "evil.example.com"}).status_code == 421
    assert client.get("/status", headers={"Host": "evil.example.com:8000"}).status_code == 421


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "192.168.1.5", "homeradar.local:8000"])
def test_known_hosts_allowed(client, host):
    assert client.get("/status", headers={"Host": host}).status_code == 200


def test_rebinding_cannot_read_token_or_backups(client):
    bad = {"Host": "rebind.attacker.net", **LOCAL_HDR}
    assert client.get("/pair/local-token", headers=bad).status_code == 421
    assert client.get("/backups/homeradar.db", headers={"Host": "rebind.attacker.net"}).status_code == 421


def test_foreign_origin_loses_loopback_trust(client):
    headers = {"Origin": "http://evil.example.com"}
    assert client.get("/backups", headers=headers).status_code == 401
    assert client.get("/backups/homeradar.db", headers=headers).status_code == 401
    assert client.get("/pair/local-token", headers={**headers, **LOCAL_HDR}).status_code == 403
    # CSRF on bootstrap: a cross-site page cannot mint a pairing code.
    assert client.post("/pair/start", headers=headers).status_code == 403
    assert client.post("/setup", headers=headers, json={}).status_code == 403


def test_same_origin_and_cors_origin_keep_trust(client, monkeypatch):
    assert client.get("/backups", headers={"Origin": "http://testserver"}).status_code == 200
    monkeypatch.setattr(config, "CORS_ALLOW_ORIGINS", ["http://trusted.example"])
    assert client.get("/backups", headers={"Origin": "http://trusted.example"}).status_code == 200


def test_local_token_requires_header(client):
    assert client.get("/pair/local-token").status_code == 403
    assert client.get("/pair/local-token", headers=LOCAL_HDR).status_code == 200


@pytest.mark.parametrize(
    "extra", [{"X-Forwarded-For": "203.0.113.9"}, {"Forwarded": "for=203.0.113.9"}, {"Via": "1.1 proxy"}, {"X-Forwarded-Host": "x"}]
)
def test_proxy_headers_from_loopback_refuse_trust(client, extra):
    assert client.get("/pair/local-token", headers={**LOCAL_HDR, **extra}).status_code == 403
    assert client.get("/dashboard", headers=extra).status_code == 401


def test_ws_foreign_origin_closed_4403(client, auth_token):
    with pytest.raises(WebSocketDisconnect) as info:
        with client.websocket_connect(f"/ws?token={auth_token}", headers={"Origin": "http://evil.example.com"}):
            pass
    assert info.value.code == 4403


def test_ws_foreign_host_closed_4403(client, auth_token):
    with pytest.raises(WebSocketDisconnect) as info:
        with client.websocket_connect(f"/ws?token={auth_token}", headers={"Host": "evil.example.com"}):
            pass
    assert info.value.code == 4403


def test_ws_same_origin_and_no_origin_work(client):
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "snapshot"
    with client.websocket_connect("/ws", headers={"Origin": "http://testserver"}) as ws:
        assert ws.receive_json()["type"] == "snapshot"


def test_non_ascii_authorization_is_401_not_500(app):
    with TestClient(app, client=REMOTE, raise_server_exceptions=False) as remote:
        response = remote.post("/pair/regenerate", headers={"X-HomeRadar-Token": "café".encode("latin-1")})
        assert response.status_code == 401
        response = remote.get("/dashboard", headers={"Authorization": "Bearer café".encode("latin-1")})
        assert response.status_code == 401


def test_non_ascii_claim_code_never_500(client):
    client.post("/pair/start")
    response = client.post("/pair/claim", json={"code": "éééééé"})
    assert response.status_code in (400, 422)
    assert client.post("/pair/claim", json={"code": "12ab56"}).status_code in (400, 422)


def test_verify_token_and_redeem_handle_non_ascii(patched_db, db_path):
    with models.get_conn(db_path) as conn:
        pairing.issue_pairing_code(conn)
        assert pairing.verify_token(conn, "café") is False
        assert pairing.redeem_pairing_code(conn, "café", "10.0.0.1") is None


def test_concurrent_guesses_are_capped(patched_db, db_path):
    with models.get_conn(db_path) as conn:
        issued = pairing.issue_pairing_code(conn)
    wrong = "000000" if issued["code"] != "000000" else "111111"
    evaluated = []
    real = pairing.hmac.compare_digest

    def counting(a, b):
        evaluated.append(1)
        return real(a, b)

    def guess():
        with models.get_conn(db_path) as conn:
            pairing.redeem_pairing_code(conn, wrong, "10.0.0.9")

    with mock.patch.object(pairing.hmac, "compare_digest", counting):
        threads = [threading.Thread(target=guess) for _ in range(40)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert len(evaluated) <= pairing._MAX_FAILURES


def test_lockout_is_per_ip_and_idle_failures_not_counted(patched_db, db_path):
    with models.get_conn(db_path) as conn:
        # No code pending: guesses are not failures.
        for _ in range(10):
            assert pairing.redeem_pairing_code(conn, "000000", "10.0.0.1") is None
        issued = pairing.issue_pairing_code(conn)
        wrong = "000000" if issued["code"] != "000000" else "111111"
        for _ in range(5):
            pairing.redeem_pairing_code(conn, wrong, "10.0.0.1")
        assert pairing.redeem_pairing_code(conn, issued["code"], "10.0.0.1") is None
        # Another LAN host is unaffected by the first host's lockout.
        assert pairing.redeem_pairing_code(conn, issued["code"], "10.0.0.2") is not None


def test_global_cap_stops_distributed_guessing(patched_db, db_path):
    with models.get_conn(db_path) as conn:
        issued = pairing.issue_pairing_code(conn)
        wrong = "000000" if issued["code"] != "000000" else "111111"
        for i in range(pairing._MAX_GLOBAL_FAILURES):
            pairing.redeem_pairing_code(conn, wrong, f"10.1.0.{i}")
        assert pairing.redeem_pairing_code(conn, issued["code"], "10.9.9.9") is None


@pytest.mark.parametrize(
    ("method", "path", "denied"),
    [
        ("GET", "/dashboard", False),
        ("POST", "/demo/simulate-attack", False),
        ("POST", "/demo/household-activity", False),
        ("POST", "/setup", True),
        ("POST", "/scan", True),
        ("POST", "/traffic/observe", True),
        ("PUT", "/devices/1/policy", True),
        ("POST", "/dns/cache/clear", True),
        ("GET", "/backups", True),
        ("GET", "//backups/", True),
        ("PATCH", "/alerts/1", True),
    ],
)
def test_demo_is_an_allow_list(method, path, denied):
    assert demo_denies(method, path) is denied


def test_demo_remote_cannot_post_setup(app, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    with TestClient(app, client=REMOTE) as remote:
        assert remote.post("/setup", json={}).status_code == 403
        assert remote.post("/scan").status_code == 403


def test_public_status_and_health_hide_household_details(app, auth_headers):
    with TestClient(app, client=REMOTE) as remote:
        status = remote.get("/status").json()
        assert "device_count" not in status and "security_score" not in status
        health = remote.get("/health").json()
        assert set(health) <= {"status", "database", "dns"}
        full = remote.get("/status", headers=auth_headers).json()
        assert "device_count" in full
        assert "disk" in remote.get("/health", headers=auth_headers).json()


def test_local_client_still_gets_full_health(client):
    assert {"disk", "last_device_seen", "backup_count"} <= set(client.get("/health").json())


def test_quick_check_is_cached(patched_db, db_path):
    from backend import maintenance

    maintenance._quick_check_cache.clear()
    with models.get_conn(db_path) as conn:
        maintenance.health_report(conn)
        with mock.patch.object(maintenance, "time") as fake_time:
            fake_time.monotonic.return_value = maintenance._quick_check_cache[next(iter(maintenance._quick_check_cache))][0] + 5
            maintenance.health_report(conn)
        assert len(maintenance._quick_check_cache) == 1


def test_access_log_token_is_redacted():
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "GET", "/ws?token=SECRET123&x=1", "1.1", 200), None,
    )
    _RedactTokenFilter().filter(record)
    assert "SECRET123" not in record.getMessage()
    assert "token=[redacted]" in record.getMessage()


def test_huge_path_ids_are_422(client, auth_headers):
    assert client.get(f"/devices/{2**63}").status_code == 422
    assert client.patch(f"/alerts/{2**63}", headers=auth_headers, json={"resolved": True}).status_code == 422
    assert client.get("/traffic", params={"device_id": 2**63}).status_code == 422


def test_access_log_redaction_survives_uvicorn_logging_config():
    import logging
    import logging.config

    import uvicorn.config

    from backend.security import install_access_log_redaction

    # uvicorn applies its dictConfig at server start (after import), which wipes
    # logger filters; lifespan startup re-installs them via this same function.
    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
    install_access_log_redaction()
    for name, fmt, args in (
        ("uvicorn.access", '%s - "%s %s HTTP/%s" %d', ("1.2.3.4:1", "GET", "/ws?token=SECRETX&a=1", "1.1", 200)),
        ("uvicorn.error", '%s - "WebSocket %s" 403', ("1.2.3.4:1", "/ws?token=SECRETX&a=1")),
    ):
        log = logging.getLogger(name)
        record = log.makeRecord(name, logging.INFO, "", 0, fmt, args, None)
        assert log.filter(record)
        assert "SECRETX" not in record.getMessage()
