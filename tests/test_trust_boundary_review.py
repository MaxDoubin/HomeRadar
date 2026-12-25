"""Adversarial review of the merged 2.0 API: every route sits behind the trust boundary.

The route list is read from the app itself, so a new route module that forgets the pairing
token, or whose feature file does not say who may use it (``ROLES`` in backend/features),
fails here instead of shipping.
"""
from __future__ import annotations

import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from backend import features
from backend.main import register_routes
from backend.security import OWN_SOCKET, ApplianceSecurityMiddleware, app_routes, app_sockets, host_allowed

LAN_STRANGER = ("192.168.1.77", 40000)
INTERNET_STRANGER = ("203.0.113.9", 40000)
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
# The only request a stranger may make that changes anything: redeeming a
# pairing code (rate limited, and useless without the code on the screen).
PUBLIC_WRITES = {("POST", "/pair/claim")}


# Everything that may ever be used without the key, as "GET /path/{id}". This wave's and
# first-ground's addresses are reserved here once, before they exist, so nobody edits this
# file again without thinking hard about it.
KEYLESS = {
    "GET /status", "GET /health", "POST /pair/claim",
    "GET /me/setup", "GET /me/connection", "POST /me/link-check",
    "GET /me/cards", "POST /me/cards/{card}",
    "GET /my/round/{kind}", "GET /rounds/now", "POST /rounds/join", "GET /rounds/{id}",
    "POST /rounds/{id}/act", "POST /rounds/{id}/leave", "POST /rounds/{id}/door", "POST /rounds/{id}/end",
}


def _new_app() -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    register_routes(app)
    app.add_middleware(ApplianceSecurityMiddleware)
    return app


def _all_routes(app=None):
    found = [
        (method, path)
        for path, methods in app_routes(app or _new_app())
        for method in sorted(methods - {"HEAD", "OPTIONS"})
    ]
    assert len(found) > 100, "route enumeration is broken"
    return found


def _is_open(method: str, path: str) -> bool:
    return features.roles().get(f"{method} {path}") in (features.PUBLIC, features.HOME)


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


@pytest.fixture
def full_app(patched_db):
    return _new_app()


def _sockets(app) -> set[str]:
    """The WebSockets, beside the dashboard's own, which asks for everything itself
    (tests/test_websocket.py)."""
    return {f"WEBSOCKET {path}" for path in app_sockets(app) if path != OWN_SOCKET}


def undeclared(app) -> list[str]:
    """Addresses nobody declared a role for."""
    return sorted(({f"{method} {path}" for method, path in _all_routes(app)} | _sockets(app)) - features.roles().keys())


def unreserved() -> list[str]:
    """Addresses open to devices without the key that are not on the list above."""
    named = {re.sub(r"\{[^}]+\}", "{}", route) for route in KEYLESS}
    return sorted(
        route for route, role in features.roles().items()
        if role in (features.PUBLIC, features.HOME) and re.sub(r"\{[^}]+\}", "{}", route) not in named
    )


def test_every_address_says_who_may_use_it(full_app):
    assert undeclared(full_app) == [], "add these to ROLES in the feature file they belong to"
    assert unreserved() == [], "these would answer anybody without the key"


def test_every_declared_address_exists(full_app):
    existing = {f"{method} {path}" for method, path in _all_routes(full_app)} | _sockets(full_app)
    assert app_sockets(full_app) == [OWN_SOCKET]
    assert sorted(features.roles().keys() - existing) == []


def answered_by_another(app) -> list[tuple[str, str]]:
    """Ask every address through the whole app; those that a different one answered."""
    answered: list[str | None] = []

    @app.middleware("http")
    async def note(request: Request, call_next):
        response = await call_next(request)
        answered.append(getattr(request.state, "homeradar_route", None))
        chosen = request.scope.get("route")
        answered.append(f"{request.method} {chosen.path}" if chosen else None)
        return response

    wrong = []
    here = {"X-HomeRadar-Local": "1"}  # what the appliance's own screen sends
    with TestClient(app, client=("127.0.0.1", 40000), headers=here) as local:
        for method, path in _all_routes(app):
            asked = f"{method} {path}"
            answered.clear()
            # Half a JSON object: a route with a body refuses it before it does anything.
            broken = {"content": b"{", "headers": {"Content-Type": "application/json"}} if method in MUTATING else {}
            local.request(method, _concrete(path), **broken)
            wrong += [(asked, str(other)) for other in answered if other != asked][:1]
    return wrong


def test_no_address_is_answered_by_another_one(full_app):
    """/devices/{device_id} would swallow a later /devices/answering."""
    assert answered_by_another(full_app) == []


@pytest.mark.parametrize("stranger", [LAN_STRANGER, INTERNET_STRANGER])
def test_unpaired_remote_client_is_refused_on_every_route(full_app, stranger):
    leaks = []
    with TestClient(full_app, client=stranger) as remote:
        for method, path in _all_routes():
            if _is_open(method, path) and method == "GET":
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
            if _is_open(method, path):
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


def test_a_page_on_another_port_needs_the_token_itself(client, auth_token):
    foreign = {"Origin": "http://testserver:3000"}
    assert client.post("/trust/recalculate", headers=foreign).status_code == 401
    assert client.get("/dashboard", headers=foreign).status_code == 401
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
