"""The frame every feature file stands in (backend/features, docs/ADDING_A_FEATURE.md)."""
from __future__ import annotations

import asyncio
import logging
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

import pytest
from dnslib import QTYPE, RCODE, DNSRecord
from fastapi import APIRouter
from fastapi.testclient import TestClient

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


def test_a_flood_of_addresses_forgets_the_oldest(patched_db):
    proxy = real_proxy()
    for number in range(4096):
        proxy._note_lookup(f"fd00::{number:x}")
        proxy.last_lookup[f"fd00::{number:x}"] = number
    proxy._note_lookup("192.168.1.9")
    assert len(proxy.last_lookup) <= 4096
    assert proxy.last_seen("fd00::0") is None and proxy.last_seen("fd00::fff") and proxy.last_seen("192.168.1.9")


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


def test_planting_leaves_nothing_behind(patched_db):
    """Runs after the tests above: the frame is the one that ships."""
    assert not any(name.endswith("_test") for name, _ in features.frame().modules)
    assert all(not getattr(hooks, place) or not any(n.endswith("_test") for n, _ in getattr(hooks, place))
               for place in hooks.PLACES)
