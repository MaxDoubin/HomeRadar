"""Adversarial review of the merged 2.0 API: every route sits behind the trust boundary.

The route list is enumerated from the routers themselves, so a new route module
that forgets the pairing token (or whose path is not covered by the security
middleware) fails here instead of shipping.
"""
from __future__ import annotations

import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.routing import Route

from backend.api.insights_routes import router as insights_router
from backend.api.routes import router as api_router
from backend.api.websocket import router as websocket_router
from backend.security import (
    _PUBLIC_PATHS,
    ApplianceSecurityMiddleware,
    host_allowed,
    path_requires_auth,
)

LAN_STRANGER = ("192.168.1.77", 40000)
INTERNET_STRANGER = ("203.0.113.9", 40000)
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
# The only request a stranger may make that changes anything: redeeming a
# pairing code (rate limited, and useless without the code on the screen).
PUBLIC_WRITES = {("POST", "/pair/claim")}


def _walk(routes):
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _walk(inner.routes)
        elif isinstance(route, Route):
            yield route


def _all_routes():
    found = [
        (method, route.path)
        for route in _walk([*api_router.routes, *insights_router.routes])
        for method in sorted(route.methods - {"HEAD", "OPTIONS"})
    ]
    assert len(found) > 100, "route enumeration is broken"
    return found


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


@pytest.fixture
def full_app(patched_db):
    app = FastAPI()
    app.include_router(api_router)
    app.include_router(insights_router)
    app.include_router(websocket_router)
    app.add_middleware(ApplianceSecurityMiddleware)
    return app


def test_every_api_path_is_covered_by_the_security_middleware():
    uncovered = sorted(
        {path for _, path in _all_routes() if path not in _PUBLIC_PATHS and not path_requires_auth(_concrete(path))}
    )
    assert uncovered == [], f"add these to backend.security._PROTECTED_PREFIXES: {uncovered}"


@pytest.mark.parametrize("stranger", [LAN_STRANGER, INTERNET_STRANGER])
def test_unpaired_remote_client_is_refused_on_every_route(full_app, stranger):
    leaks = []
    with TestClient(full_app, client=stranger) as remote:
        for method, path in _all_routes():
            if path in _PUBLIC_PATHS and method == "GET":
                continue
            kwargs = {"json": {}} if method in MUTATING else {}
            status = remote.request(method, _concrete(path), **kwargs).status_code
            if (method, path) in PUBLIC_WRITES:
                assert status in (400, 422), (method, path, status)
            elif status not in (401, 403):
                leaks.append((method, path, status))
    assert leaks == []


def test_a_bad_token_is_refused_on_every_route(full_app):
    headers = {"X-HomeRadar-Token": "not-the-token"}
    with TestClient(full_app, client=LAN_STRANGER) as remote:
        for method, path in _all_routes():
            if path in _PUBLIC_PATHS:
                continue
            kwargs = {"json": {}} if method in MUTATING else {}
            status = remote.request(method, _concrete(path), headers=headers, **kwargs).status_code
            assert status in (401, 403), (method, path, status)


def test_every_write_needs_the_token_even_from_the_appliance_itself(full_app, patched_db):
    """Loopback trust covers reads and first-run setup only, never other changes."""
    from backend.db import models

    with models.get_conn(patched_db) as conn:
        models.set_settings(conn, {"setup_complete": "true"})
    bootstrap = {("POST", "/pair/start")}  # the kiosk shows a pairing code without a token
    open_writes = []
    with TestClient(full_app) as local:
        for method, path in _all_routes():
            if method not in MUTATING or (method, path) in PUBLIC_WRITES | bootstrap:
                continue
            status = local.request(method, _concrete(path), json={}).status_code
            if status != 401:
                open_writes.append((method, path, status))
    assert open_writes == []


def test_new_household_reads_are_closed_to_strangers_and_open_to_paired_clients(full_app, auth_headers):
    reads = [
        "/scores/household", "/protection/status", "/protection/setup", "/internet-health/status",
        "/internet-health/history", "/internet-health/outages", "/timeline", "/timeline/weekly-summary",
        "/impact", "/people",
    ]
    with TestClient(full_app, client=LAN_STRANGER) as remote:
        for path in reads:
            assert remote.get(path).status_code == 401, path
            assert remote.get(path, headers=auth_headers).status_code == 200, path
    with TestClient(full_app) as local:  # the appliance's own screen / kiosk
        for path in reads:
            assert local.get(path).status_code == 200, path


@pytest.mark.parametrize(
    "host", ["localhost:8000?x", "localhost:8000/x?", "testserver:80#", "127.0.0.1:1/?", "testserver /", "testserver:x"]
)
def test_malformed_host_header_is_not_mistaken_for_a_known_name(client, host):
    assert host_allowed(host) is False
    assert client.get("/status", headers={"Host": host}).status_code == 421


def test_cookie_is_ignored_for_requests_from_another_origin(client, auth_token):
    """Another port on the same host is the same *site* for SameSite cookies."""
    client.cookies.set("homeradar_token", auth_token)
    foreign = {"Origin": "http://testserver:3000"}
    assert client.post("/trust/recalculate", headers=foreign).status_code == 401
    assert client.get("/dashboard", headers=foreign).status_code == 401
    # Same origin, and callers that present the token explicitly, are unaffected.
    assert client.post("/trust/recalculate", headers={"Origin": "http://testserver"}).status_code == 200
    assert client.post("/trust/recalculate").status_code == 200
    explicit = {**foreign, "X-HomeRadar-Token": auth_token}
    assert client.post("/trust/recalculate", headers=explicit).status_code == 200


# ---- public demo: a visitor never gets the household's token ------------------

@pytest.mark.parametrize("client", [LAN_STRANGER, INTERNET_STRANGER, ("127.0.0.1", 40000)])
def test_public_demo_never_hands_out_the_pairing_token(full_app, auth_token, monkeypatch, client):
    """The token outlives demo mode, so no visitor may read it from any address, header
    or route. Loopback here is a reverse proxy in front of the demo."""
    from backend import config

    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    headers = {"X-HomeRadar-Local": "1"}
    if client[0] == "127.0.0.1":
        headers["X-Forwarded-For"] = INTERNET_STRANGER[0]
    with TestClient(full_app, client=client, headers=headers) as visitor:
        for path in ("/pair/local-token", "/pair/local-token/"):
            assert visitor.get(path).status_code == 403
        for method, path in _all_routes():
            if method == "GET":
                response = visitor.get(_concrete(path))
                assert auth_token not in response.text, path


def test_a_demo_visitor_passes_the_token_check_only_where_the_demo_allows(full_app, auth_token, monkeypatch):
    from backend import config

    with TestClient(full_app, client=INTERNET_STRANGER) as visitor:
        monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
        assert visitor.post("/demo/simulate-attack", json={"kind": "deauth"}).status_code == 200
        for method, path in _all_routes():
            if method in MUTATING and (method, path) not in {
                ("POST", "/demo/simulate-attack"), ("POST", "/demo/household-activity"),
            }:
                assert visitor.request(method, _concrete(path), json={}).status_code == 403, (method, path)
        # Demo mode off: the same visitor is a stranger again.
        monkeypatch.setattr(config, "DEMO_MODE_ENABLED", False)
        host = {"Host": "192.168.1.5"}
        assert visitor.post("/demo/simulate-attack", json={"kind": "deauth"}, headers=host).status_code == 401
