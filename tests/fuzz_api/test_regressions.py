"""One regression test per vulnerability / crash found by the API fuzzing campaign.

Every test asserts the *secure* behaviour and is expected to FAIL against the current
code, hence ``xfail(strict=True)``: when a fix lands the test XPASSes, strict mode turns
that into a failure, and whoever fixed it removes the marker. No application code is
changed here. See tests/fuzz_api/README.md for reproducers and root causes.
"""
from __future__ import annotations

import concurrent.futures as cf
import hmac
import threading

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

EVIL = {"Origin": "https://evil.example"}


@pytest.fixture
def local(app):
    """The appliance's own browser: loopback peer (Starlette's TestClient counts as local)."""
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


# FZ-01 ---------------------------------------------------------------------------------
@pytest.mark.xfail(strict=True, reason="FZ-01 DNS rebinding: Host header is never validated (security.py:150)")
def test_fz01_rebinding_host_cannot_read_local_token(local):
    r = local.get("/pair/local-token", headers={"Host": "evil.example"})
    assert r.status_code in (400, 403), f"token handed to Host=evil.example: {r.text}"


@pytest.mark.xfail(strict=True, reason="FZ-01 DNS rebinding: sensitive reads succeed token-less for any Host")
def test_fz01_rebinding_host_cannot_read_devices(local):
    assert local.get("/devices", headers={"Host": "attacker.com:8000"}).status_code in (400, 401, 403)


# FZ-02 ---------------------------------------------------------------------------------
@pytest.mark.xfail(strict=True, reason="FZ-02 cross-site WebSocket hijack: /ws never checks Origin (websocket.py:57)")
def test_fz02_cross_origin_websocket_is_refused(local):
    try:
        with local.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()
    except WebSocketDisconnect:
        return
    pytest.fail("snapshot of devices/alerts streamed to Origin https://evil.example")


# FZ-03 ---------------------------------------------------------------------------------
@pytest.mark.xfail(strict=True, reason="FZ-03 CSRF: POST /pair/start accepted from a hostile Origin without a token")
def test_fz03_cross_origin_pair_start_is_refused(local):
    r = local.post("/pair/start", headers={**EVIL, "Content-Type": "text/plain"})
    assert r.status_code in (400, 401, 403), r.text


# FZ-04 ---------------------------------------------------------------------------------
@pytest.mark.xfail(strict=True, reason="FZ-04 pairing lockout race: check-then-increment is not atomic (pairing.py:116-125)")
def test_fz04_parallel_guesses_respect_five_failure_limit(patched_db, monkeypatch):
    from backend import pairing
    from backend.db import get_conn  # patched by the fixture on backend.pairing
    calls, lock, real = [0], threading.Lock(), hmac.compare_digest

    def counting(a, b):
        with lock:
            calls[0] += 1
        return real(a, b)

    monkeypatch.setattr(pairing.hmac, "compare_digest", counting)
    def attempt(guess):
        with pairing.get_conn() as conn:
            return pairing.redeem_pairing_code(conn, guess)

    worst = 0
    for _ in range(6):  # the race is probabilistic; a handful of rounds makes it reliable
        calls[0] = 0
        with pairing.get_conn() as conn:
            pairing.issue_pairing_code(conn)  # also clears the failure counter
        with cf.ThreadPoolExecutor(48) as ex:
            list(ex.map(attempt, [f"{n:06d}" for n in range(600)]))
        worst = max(worst, calls[0])
    assert worst <= pairing._MAX_FAILURES, f"{worst} guesses evaluated in one lockout window, limit is {pairing._MAX_FAILURES}"


# FZ-05 ---------------------------------------------------------------------------------
BIG = 2**63  # one past SQLite's INTEGER range


@pytest.mark.xfail(strict=True, reason="FZ-05 OverflowError -> HTTP 500 for out-of-range integer ids (models.py:166 and callers)")
@pytest.mark.parametrize("suffix", ["", "/trust", "/traffic", "/traffic/timeseries", "/habits", "/policy",
                                    "/findings"])
def test_fz05_device_id_out_of_range_is_not_a_500(local, auth_headers, suffix):
    assert local.get(f"/devices/{BIG}{suffix}", headers=auth_headers).status_code < 500


@pytest.mark.xfail(strict=True, reason="FZ-05 GET /traffic?device_id=<huge> -> 500")
def test_fz05_traffic_device_id_out_of_range(local, auth_headers):
    assert local.get(f"/traffic?device_id={BIG}", headers=auth_headers).status_code < 500


@pytest.mark.xfail(strict=True, reason="FZ-05 POST /traffic/observe bytes_sent has no upper bound -> 500 (traffic_routes.py:17)")
def test_fz05_observe_huge_byte_counter(local, auth_headers):
    r = local.post("/traffic/observe", headers=auth_headers,
                   json={"source_ip": "192.168.1.5", "destination_ip": "8.8.8.8", "bytes_sent": 2**70})
    assert r.status_code < 500


# FZ-06 ---------------------------------------------------------------------------------
@pytest.mark.xfail(strict=True, reason="FZ-06 GET /blocklists discloses the absolute server file path")
def test_fz06_blocklists_does_not_leak_filesystem_path(local, auth_headers, patched_blocklists):
    body = local.get("/blocklists", headers=auth_headers).json()
    assert "path" not in body and "/" not in str(body.get("path", ""))


# FZ-07 ---------------------------------------------------------------------------------
@pytest.mark.xfail(strict=True, reason="FZ-07 CR/LF in household_name is stored and later makes the digest e-mail raise ValueError -> 500")
def test_fz07_household_name_with_newline_rejected(local, auth_headers):
    r = local.patch("/settings", headers=auth_headers, json={"household_name": "Evil\r\nBcc: x@evil.example"})
    assert r.status_code == 422


# FZ-08 ---------------------------------------------------------------------------------
@pytest.mark.xfail(strict=True, reason="FZ-08 no size limit on custom_dns_records (re-parsed on every DNS query, echoed on every /settings)")
def test_fz08_custom_dns_records_size_is_bounded(local, auth_headers):
    import json
    blob = json.dumps({f"h{n}.home": "10.0.0.1" for n in range(100_000)})
    assert local.patch("/settings", headers=auth_headers, json={"custom_dns_records": blob}).status_code in (413, 422)
