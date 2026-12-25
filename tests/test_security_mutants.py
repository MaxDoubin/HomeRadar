"""Behaviour tests for backend/security.py aimed at remote (non-local) clients.

The pre-existing suite only ever talks to the middleware as Starlette's
"testclient" host, which is treated as local, so the whole remote-auth path was
unverified (found by mutation testing; see docs/quality/MUTATION_TESTING.md).
These tests drive the real middleware over a stub app as a LAN client.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI, Request
from starlette.staticfiles import StaticFiles
from fastapi.testclient import TestClient

from backend import config, features, pairing
from backend.db import models
from backend.security import (
    ApplianceSecurityMiddleware,
    authorization_decision,
    demo_denies,
    extract_presented_token,
    is_local_host,
    path_requires_auth,
)

LAN = ("192.168.1.50", 50000)
LOOPBACK = ("127.0.0.1", 50000)


@pytest.fixture
def stub_app(patched_db, monkeypatch, tmp_path):
    """Every declared address, answering without doing anything, and the pages behind them."""
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", False)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    async def answer(request: Request):
        return {"ok": True}

    for route in features.roles():
        method, path = route.split(" ", 1)
        app.add_api_route(path, answer, methods=[method])
    (tmp_path / "pages" / "kiosk").mkdir(parents=True)
    for page in ("index.html", "kiosk/index.html"):
        (tmp_path / "pages" / page).write_text("a page")
    app.mount("/", StaticFiles(directory=tmp_path / "pages", html=True))
    app.add_middleware(ApplianceSecurityMiddleware)
    return app


def _remote(app, client=LAN):
    # A LAN browser addresses the appliance by its private address; the Host
    # allow-list (DNS-rebinding defence) accepts that.
    return TestClient(app, base_url="http://192.168.1.10:8000", client=client)


@pytest.fixture
def token(patched_db):
    with models.get_conn(patched_db) as conn:
        return pairing.get_or_create_token(conn)


# --- is_local_host -------------------------------------------------------

def test_bracketed_and_padded_ipv6_loopback_is_local():
    assert is_local_host("[::1]")
    assert is_local_host("  127.0.0.1  ")
    assert is_local_host("LOCALHOST")
    assert is_local_host("127.5.5.5")  # whole 127/8 is loopback
    assert not is_local_host("")
    assert not is_local_host("::ffff:192.168.1.5")
    assert not is_local_host("xx[::1]xx")


# --- extract_presented_token --------------------------------------------

def test_token_extraction_precedence_and_edges():
    # header beats bearer
    assert extract_presented_token({"x-homeradar-token": "h", "authorization": "Bearer b"}) == "h"
    assert extract_presented_token({"authorization": "Bearer b"}) == "b"
    assert extract_presented_token({"authorization": "Bearer"}) is None
    # a non-bearer scheme must never be taken as a token
    assert extract_presented_token({"authorization": "Basic abc"}) is None
    assert extract_presented_token({"authorization": "Basic"}) is None
    assert extract_presented_token({"authorization": "abc Bearer"}) is None
    assert extract_presented_token({"authorization": "BEARER   padded  "}) == "padded"
    assert extract_presented_token({"authorization": "Bearer a b"}) == "a b"
    assert extract_presented_token({"authorization": "Bearer "}) is None


# --- path_requires_auth / authorization_decision -------------------------

def test_every_protected_prefix_requires_auth_including_subpaths():
    prefixes = [
        "/dashboard", "/devices", "/inventory", "/alerts", "/traffic", "/trust",
        "/findings", "/audit", "/blocklists", "/dns", "/threat-intel", "/settings",
        "/backups", "/digest", "/scan", "/setup", "/pair", "/bedtime", "/privacy",
        "/vulnerabilities", "/habits",
    ]
    for prefix in prefixes:
        assert path_requires_auth(prefix), prefix
        assert path_requires_auth(prefix + "/sub/path"), prefix
    for open_path in ("/", "/status", "/health", "/pair/claim", "/kiosk/x.html", "/assets/a.js"):
        assert not path_requires_auth(open_path), open_path


def test_authorization_decision_matrix():
    # unprotected paths are always allowed, with status 200 exactly
    assert authorization_decision("/health", local=False, token_valid=False) == (True, 200)
    # local-only: a valid token is NOT enough
    assert authorization_decision("/pair/local-token", local=False, token_valid=True) == (False, 403)
    assert authorization_decision("/pair/local-token", local=False, token_valid=False) == (False, 403)
    assert authorization_decision("/pair/local-token", local=True, token_valid=False) == (True, 200)
    # bootstrap paths: local or token, otherwise 403 (not 401)
    for path in ("/pair/start", "/setup"):
        assert authorization_decision(path, local=True, token_valid=False) == (True, 200)
        assert authorization_decision(path, local=False, token_valid=True) == (True, 200)
        assert authorization_decision(path, local=False, token_valid=False) == (False, 403)
    # ordinary protected path
    assert authorization_decision("/devices", local=True, token_valid=False) == (True, 200)
    assert authorization_decision("/devices", local=False, token_valid=True) == (True, 200)
    assert authorization_decision("/devices", local=False, token_valid=False) == (False, 401)


def test_demo_denies_rules():
    assert demo_denies("GET", "/backups")
    assert demo_denies("GET", "/backups/download/x")
    assert demo_denies("post", "/pair/regenerate")
    assert demo_denies("POST", "/pair/start")
    assert demo_denies("PATCH", "/settings")
    assert demo_denies("POST", "/digest/send")
    assert demo_denies("POST", "/blocklists/update")
    assert demo_denies("POST", "/threat-intel/cisa-kev/update")
    # method matters: reading settings in demo mode is fine
    assert not demo_denies("GET", "/settings")
    assert not demo_denies("GET", "/pair/regenerate")
    assert not demo_denies("GET", "/devices")


# --- middleware, remote client ------------------------------------------

def test_remote_client_without_token_is_rejected_401(stub_app):
    r = _remote(stub_app).get("/devices")
    assert r.status_code == 401
    assert r.json() == {"detail": "Pair this device with Home Radar before accessing the dashboard."}


def test_remote_client_with_wrong_token_is_rejected(stub_app, token):
    c = _remote(stub_app)
    assert c.get("/devices", headers={"X-HomeRadar-Token": token + "x"}).status_code == 401
    assert c.get("/devices", headers={"Authorization": "Bearer nope"}).status_code == 401
    # a cookie is not a credential, not even with the right token
    c.cookies.set("homeradar_token", token)
    assert c.get("/devices").status_code == 401


def test_remote_client_with_valid_token_in_any_channel_is_allowed(stub_app, token):
    assert _remote(stub_app).get("/devices", headers={"X-HomeRadar-Token": token}).status_code == 200
    assert _remote(stub_app).get("/devices", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_remote_local_only_endpoint_is_403_even_with_valid_token(stub_app, token):
    r = _remote(stub_app).get("/pair/local-token", headers={"X-HomeRadar-Token": token})
    assert r.status_code == 403
    assert r.json() == {"detail": "This endpoint is available only from the appliance itself."}
    # the appliance-screen marker header does not make a LAN client local
    r = _remote(stub_app).get(
        "/pair/local-token", headers={"X-HomeRadar-Token": token, "X-HomeRadar-Local": "1"}
    )
    assert r.status_code == 403
    # On the appliance itself the endpoint needs that custom header too (a plain
    # cross-site GET cannot set it), and only the exact value "1" counts.
    local = TestClient(stub_app, client=LOOPBACK)
    assert local.get("/pair/local-token", headers={"X-HomeRadar-Local": "1"}).status_code == 200
    for headers in ({}, {"X-HomeRadar-Local": "0"}, {"X-HomeRadar-Local": "true"}):
        r = local.get("/pair/local-token", headers=headers)
        assert r.status_code == 403, headers
        assert r.json() == {"detail": "This endpoint is available only from the appliance itself."}


def test_remote_bootstrap_endpoints_are_403_without_token(stub_app, token):
    c = _remote(stub_app)
    assert c.post("/pair/start").status_code == 403
    assert c.post("/pair/start", headers={"X-HomeRadar-Token": token}).status_code == 200


def test_trailing_slash_and_root_do_not_bypass_auth(stub_app):
    c = _remote(stub_app)
    assert c.get("/devices/").status_code == 401
    assert c.get("/devices///").status_code == 401
    assert c.get("/").status_code == 200  # "/" is not protected


def test_public_paths_are_open_to_remote_clients(stub_app):
    c = _remote(stub_app)
    for p in ("/health", "/status"):
        assert c.get(p).status_code == 200
    assert c.post("/pair/claim").status_code == 200


def test_loopback_client_needs_no_token(stub_app):
    assert TestClient(stub_app, client=LOOPBACK).get("/devices").status_code == 200


def test_verify_token_failure_fails_closed(stub_app, monkeypatch):
    def boom(conn, tok):
        raise RuntimeError("db down")

    monkeypatch.setattr("backend.security.verify_token", boom)
    assert _remote(stub_app).get("/devices", headers={"X-HomeRadar-Token": "anything"}).status_code == 401


def test_token_is_checked_against_database_connection(stub_app, monkeypatch):
    seen = {}

    def fake_verify(conn, tok):
        seen["conn"] = conn
        seen["tok"] = tok
        return tok == "magic"

    monkeypatch.setattr("backend.security.verify_token", fake_verify)
    r = _remote(stub_app).get("/devices", headers={"X-HomeRadar-Token": "magic"})
    assert r.status_code == 200
    assert seen["tok"] == "magic" and seen["conn"] is not None


def test_no_token_means_no_database_lookup(stub_app, monkeypatch):
    def fail(*a, **k):
        raise AssertionError("verify_token should not run without a presented token")

    monkeypatch.setattr("backend.security.verify_token", fail)
    assert _remote(stub_app).get("/devices").status_code == 401


# --- security headers ----------------------------------------------------

EXPECTED_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
    "cache-control": "no-store",
}
CSP_DIRECTIVES = [
    "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:", "font-src 'self'", "connect-src 'self' ws: wss:",
    "frame-ancestors 'none'", "base-uri 'self'", "form-action 'self'",
]


def _assert_hardened(response):
    for name, value in EXPECTED_HEADERS.items():
        assert response.headers[name] == value, name
    csp = response.headers["content-security-policy"]
    assert csp.split("; ") == CSP_DIRECTIVES


def test_security_headers_on_success_denial_and_options(stub_app):
    c = _remote(stub_app)
    _assert_hardened(c.get("/health"))
    _assert_hardened(c.get("/devices"))  # 401 response
    _assert_hardened(c.post("/pair/start"))  # 403 response
    _assert_hardened(c.options("/devices"))  # CORS preflight style
    assert c.options("/devices").status_code == 405  # OPTIONS is never auth-gated: the app answers


def test_security_headers_do_not_override_existing(patched_db, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", False)
    app = FastAPI()

    @app.get("/health")
    async def health():
        from starlette.responses import JSONResponse

        return JSONResponse({}, headers={"Cache-Control": "max-age=5"})

    app.add_middleware(ApplianceSecurityMiddleware)
    assert TestClient(app).get("/health").headers["cache-control"] == "max-age=5"


# --- public demo mode ----------------------------------------------------

def test_demo_mode_remote_visitor_gets_access_without_token(stub_app, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    c = _remote(stub_app)
    assert c.get("/devices").status_code == 200
    # ...except for the token itself, with or without the appliance's marker header
    assert c.get("/pair/local-token", headers={"X-HomeRadar-Local": "1"}).status_code == 403
    assert c.get("/pair/local-token").status_code == 403
    assert c.get("/settings").status_code == 200


def test_demo_mode_still_blocks_dangerous_actions_for_remote_visitors(stub_app, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    c = _remote(stub_app)
    for method, path in [
        ("GET", "/backups"),
        ("POST", "/pair/regenerate"),
        ("POST", "/pair/start"),
        ("PATCH", "/settings"),
        ("POST", "/digest/send"),
        ("POST", "/blocklists/update"),
        ("POST", "/threat-intel/cisa-kev/update"),
        ("POST", "/backups/"),  # trailing slash must not bypass
    ]:
        r = c.request(method, path)
        assert r.status_code == 403, (method, path)
        assert r.json() == {"detail": "This action is turned off in the public demo."}
        assert r.headers["x-frame-options"] == "DENY"


def test_demo_mode_does_not_restrict_the_appliance_itself(stub_app, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    local = TestClient(stub_app, client=LOOPBACK)
    assert local.get("/backups").status_code == 200
    assert local.patch("/settings").status_code == 200


def test_demo_mode_off_keeps_remote_visitors_locked_out(stub_app):
    assert _remote(stub_app).get("/devices").status_code == 401
