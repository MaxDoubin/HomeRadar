"""The frame every feature file stands in (backend/features, docs/ADDING_A_FEATURE.md)."""
from __future__ import annotations

import asyncio
import io
import logging
import sqlite3
import threading
import time
import types
import zipfile
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

import pytest
from dnslib import QTYPE, RCODE, DNSRecord
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.testclient import TestClient
from starlette.routing import BaseRoute, Match

from backend import config, family, features, jobs, maintenance, person_state, protection, security, services
from backend.db import init_db, models
from backend.db.not_kept import KIND, NOT_KEPT
from backend.dns import categories, home_names, hooks
from backend.dns.decision import BLOCK, Decision
from backend.dns.hooks import DnsHooks
from backend.dns.snapshot import read_snapshot
from backend.features import Table
from backend.insights import demo_household
from tests import test_trust_boundary_review as trust
from tests.helpers_features import EVENING, NOON, ask, clock_at, make_home, new_app, plant, real_proxy

HOME_DEVICE = ("192.168.1.77", 40000)
STRANGER = ("203.0.113.9", 40000)
SCHEMA_1X = Path(__file__).parent / "fixtures" / "schema_1x.sql"


@pytest.fixture
def conn(patched_db):
    with models.get_conn(patched_db) as open_conn:
        yield open_conn


@pytest.fixture
def home(conn):
    return make_home(conn)


# --- tables ------------------------------------------------------------------------

def _tables(path) -> set[str]:
    with closing(sqlite3.connect(path)) as db:
        return {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )}


@pytest.mark.parametrize("before", ["nothing", "1.x", "2.0"])
def test_every_table_is_declared_once(tmp_path, before):
    path = tmp_path / "family.db"
    if before == "1.x":
        with closing(sqlite3.connect(path)) as db:
            db.executescript(SCHEMA_1X.read_text(encoding="utf-8"))
    elif before == "2.0":
        init_db(str(path))
    init_db(str(path))
    assert _tables(path) == features.tables().keys()


def test_two_features_cannot_claim_the_same_table_or_address(monkeypatch, conn):
    with pytest.raises(ValueError, match="devices belongs to core"):
        plant(monkeypatch, None, "greedy_test", TABLES={"devices": Table("home")})
    with pytest.raises(ValueError, match="GET /devices has a role already"):
        plant(monkeypatch, None, "greedy_test", ROLES={"GET /devices": "public"})
    with pytest.raises(ValueError, match="unknown role"):
        plant(monkeypatch, None, "greedy_test", ROLES={"GET /test": "anybody"})


def test_a_feature_brings_its_tables_and_fills_them_once(monkeypatch, conn):
    seen = []
    parts = dict(
        SCHEMA="CREATE TABLE IF NOT EXISTS dinner_test (id INTEGER PRIMARY KEY, person_id INTEGER, note TEXT);",
        TABLES={"dinner_test": Table("rules", person="person_id")},
        on_upgrade=lambda _conn, added: seen.append(added),
    )
    plant(monkeypatch, conn, "dinner_test", **parts)
    assert seen == [{"dinner_test"}]
    parts["COLUMNS"] = {"dinner_test": {"until": "TEXT"}, "devices": {"dinner_note_test": "TEXT"}}
    plant(monkeypatch, conn, "dinner_test", **parts)
    assert seen[1:] == [{"dinner_test.until", "devices.dinner_note_test"}]
    features.create_tables(conn)
    assert len(seen) == 2, "nothing new: not asked again"

    found = make_home(conn)
    conn.execute("INSERT INTO dinner_test (person_id) VALUES (?), (?)", (found.people["Leo"], found.people["Sofia"]))
    family.delete_person(conn, found.people["Leo"])
    assert [row[0] for row in conn.execute("SELECT person_id FROM dinner_test")] == [found.people["Sofia"]]


# --- addresses -----------------------------------------------------------------------

def _router(*routes):
    router = APIRouter()
    for method, path in routes:
        router.add_api_route(path, lambda: {"said": "hello"}, methods=[method])
    return router


def raw(app, method: str, path: str, headers=None, client=HOME_DEVICE) -> tuple[int, str]:
    """(status, text) of a request exactly as a hostile program sends it: no client library
    tidies up the address first. The server decodes the path once, as uvicorn does."""
    sent = {"host": "testserver", **{name.lower(): value for name, value in (headers or {}).items()}}
    path, _, query = path.partition("?")
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "scheme": "http", "method": method,
        "path": unquote(path), "raw_path": path.encode(), "root_path": "", "query_string": query.encode(),
        "headers": [(name.encode(), value.encode()) for name, value in sent.items()],
        "client": client, "server": ("testserver", 80), "state": {},
    }
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    asyncio.run(app(scope, receive, send))
    body = b"".join(message.get("body", b"") for message in messages)
    return messages[0]["status"], body.decode()


def test_an_address_nobody_declared_is_refused_and_fails_the_trust_test(monkeypatch, conn, auth_headers):
    plant(monkeypatch, conn, "forgetful_test", ROUTERS=[_router(("GET", "/forgotten"), ("GET", "/forgotten/{id}"))])
    app = new_app()
    for who in (HOME_DEVICE, STRANGER):
        for path in ("/forgotten", "/forgotten/", "//forgotten", "/forgotten/7", "/forgotten%2F7", "/forgotten//7"):
            assert raw(app, "GET", path, client=who)[0] == 401, (who, path)
        assert raw(app, "GET", "/forgotten", auth_headers, who)[0] == 200
    assert trust.undeclared(app) == ["GET /forgotten", "GET /forgotten/{id}"]
    with pytest.raises(AssertionError):
        trust.test_every_address_says_who_may_use_it(app)


@pytest.mark.parametrize("role", ["viewer", "parent"])
def test_a_declared_address_can_not_be_reached_by_a_trick(monkeypatch, conn, role):
    plant(monkeypatch, conn, "trick_test", ROUTERS=[_router(("GET", "/tricks/{id}"), ("POST", "/tricks"))],
          ROLES={"GET /tricks/{id}": role, "POST /tricks": "parent"})
    app = new_app()
    assert raw(app, "GET", "/tricks/1", client=("127.0.0.1", 1), headers={"Host": "localhost"}) == (200, '{"said":"hello"}')
    for path in (
        "/tricks/1", "//tricks/1", "/tricks//1", "/tricks/1/", "/tricks/1.", "/tricks/1%00", "/%74ricks/1",
        "/tricks%2f1", "/tricks/%2e%2e/tricks/1", "/tricks/1;x=1", "/tricks/1%20", "/status/../tricks/1",
        "/my/../tricks/1", "/kiosk/../tricks/1", "/kiosk/%2e%2e/tricks/1", "/tricks/1?x=/status", "/./tricks/1",
        "/%2574ricks/1", "tricks/1", "/tricks/1#/status", "/TRICKS/1", "/tricks", "///tricks///1///", "/tricks/..%2f1",
    ):
        for method in ("GET", "HEAD", "OPTIONS", "POST", "PUT", "TRACE", "get", "BREW"):
            for headers in (
                {}, {"X-HTTP-Method-Override": "GET"}, {"X-Original-URL": "/status", "X-Rewrite-URL": "/status"},
                {"X-Forwarded-For": "127.0.0.1"}, {"Forwarded": "for=127.0.0.1"}, {"Origin": "http://localhost:8000"},
                {"X-HomeRadar-Local": "1"}, {"Host": "localhost"}, {"Host": "evil.example"},
            ):
                status, text = raw(app, method, path, headers)
                told = method == "OPTIONS" and status == 307  # "leave out the last slash": no answer either
                assert "hello" not in text and (status >= 400 or told), (method, path, headers, status)


def test_a_home_address_answers_the_home_until_its_limit(monkeypatch, conn, auth_headers):
    plant(monkeypatch, conn, "card_test", ROUTERS=[_router(("GET", "/card-test"), ("POST", "/card-test"))],
          ROLES={"GET /card-test": "home", "POST /card-test": "home"})
    app = new_app()
    with TestClient(app, client=HOME_DEVICE) as visitor:
        for refused, headers in (
            (401, {"X-Forwarded-For": "192.168.1.5"}), (401, {"Via": "1.1 proxy"}), (403, {"Origin": "https://evil.example"}),
        ):
            assert visitor.get("/card-test", headers=headers).status_code == refused
        assert visitor.post("/card-test", content="x=1", headers={"Content-Type": "text/plain"}).status_code == 415
        for _ in range(security.HOME_READS):
            assert visitor.get("/card-test").status_code == 200
        late = visitor.get("/card-test")
        assert late.status_code == 429 and 1 <= int(late.headers["Retry-After"]) <= security.HOME_READ_SECONDS
        for _ in range(security.HOME_WRITES):
            assert visitor.post("/card-test", json={}).status_code == 200
        assert visitor.post("/card-test", json={}).status_code == 429
        assert visitor.get("/card-test", headers=auth_headers).status_code == 200, "the key knows no limit"
    with TestClient(app, client=("192.168.1.78", 1)) as other:
        assert other.get("/card-test").status_code == 200, "each device has its own"
    for address in (STRANGER, ("8.8.8.8", 1), ("2001:db8::7", 1), ("::ffff:203.0.113.9", 1)):
        with TestClient(app, client=address) as outsider:
            assert outsider.get("/card-test").status_code == 401
            assert outsider.post("/card-test", json={}).status_code == 401
    assert "GET /card-test" in trust.unreserved(), "an address without the key has to be reserved by hand"


def test_a_foreign_website_cannot_use_up_what_our_own_page_may_ask(monkeypatch, conn):
    """An open tab on a phone lets the phone's browser ask here without end. It cannot send our
    header, because the browser asks first whether it may."""
    plant(monkeypatch, conn, "card_test", ROUTERS=[_router(("GET", "/card-test"))], ROLES={"GET /card-test": "home"})
    app = new_app()
    ours = {"Content-Type": "application/json"}
    with TestClient(app, client=HOME_DEVICE) as visitor:
        for _ in range(security.HOME_READS):
            assert visitor.get("/card-test").status_code == 200
        assert visitor.get("/card-test").status_code == 429
        assert visitor.get("/card-test", headers=ours).status_code == 200
    asked = raw(app, "OPTIONS", "/card-test", {
        "Origin": "https://evil.example", "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "content-type"})
    assert asked[0] >= 400, "no permission for the header"
    page = (Path(__file__).resolve().parent.parent / "frontend/src/api.js").read_text(encoding="utf-8")
    assert 'const headers = { "Content-Type": "application/json", ...options.headers };' in page, "ours sends it always"


# --- WebSockets ----------------------------------------------------------------------

def _with_socket(monkeypatch, conn, role=None):
    router = APIRouter(prefix="/live-test")

    @router.websocket("/{room}")
    async def live(websocket: WebSocket, room: str):
        await websocket.accept()
        await websocket.send_json({"secret": "of the family"})
        await websocket.close()

    plant(monkeypatch, conn, "live_test", ROUTERS=[router], ROLES={"WEBSOCKET /live-test/{room}": role} if role else {})
    return new_app()


def _hears(app, client, headers=None, path="/live-test/1", **more) -> bool:
    with TestClient(app, client=client, headers=headers or {}) as visitor:
        try:
            with visitor.websocket_connect(path, **more) as live:
                return live.receive_json() == {"secret": "of the family"}
        except WebSocketDisconnect as closed:
            assert closed.code == 4403
            return False


APPLIANCE = ("127.0.0.1", 40000)


@pytest.mark.parametrize("role", [None, "parent", "viewer"])
def test_a_websocket_of_a_feature_needs_the_key(monkeypatch, conn, auth_headers, role):
    app = _with_socket(monkeypatch, conn, role)
    assert trust.undeclared(app) == ([] if role else ["WEBSOCKET /live-test/{room}"]), "the trust test knows it"
    for who in (HOME_DEVICE, STRANGER):
        assert not _hears(app, who) and not _hears(app, who, {"X-HomeRadar-Token": "wrong-password"})
        assert _hears(app, who, auth_headers)
    token = auth_headers["X-HomeRadar-Token"]
    assert _hears(app, HOME_DEVICE, subprotocols=["homeradar", token]), "as a browser sends it"
    assert _hears(app, APPLIANCE) and not _hears(app, APPLIANCE, {"X-Forwarded-For": "192.168.1.5"})
    assert not _hears(app, APPLIANCE, {"X-HomeRadar-Token": "wrong-password"})
    for foreign in ({"Origin": "https://evil.example"}, {"Host": "evil.example"}):
        assert not _hears(app, APPLIANCE, foreign) and not _hears(app, HOME_DEVICE, {**auth_headers, **foreign})


def test_a_websocket_for_the_home_and_one_for_everybody(monkeypatch, conn):
    app = _with_socket(monkeypatch, conn, "home")
    assert "WEBSOCKET /live-test/{room}" in trust.unreserved(), "without the key: to be reserved by hand"
    assert _hears(app, HOME_DEVICE) and not _hears(app, STRANGER) and not _hears(app, HOME_DEVICE, {"Via": "1.1 proxy"})
    assert not _hears(app, HOME_DEVICE, {"Origin": "https://evil.example"})
    assert not all(_hears(app, HOME_DEVICE) for _ in range(security.HOME_READS)), "not without end"
    app = _with_socket(monkeypatch, conn, "public")
    assert _hears(app, STRANGER) and not _hears(app, STRANGER, {"Origin": "https://evil.example"})


def test_when_the_websockets_cannot_be_listed_all_are_closed(monkeypatch, conn, auth_headers):
    app = _with_socket(monkeypatch, conn, "public")

    def broken(_app):
        raise RuntimeError("no list")

    monkeypatch.setattr(security, "app_sockets", broken)
    assert not _hears(app, APPLIANCE, auth_headers)


# --- small print of the rules above ----------------------------------------------------

def test_a_kind_of_address_nobody_knows_is_not_taken_for_a_page(monkeypatch, conn, auth_headers):
    app = new_app()

    class Odd(BaseRoute):
        path, name = "/odd", "odd"

        def matches(self, scope):
            return Match.NONE, {}

    app.router.routes.append(Odd())
    with pytest.raises(TypeError, match="Odd"):
        security.app_routes(app)
    with TestClient(app, client=HOME_DEVICE) as visitor:
        assert visitor.get("/status").status_code == 401
        assert visitor.get("/status", headers=auth_headers).status_code == 200


def test_a_part_that_belongs_to_the_api_stays_closed_beneath(monkeypatch, conn, auth_headers):
    plant(monkeypatch, conn, "deep_test", ROUTERS=[_router(("GET", "/deep-test/{id}"), ("GET", "/cards-test/{id}"))],
          ROLES={"GET /deep-test/{id}": "parent", "GET /cards-test/{id}": "home"})
    app = new_app()
    assert raw(app, "GET", "/deep-test/1/and/more")[0] == 401
    assert raw(app, "GET", "/deep-test/1/and/more", auth_headers)[0] == 404
    assert raw(app, "GET", "/cards-test/1/and/more")[0] == 404, "beside an open address lie pages"


def test_a_home_device_may_come_by_either_kind_of_address(monkeypatch, conn):
    plant(monkeypatch, conn, "card_test", ROUTERS=[_router(("GET", "/card-test"))], ROLES={"GET /card-test": "home"})
    app = new_app()
    for address, status in (("::ffff:192.168.1.7", 200), ("fd00::7", 200), ("fe80::1%eth0", 200), ("::ffff:203.0.113.9", 401)):
        assert raw(app, "GET", "/card-test", client=(address, 1))[0] == status, address


def test_the_demo_allows_an_address_with_a_number_in_it(monkeypatch, conn):
    plant(monkeypatch, conn, "play_test", ROUTERS=[_router(("POST", "/play-test/{id}/act"), ("POST", "/play-test/{id}/end"))],
          ROLES=dict.fromkeys(("POST /play-test/{id}/act", "POST /play-test/{id}/end"), "parent"),
          DEMO_POSTS={"/play-test/{id}/act"})
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    with TestClient(new_app(), client=STRANGER) as visitor:
        assert visitor.post("/play-test/7/act", json={}).status_code == 200
        assert visitor.post("/play-test/7/end", json={}).status_code == 403


def test_only_an_address_that_says_so_leaves_the_rules_as_they_are(conn, monkeypatch, auth_headers):
    """Through the whole program: after an ordinary change the filter reads the rules again."""
    from backend import main

    asked = []
    monkeypatch.setattr(services, "dns_proxy", types.SimpleNamespace(
        invalidate_snapshot=lambda: asked.append(1), running=False, cache=types.SimpleNamespace(evict_domain=lambda _: None)))
    with_note = TestClient(main.app, headers=auth_headers)
    assert with_note.post("/people", json={"name": "Ana"}).status_code in (200, 201) and asked == [1]
    monkeypatch.setattr(features, "_frame", replace(features.frame(), no_policy_change=frozenset({"POST /people"})))
    assert with_note.post("/people", json={"name": "Eva"}).status_code in (200, 201) and asked == [1]


def test_when_the_table_cannot_be_made_everything_needs_the_key(monkeypatch, conn, auth_headers, caplog):
    app = new_app()

    def broken(_app):
        raise RuntimeError("no list")

    monkeypatch.setattr(security, "app_routes", broken)
    with TestClient(app, client=HOME_DEVICE) as visitor:
        for path in ("/status", "/", "/devices", "/index.html"):
            assert visitor.get(path).status_code == 401
        assert visitor.get("/devices", headers=auth_headers).status_code == 200
    assert sum("needs the key" in record.message for record in caplog.records) == 1


# --- the snapshot and the way of an answer ------------------------------------------

def test_the_device_seen_last_has_the_address(conn, home, monkeypatch):
    old = models.upsert_device(conn, "3C:06:30:00:00:51", "192.168.1.50", "old", "Example")
    new = models.upsert_device(conn, "3C:06:30:00:00:50", "192.168.1.51", "new", "Example")
    for first, second in ((old, new), (new, old)):
        conn.execute("UPDATE devices SET ip = '192.168.1.50', last_seen = '2026-03-01T00:00:00' WHERE id = ?", (first,))
        conn.execute("UPDATE devices SET ip = '192.168.1.50', last_seen = '2026-03-02T00:00:00' WHERE id = ?", (second,))
        assert {read_snapshot(conn).devices_by_ip["192.168.1.50"]["id"] for _ in range(5)} == {second}


class Counted(sqlite3.Connection):
    opened = 0
    asked = 0


@pytest.fixture
def counting(monkeypatch):
    """Counts the connections that are opened and the statements they run."""
    real = sqlite3.connect

    def connect(*args, **kwargs):
        Counted.opened += 1
        db = real(*args, **kwargs)
        db.set_trace_callback(lambda _sql: setattr(Counted, "asked", Counted.asked + 1))
        return db

    monkeypatch.setattr(sqlite3, "connect", connect)
    return Counted


def test_a_search_opens_no_connection(conn, home, monkeypatch, counting):
    conn.execute("INSERT INTO device_safesearch_overrides VALUES (?, 1, 'strict')", (home.devices["phone"],))
    conn.commit()
    monkeypatch.setattr(config, "DNS_SNAPSHOT_TTL_SECONDS", 60.0)
    proxy = real_proxy(monkeypatch)
    proxy.async_logs = True
    monkeypatch.setattr(proxy, "_record", lambda *_: None)
    ask(proxy, home.addresses["phone"], "school.example")  # the household is read here
    before = counting.opened
    for name in ("www.google.com", "www.youtube.com", "www.bing.com", "duckduckgo.com"):
        assert any(r.rtype == QTYPE.CNAME for r in ask(proxy, home.addresses["phone"], name).rr), name
    assert counting.opened == before


def test_the_snapshot_asks_as_much_for_5_devices_as_for_200(patched_db, counting):
    def cost(devices: int) -> int:
        with models.get_conn(patched_db) as conn:
            for number in range(devices):
                device = models.upsert_device(conn, f"3C:06:30:00:01:{number:02X}", f"10.0.0.{number + 1}", None, None)
                models.set_device_policy(conn, device, block_start="21:00", block_end="07:00")
            conn.commit()
            read_snapshot(conn)
            before = counting.asked
            assert len(read_snapshot(conn).devices) == devices
            return counting.asked - before

    assert cost(5) == cost(200) > 0


def test_a_feature_changes_the_rules_of_every_device_and_none_are_stored(conn, home, monkeypatch):
    def dinner(_conn, by_device):
        for policy in by_device.values():
            policy["internet_enabled"] = False

    plant(monkeypatch, conn, "dinner_test", DNS=DnsHooks(policies=dinner, load=lambda _conn: {"until": 7}))
    snapshot = read_snapshot(conn)
    assert snapshot.extras == {"dinner_test": {"until": 7}}
    assert not any(policy["internet_enabled"] for policy in snapshot.policies.values())
    assert snapshot.policies.keys() == set(home.devices.values()), "also devices without rules of their own"
    tv = home.devices["tv"]
    assert models.get_device_policy(conn, tv)["internet_enabled"] is False
    assert models.stored_device_policy(conn, tv)["internet_enabled"] is True


# --- names of our own, and who asked last ---------------------------------------------

@pytest.mark.parametrize("name, before", [
    ("alive.homeradar.home.arpa", "alive"), ("ALIVE.HomeRadar.Home.ARPA.", "alive"),
    ("abc123.check.homeradar.home.arpa", "abc123.check"), ("homeradar.home.arpa", ""),
    ("alive.homeradar.home.arpa.homeradar.home.arpa", ""),
    ("alive.homeradar.home.arpa.lan", ""), ("homeradar.home.arpa.attlocal.net", ""),
    ("xhomeradar.home.arpa.example", None), ("alive.xhomeradar.home.arpa", None), ("homeradar.home.arpax", None),
    ("home.arpa", None), ("homeradar.lan", None), ("school.example", None),
])
def test_which_names_are_ours(name, before):
    assert home_names.ours(name) == before


def test_our_own_names_leave_no_trace(patched_db, conn, home, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    seen, outside = [], []
    plant(monkeypatch, conn, "probe_test", DNS=DnsHooks(observe=lambda *said: seen.append(said)))
    models.set_device_policy(conn, home.devices["tablet"], internet_enabled=False)
    conn.commit()
    proxy = real_proxy(monkeypatch)
    forward = proxy._forward
    proxy._forward = lambda payload: outside.append(DNSRecord.parse(payload).q.qname) or forward(payload)
    tablet = home.addresses["tablet"]

    alive = ask(proxy, tablet, "Alive.HomeRadar.home.arpa")
    assert [str(record.rdata) for record in alive.rr] == ["127.0.0.1"], "answered although the tablet is paused"
    assert ask(proxy, tablet, "alive.homeradar.home.arpa", "AAAA").header.rcode == RCODE.NOERROR
    for name in ("tok3n.check.homeradar.home.arpa", "alive.homeradar.home.arpa.lan", "homeradar.home.arpa"):
        assert ask(proxy, tablet, name).header.rcode == RCODE.NXDOMAIN
    asked = seen[0]
    assert asked == (tablet, "tok3n.check.homeradar.home.arpa", None, Decision())
    assert home_names.check_token(home_names.ours(asked[1])) == "tok3n"
    assert not outside
    assert conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0] == 0
    assert "homeradar.home.arpa" not in caplog.text.lower()
    # Somebody else's name goes the ordinary way.
    ask(proxy, home.addresses["phone"], "xhomeradar.home.arpa.example")
    assert len(outside) == 1 and conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0] == 1


def test_help_is_never_shown_to_a_feature(conn, home, monkeypatch):
    seen = []
    plant(monkeypatch, conn, "watch_test", DNS=DnsHooks(observe=lambda _ip, domain, ctx, said: seen.append((domain, said.blocked))))
    proxy = real_proxy(monkeypatch)
    phone = home.addresses["phone"]
    ask(proxy, phone, "988lifeline.org")
    assert proxy.last_seen(phone) is None, "nor does the time of it stay anywhere"
    ask(proxy, phone, "school.example")
    ask(proxy, phone, "school.example")
    assert seen == [("school.example", False)] * 2


def test_the_last_lookup_counts_as_covered_although_nothing_is_written_down(conn, home, monkeypatch):
    plant(monkeypatch, conn, "silent_test", log_row=lambda _conn, _row: None)
    conn.execute("UPDATE devices SET first_seen = '2026-01-01T00:00:00+00:00'")
    conn.commit()
    proxy = real_proxy(monkeypatch)
    ask(proxy, home.addresses["tablet"], "school.example")
    assert datetime.now(timezone.utc) - proxy.last_seen(home.addresses["tablet"]) < timedelta(minutes=1)
    assert proxy.last_seen("192.168.1.250") is None and proxy.last_seen(None) is None
    found = {device["device_id"]: device["coverage"] for device in protection.compute_devices(conn, proxy=proxy)}
    assert found[home.devices["tablet"]] == "covered" and found[home.devices["phone"]] == "not_covered"
    assert conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0] == 0


def test_an_address_that_changed_hands_covers_only_who_used_it(conn, home, monkeypatch):
    """The phone asked, then the router gave its address to a tablet that never did."""
    conn.execute("UPDATE devices SET first_seen = '2026-01-01T00:00:00+00:00'")
    conn.commit()
    proxy = real_proxy(monkeypatch)
    plant(monkeypatch, conn, "silent_test", log_row=lambda _conn, _row: None)
    phone, tablet, address = home.devices["phone"], home.devices["tablet"], home.addresses["phone"]
    ask(proxy, address, "school.example")

    def covered():
        return {device["device_id"] for device in protection.compute_devices(conn, proxy=proxy) if device["coverage"] == "covered"}

    assert covered() == {phone}
    models.upsert_device(conn, "3C:06:30:00:00:02", address, "test-tablet", "Example")
    conn.commit()
    proxy.invalidate_snapshot()
    assert covered() == set()
    assert proxy.last_seen(address) and proxy.last_seen(address, phone) and proxy.last_seen(address, tablet) is None
    ask(proxy, address, "school.example")
    assert covered() == {tablet}


def test_a_new_device_that_is_held_covers_nobody(conn, home, monkeypatch):
    """Its address belonged to the phone until a moment ago."""
    proxy = real_proxy(monkeypatch)
    snapshot = read_snapshot(conn)
    held = replace(snapshot, held=frozenset({home.addresses["phone"]}))
    monkeypatch.setattr(proxy, "_household", lambda *_a, **_k: held, raising=False)
    monkeypatch.setattr(proxy, "_snapshot", held)
    ask(proxy, home.addresses["phone"], "alive.homeradar.home.arpa")
    assert proxy.last_seen(home.addresses["phone"]) and proxy.last_seen(home.addresses["phone"], home.devices["phone"]) is None


def test_a_flood_of_addresses_forgets_the_oldest(patched_db):
    proxy = real_proxy()
    for number in range(4096):
        proxy._note_lookup(f"fd00::{number:x}", None)
        proxy.last_lookup[f"fd00::{number:x}"] = (number, None)
    proxy._note_lookup("192.168.1.9", None)
    assert len(proxy.last_lookup) <= 4096
    assert proxy.last_seen("fd00::0") is None and proxy.last_seen("fd00::fff") and proxy.last_seen("192.168.1.9")


def test_a_flood_within_one_tick_of_the_clock_leaves_nobody_without_answers(conn, home, monkeypatch):
    """The clock of some computers stands still for 15 ms: a known phone and strangers' addresses
    then have the same time, and only the time may decide who is forgotten."""
    proxy, now = real_proxy(monkeypatch), [1_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    ask(proxy, home.addresses["phone"], "school.example")
    for number in range(4095):
        proxy._note_lookup(f"fd00::{number:x}", None)
    assert len(proxy.last_lookup) == 4096, "full, and nobody forgotten yet"
    now[0] += 0.015625
    with clock_at(NOON):
        for name in ("tv", "phone"):
            assert ask(proxy, home.addresses[name], "school.example").header.rcode == RCODE.NOERROR
            assert proxy.last_seen(home.addresses[name], home.devices[name])
    assert len(proxy.last_lookup) <= 4096


# --- one bad feature does not take the home down -----------------------------------------

def test_a_feature_that_always_fails_stops_nothing(patched_db, conn, home, monkeypatch, caplog, patched_backups, auth_headers):
    def broken(*_args, **_more):
        raise RuntimeError("secret-name.example is in this message")

    plant(monkeypatch, None, "broken_test",
          DNS=DnsHooks(**{place: broken for place in hooks.PLACES}),
          **{name: broken for name in features.HOOKS if name != "on_upgrade"})
    proxy = real_proxy(monkeypatch)
    ask(proxy, home.addresses["phone"], "school.example")
    ask(proxy, home.addresses["phone"], "school.example")
    assert len(proxy.last_lookup) == 1
    with TestClient(new_app()) as client:
        for path in ("/dashboard", "/people", f"/people/{home.people['Leo']}/summary", "/alerts", "/privacy/connections", "/devices"):
            assert client.get(path, headers=auth_headers).status_code == 200, path
        assert client.delete(f"/people/{home.people['Leo']}", headers=auth_headers).status_code == 200
    models.create_alert(conn, None, "info", "Test", "")
    conn.commit()
    maintenance.cleanup_database(conn)
    conn.commit()
    assert maintenance.create_backup().exists()
    demo_household.seed_household_activity(conn, seed=1)
    told = [record.message for record in caplog.records if "broken_test" in record.message]
    assert told and len(told) == len(set(told)), "each place is told once"
    assert "secret-name.example" not in caplog.text


def test_when_privacy_fails_the_website_is_not_kept(patched_db, conn, home, monkeypatch, caplog, app, auth_headers):
    caplog.set_level(logging.DEBUG)

    def broken(_conn, row):
        raise RuntimeError(f"cannot decide about {row['domain']}")

    plant(monkeypatch, conn, "private_test", log_row=broken)
    conn.execute("PRAGMA secure_delete = OFF")
    proxy = real_proxy(monkeypatch)
    for name in ("planted-name.example", "other.planted-name.example"):
        ask(proxy, home.addresses["tablet"], name)
    ask(proxy, home.addresses["tablet"], "dns.google")

    row = dict(conn.execute("SELECT * FROM traffic_logs ORDER BY id LIMIT 1").fetchone())
    assert row["domain"] == NOT_KEPT and row["device_id"] == home.devices["tablet"]
    assert (row["bytes_sent"], row["was_blocked"], row["threat_reason"]) == (0, 0, None)
    assert KIND in row.values() and row["created_at"][14:19] == "00:00"
    disk = b"".join(path.read_bytes() for path in Path(patched_db).parent.glob(f"{Path(patched_db).name}*"))
    assert NOT_KEPT.encode() in disk and b"planted-name" not in disk
    with TestClient(app) as client:
        for path in ("/dashboard", "/devices", "/alerts", "/timeline", "/insights/trackers", f"/devices/{home.devices['tablet']}"):
            assert "planted-name" not in client.get(path, headers=auth_headers).text, path
        with client.websocket_connect("/ws") as live:
            assert "planted-name" not in live.receive_text()
    assert "planted-name" not in caplog.text
    assert sum("stored without the website" in record.message for record in caplog.records) == 1


# --- what a feature adds to people and pages ------------------------------------------------

def test_a_feature_adds_to_people_alerts_and_the_live_page(client, conn, home, monkeypatch, auth_headers):
    leo = home.people["Leo"]
    plant(
        monkeypatch, conn, "dinner_test",
        person_extras=lambda _conn: {leo: {"minutes": 5}}, live=lambda _conn: {"running": True},
        person_summary=lambda _conn, _person, summary: summary.update(dinner=1),
        alert_actions=lambda _conn, alerts: [alert.update(dinner="yes") for alert in alerts] and None,
    )
    models.create_alert(conn, home.devices["tv"], "info", "Test", "")
    conn.commit()
    people = {person["name"]: person for person in client.get("/people", headers=auth_headers).json()}
    assert people["Leo"]["extras"] == {"dinner_test": {"minutes": 5}} and people["Mom"]["extras"] == {}
    assert client.get(f"/people/{leo}/summary", headers=auth_headers).json()["dinner"] == 1
    page = client.get("/dashboard", headers=auth_headers).json()
    assert page["features"] == {"dinner_test": {"running": True}} and page["alerts"][0]["dinner"] == "yes"


def _state(conn, home, name, now):
    conn.commit()
    state = person_state.internet_state(conn, services.dns_proxy, home.people[name], now)
    # What it says is what the filter does, now and right after ``until``.
    for moment, code in ((now, state["code"]), (state["until"] and datetime.fromisoformat(state["until"]), state["then"])):
        if moment is None or code in ("no_devices", "filter_off"):
            continue
        with clock_at(moment.astimezone(now.tzinfo)):
            open_now = [
                ask(services.dns_proxy, row["ip"], "any.example").header.rcode == RCODE.NOERROR
                for row in conn.execute("SELECT ip FROM devices WHERE person_id = ?", (home.people[name],))
            ]
        assert (code == "open") == all(open_now) and (code == "mixed") == (len(set(open_now)) > 1), state
    return state


def test_the_state_of_a_persons_internet_is_what_the_filter_does(conn, home, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    real_proxy(monkeypatch)
    leo, tablet = home.people["Leo"], home.devices["tablet"]

    def utc(moment):
        return moment.astimezone(timezone.utc).isoformat()

    bedtime = {"start": "20:30", "end": "07:00"}
    morning = NOON.replace(hour=7) + timedelta(days=1)
    assert _state(conn, home, "Mom", NOON) == {"code": "open", "vars": {}, "until": None, "then": None}
    assert _state(conn, home, "Leo", NOON) == {
        "code": "open", "vars": {}, "until": utc(NOON.replace(hour=20, minute=30)), "then": "bedtime"}
    assert _state(conn, home, "Leo", EVENING) == {
        "code": "bedtime", "vars": bedtime, "until": utc(morning), "then": "open"}

    # A pause that ends in the bedtime is not followed by internet.
    conn.execute("UPDATE device_policies SET paused_until = ? WHERE device_id = ?", (utc(EVENING), tablet))
    assert _state(conn, home, "Leo", NOON) == {
        "code": "paused", "vars": {}, "until": utc(EVENING), "then": "bedtime"}
    conn.execute("UPDATE device_policies SET internet_enabled = 0 WHERE device_id = ?", (tablet,))
    assert _state(conn, home, "Leo", NOON) == {"code": "paused", "vars": {}, "until": None, "then": None}
    conn.execute("UPDATE device_policies SET internet_enabled = 1, paused_until = NULL")

    family.assign_devices(conn, leo, [home.devices["tv"]])
    models.set_device_authorization(conn, home.devices["tv"], 2)
    mixed = _state(conn, home, "Leo", NOON)
    assert mixed["code"] == "mixed" and mixed["vars"] == {"on": 1, "off": 1}
    assert mixed["then"] == "bedtime", "then nobody has internet, and that is the reason that ends"
    assert _state(conn, home, "Leo", EVENING)["then"] == "mixed"
    models.set_device_authorization(conn, tablet, 2)
    assert _state(conn, home, "Leo", NOON)["code"] == "blocked"

    models.set_settings(conn, {"quarantine_mode": "block"})
    phone = home.devices["phone"]
    conn.execute("INSERT INTO device_quarantine (device_id, quarantined, quarantined_at) VALUES (?, 1, '2026-03-01')", (phone,))
    assert _state(conn, home, "Mom", NOON)["code"] == "waiting"

    family.unassign_devices(conn, [home.devices["laptop"]])
    assert _state(conn, home, "Sofia", NOON)["code"] == "no_devices"
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    assert _state(conn, home, "Leo", NOON)["code"] == "filter_off"


def test_a_features_own_reason_is_the_code_and_ends_when_it_says(conn, home, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    real_proxy(monkeypatch)
    ends = NOON + timedelta(minutes=30)

    def dinner(ctx):
        if ctx.now < ends:
            return Decision(BLOCK, categories.POLICY, "dinner", "dinner", code="dinner",
                            vars={"until": ends.astimezone(timezone.utc).isoformat()})
        return None

    plant(monkeypatch, conn, "dinner_test", DNS=DnsHooks(before_pause=dinner))
    assert _state(conn, home, "Leo", NOON) == {
        "code": "dinner", "vars": {}, "until": ends.astimezone(timezone.utc).isoformat(), "then": "open"}


# --- the demo and the jobs --------------------------------------------------------------------

def test_the_simulated_home_is_handed_out_at_any_time(conn, monkeypatch):
    homes = []
    plant(monkeypatch, conn, "dinner_test", seed_demo=lambda _conn, home: homes.append(home))
    demo_household.seed_household_activity(conn, seed=1)
    seeded, = homes
    assert set(seeded.people) == {"Mom", "Leo", "Sofia"}
    assert set(seeded.devices) == {"tv", "tablet", "phone", "laptop", "router"}
    later = demo_household.demo_home(conn)
    assert (later.people, later.devices) == (seeded.people, seeded.devices) and later.now >= seeded.now
    models.forget_device(conn, later.devices["tv"])
    assert "tv" not in demo_household.demo_home(conn).devices


def test_a_job_runs_saves_and_survives_its_own_failure(patched_db, monkeypatch, caplog):
    ran, failed = threading.Event(), threading.Event()

    def work(conn):
        models.set_settings(conn, {"job_test": "done"})
        ran.set()

    def fail(_conn):
        failed.set()
        raise RuntimeError("about secret-name.example")

    never = jobs.Job("never_test", every=3600, run=lambda _conn: pytest.fail("not in a real home"), first_delay=0,
                     enabled=jobs.demo_only)
    jobs.start([jobs.Job("work_test", 3600, work, first_delay=0), jobs.Job("fail_test", 3600, fail, first_delay=0), never])
    try:
        assert ran.wait(5) and failed.wait(5)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not (jobs.loop_status.get("fail_test") and jobs.loop_status.get("work_test")):
            time.sleep(0.02)
    finally:
        jobs.stop()
    with models.get_conn(patched_db) as conn:
        assert models.get_setting(conn, "job_test") == "done"
    assert jobs.loop_status["work_test"]["last_error"] is None
    assert jobs.loop_status["fail_test"]["last_error"].startswith("RuntimeError")
    assert "secret-name.example" not in caplog.text
    assert "secret-name.example" not in jobs.loop_status["fail_test"]["last_error"]


def test_a_job_never_runs_beside_itself_until_it_is_given_up(patched_db):
    started, let_go = [], threading.Event()

    def hang(_conn):
        started.append(1)
        let_go.wait(10)

    jobs.start([jobs.Job("hang_test", 1, hang, first_delay=0)])
    try:
        time.sleep(2.6)
        assert started == [1], "its next turn came twice while it was at work"
        assert jobs.restart("hang_test") is True and jobs.restart("nobody_test") is False
        deadline = time.monotonic() + 5
        while len(started) < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert started == [1, 1]
    finally:
        let_go.set()
        jobs.stop()
    assert jobs.restart("hang_test") is False, "nothing runs any more"


# --- keys never leave the home --------------------------------------------------------------

def test_a_table_of_keys_is_in_no_copy(conn, home, monkeypatch, patched_backups, auth_headers):
    plant(monkeypatch, conn, "door_test",
          SCHEMA="CREATE TABLE IF NOT EXISTS door_test (id INTEGER PRIMARY KEY, secret TEXT);"
                 "CREATE INDEX IF NOT EXISTS door_test_secret ON door_test (secret);",
          TABLES={"door_test": Table("keys")})
    conn.executemany("INSERT INTO door_test (secret) VALUES (?)", [(f"planted-secret-{n}",) for n in range(300)])
    conn.commit()
    path = maintenance.create_backup()
    assert b"planted-secret" not in path.read_bytes()
    with TestClient(new_app(), headers=auth_headers) as client:
        for export in ("/privacy/export", "/privacy/export?format=csv"):
            answer = client.get(export)
            assert answer.status_code == 200 and b"planted-secret" not in _unpacked(answer.content), export
    # A copy that has the table is not a clean one.
    with closing(sqlite3.connect(path)) as copy:
        assert maintenance._is_clean_copy(copy)
    with closing(sqlite3.connect(path)) as copy:
        copy.execute("CREATE TABLE IF NOT EXISTS door_test (id INTEGER PRIMARY KEY, secret TEXT)")
        copy.execute("INSERT INTO door_test (secret) VALUES ('left behind')")
        assert not maintenance._is_clean_copy(copy)


def _unpacked(content: bytes) -> bytes:
    if not zipfile.is_zipfile(io.BytesIO(content)):
        return content
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return b"".join(archive.read(name) for name in archive.namelist())


def test_what_is_edited_is_what_was_saved(conn, home, monkeypatch, auth_headers):
    """The page of a device saves back what it was given: a change for tonight would stay."""
    def tonight(_conn, by_device):
        for policy in by_device.values():
            policy["blocked_domains"].append("tonight.example")

    plant(monkeypatch, conn, "dinner_test", DNS=DnsHooks(policies=tonight))
    tablet = home.devices["tablet"]
    assert "tonight.example" in models.get_device_policy(conn, tablet)["blocked_domains"]
    with TestClient(new_app(), headers=auth_headers) as client:
        assert client.get(f"/devices/{tablet}/policy").json()["blocked_domains"] == []


def test_planting_leaves_nothing_behind(patched_db):
    """Runs after the tests above: the frame is the one that ships."""
    assert not any(name.endswith("_test") for name, _ in features.frame().modules)
    assert all(not getattr(hooks, place) or not any(n.endswith("_test") for n, _ in getattr(hooks, place))
               for place in hooks.PLACES)
