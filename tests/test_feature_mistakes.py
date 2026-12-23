"""What a feature file does wrong stays its own mistake (backend/features).

It writes half of something and stops, it answers with something else than was agreed, the
computer goes off in the middle of an update. The filter keeps working, the pages open, and
nothing of the half-done work stays.
"""
from __future__ import annotations

import logging
import subprocess
import sys
import textwrap
from datetime import datetime, time, timezone
from pathlib import Path

import pytest
from dnslib import RCODE
from fastapi.testclient import TestClient

from backend import family, features, maintenance
from backend.db import lifetime, models
from backend.db.not_kept import NOT_KEPT, reduce_row
from backend.dns import allowlist, categories, context
from backend.dns.decision import BLOCK, Decision, QueryContext
from backend.dns.hooks import DnsHooks
from backend.dns.snapshot import read_snapshot
from tests.helpers_features import NOON, ask, clock_at, make_home, new_app, plant, real_proxy
from tests.test_decision_trace import LISTS

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def conn(patched_db):
    with models.get_conn(patched_db) as open_conn:
        yield open_conn


@pytest.fixture
def home(conn):
    return make_home(conn)


def is_open(proxy, address, domain) -> bool:
    with clock_at(NOON):
        return ask(proxy, address, domain).header.rcode == RCODE.NOERROR


# --- on_upgrade: until it succeeded, it is still to be done -----------------------------

BENDS = dict(
    SCHEMA="CREATE TABLE IF NOT EXISTS bends_test (domain TEXT);",
    COLUMNS={"dns_allowlist": {"works_test": "TEXT"}},
)
ADDED = {"bends_test", "dns_allowlist.works_test"}


def moved(conn) -> list[str]:
    return [row[0] for row in conn.execute("SELECT domain FROM bends_test ORDER BY domain")]


def test_an_upgrade_that_fails_is_done_at_the_next_start(monkeypatch, conn):
    asked = []

    def on_upgrade(conn, added):
        asked.append(added)
        conn.execute("INSERT INTO bends_test VALUES ('moved.example')")
        if len(asked) < 3:
            raise RuntimeError("not today")

    plant(monkeypatch, conn, "bends_test", on_upgrade=on_upgrade, **BENDS)
    assert moved(conn) == [], "the half that was done is taken back"
    features.create_tables(conn)
    assert moved(conn) == []
    features.create_tables(conn)
    assert moved(conn) == ["moved.example"] and asked == [ADDED] * 3
    features.create_tables(conn)
    assert len(asked) == 3, "done: never asked again"


def test_an_upgrade_the_power_cut_ended_is_done_at_the_next_start(monkeypatch, conn, patched_db):
    program = textwrap.dedent(f"""
        import os, types
        from backend import features
        from backend.db import models

        def on_upgrade(conn, added):
            conn.execute("INSERT INTO bends_test VALUES ('half.example')")
            os._exit(9)

        module = types.ModuleType("bends_test")
        module.SCHEMA, module.COLUMNS, module.on_upgrade = {BENDS["SCHEMA"]!r}, {BENDS["COLUMNS"]!r}, on_upgrade
        features._frame = features.build([*features.frame().modules, ("bends_test", module)])
        with models.get_conn({str(patched_db)!r}) as conn:
            features.create_tables(conn)
    """)
    ended = subprocess.run([sys.executable, "-c", program], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert ended.returncode == 9, ended.stderr
    assert moved(conn) == []

    asked = []
    plant(monkeypatch, conn, "bends_test", on_upgrade=lambda conn, added: asked.append(added), **BENDS)
    assert asked == [ADDED]


def test_a_column_and_the_note_about_it_come_together(monkeypatch, conn):
    """A mistake in the second column: the first is not there either, so nothing is forgotten."""
    broken = {"dns_allowlist": {"one_test": "TEXT", "two_test": "TEXT UNIQUE"}}  # SQLite refuses it
    with pytest.raises(Exception, match="UNIQUE"):
        plant(monkeypatch, conn, "bends_test", COLUMNS=broken, on_upgrade=lambda *_: None)
    assert "one_test" not in {row[1] for row in conn.execute("PRAGMA table_info(dns_allowlist)")}
    assert conn.execute("SELECT COUNT(*) FROM feature_upgrades").fetchone()[0] == 0


# --- rules of devices that a feature leaves behind broken ---------------------------------

def set_all(key, value):
    def change(_conn, by_device):
        for policy in by_device.values():
            policy[key] = value
    return change


def without(key):
    def change(_conn, by_device):
        for policy in by_device.values():
            del policy[key]
    return change


def no_policy_at_all(_conn, by_device):
    for device in by_device:
        by_device[device] = None


def another_device(_conn, by_device):
    by_device[987] = dict(next(iter(by_device.values())))


def one_device_less(_conn, by_device):
    by_device.popitem()


def edits_a_list_and_stops(_conn, by_device):
    for policy in by_device.values():
        policy["blocked_domains"].append("everything.example")
        policy["blocked_domains"].remove("own.example")
        policy["internet_enabled"] = False
    raise RuntimeError("half way")


@pytest.mark.parametrize("change", [
    set_all("paused_until", datetime(2026, 3, 11, 23, tzinfo=timezone.utc)), set_all("paused_until", 5),
    set_all("paused_until", "tonight"), set_all("block_start", time(20, 0)), set_all("school_end", "25:00"),
    set_all("blocked_domains", None), set_all("allowed_domains", ("a.example",)), set_all("blocked_domains", [None]),
    set_all("internet_enabled", "no"), set_all("device_id", 987), without("blocked_domains"),
    no_policy_at_all, another_device, one_device_less, edits_a_list_and_stops,
])
def test_broken_rules_are_taken_back(conn, home, monkeypatch, caplog, change):
    for device in home.devices.values():
        models.set_device_policy(conn, device, internet_enabled=True, blocked_domains=["own.example"])
    stored = {device: models.stored_device_policy(conn, device) for device in home.devices.values()}
    plant(monkeypatch, conn, "first_test", DNS=DnsHooks(policies=change))
    after = []
    plant(monkeypatch, conn, "second_test", DNS=DnsHooks(policies=lambda _conn, by_device: after.append(by_device.copy())))
    caplog.clear()
    assert read_snapshot(conn).policies == stored == after[0], "the next feature starts from good rules"
    tablet = home.devices["tablet"]
    assert models.get_device_policy(conn, tablet) == stored[tablet]
    assert sum("first_test" in record.getMessage() for record in caplog.records) == 1

    proxy = real_proxy(monkeypatch, LISTS)
    phone = home.addresses["phone"]
    assert is_open(proxy, phone, "school.example")
    assert not is_open(proxy, phone, "danger.example") and not is_open(proxy, phone, "own.example")


def test_good_changes_pass(conn, home, monkeypatch):
    def change(_conn, by_device):
        for policy in by_device.values():
            policy.update(paused_until="2026-03-11T23:00:00+00:00", block_start="20:00", block_end="07:00:00", extra=1)
            policy["blocked_domains"].append("tonight.example")

    plant(monkeypatch, conn, "dinner_test", DNS=DnsHooks(policies=change))
    policy = read_snapshot(conn).policies[home.devices["tv"]]
    assert policy["extra"] == 1 and policy["blocked_domains"] == ["tonight.example"]


def test_when_the_decision_itself_fails_a_dangerous_website_stays_closed(conn, home, monkeypatch, caplog):
    def broken(_ctx):
        raise RuntimeError("a mistake")

    monkeypatch.setattr(context, "decide", broken)
    proxy = real_proxy(monkeypatch, LISTS)
    phone = home.addresses["phone"]
    for number in range(30):
        assert is_open(proxy, phone, f"school{number}.example")
        assert not is_open(proxy, phone, f"x{number}.danger.example")
    assert sum("decision failed" in record.getMessage() for record in caplog.records) == 1, "not one line for each lookup"
    kept = conn.execute("SELECT DISTINCT block_category FROM traffic_logs WHERE was_blocked = 1").fetchall()
    assert [row[0] for row in kept] == [categories.THREAT]


def test_what_load_and_policies_wrote_before_they_failed_is_not_kept(conn, home, monkeypatch, patched_db):
    def half(conn, *_):
        conn.execute("UPDATE devices SET is_authorized = 2")
        raise RuntimeError("half way")

    for place in ("load", "policies"):
        plant(monkeypatch, conn, "half_test", DNS=DnsHooks(**{place: half}))
        assert is_open(real_proxy(monkeypatch, LISTS), home.addresses["phone"], "school.example")
        with models.get_conn(patched_db) as other:
            assert {row[0] for row in other.execute("SELECT is_authorized FROM devices")} == {1}, place


# --- answers of another shape -----------------------------------------------------------

@pytest.mark.parametrize("parts", [
    {"live": lambda _conn: {"since": datetime.now(timezone.utc)}}, {"live": lambda _conn: {"set": {1}}},
    {"live": lambda _conn: {"score": float("nan")}}, {"live": lambda _conn: ["a list"]},
    {"person_extras": lambda _conn: [1, 2]}, {"person_extras": lambda _conn: {1: {"at": NOON}}},
    {"person_summary": lambda _conn, _person, summary: summary.update(at=NOON)},
    {"connections": lambda _conn: [None]}, {"connections": lambda _conn: [{"id": "half"}]}, {"connections": lambda _conn: 5},
    {"alert_actions": lambda _conn, alerts: alerts.clear()}, {"alert_actions": lambda _conn, alerts: alerts.append(None)},
    {"alert_actions": lambda _conn, alerts: [alert.update(at=NOON) for alert in alerts]},
])
def test_an_answer_of_another_shape_is_passed_over(conn, home, monkeypatch, caplog, auth_headers, parts):
    models.create_alert(conn, home.devices["tv"], "info", "Test", "")
    conn.commit()
    pages = ("/dashboard", "/people", f"/people/{home.people['Leo']}/summary", "/alerts", "/privacy/connections")

    def look():
        with clock_at(NOON), TestClient(new_app(), headers=auth_headers) as client:
            answers = [client.get(page) for page in pages]
            assert [answer.status_code for answer in answers] == [200] * len(pages)
            with client.websocket_connect("/ws") as live:
                live.receive_json()
            alerts = answers[0].json()["alerts"]
            return answers[0].json()["features"], *[answer.json() for answer in answers[1:3]], len(answers[4].json()), alerts

    before = look()
    plant(monkeypatch, conn, "odd_test", **parts)
    assert look() == before
    assert sum("odd_test" in record.getMessage() for record in caplog.records) == 1


def test_an_alert_or_summary_that_was_half_changed_is_put_back(conn, home, monkeypatch):
    def half_alert(_conn, alerts):
        alerts[0]["actions"].append("nonsense")
        alerts[0]["title"] = "changed"
        raise RuntimeError("half way")

    def half_summary(_conn, _person, summary):
        summary["devices"].clear()
        raise RuntimeError("half way")

    plant(monkeypatch, conn, "half_test", alert_actions=half_alert, person_summary=half_summary)
    alerts = [{"id": 1, "title": "Test", "actions": ["approve"]}]
    assert features.alert_actions(conn, alerts) == [{"id": 1, "title": "Test", "actions": ["approve"]}]
    assert features.person_summary(conn, home.people["Leo"], {"devices": [1]}) == {"devices": [1]}


@pytest.mark.parametrize("place, args", [
    ("before_cleanup", ()), ("on_alert", ({"id": 1},)), ("clear_person_effects", ([1],)), ("live", ()), ("connections", ()),
])
def test_what_a_function_wrote_before_it_failed_is_taken_back(conn, monkeypatch, place, args):
    models.set_settings(conn, {"kept_test": "yes"})

    def half(conn, *_):
        models.set_settings(conn, {"half_test": "yes"})
        raise RuntimeError("half way")

    plant(monkeypatch, conn, "half_test", **{place: half})
    getattr(features, place)(conn, *args)
    assert models.get_setting(conn, "half_test") is None and models.get_setting(conn, "kept_test") == "yes"


# --- the history -------------------------------------------------------------------------

def test_a_forgotten_device_is_counted_once_for_each_lookup(conn, home, monkeypatch):
    """The first try to store its line fails, because the device is gone. What was counted in
    that try, by us or by a feature, must go with it."""
    plant(monkeypatch, conn, "count_test", SCHEMA="CREATE TABLE IF NOT EXISTS count_test (id INTEGER PRIMARY KEY);",
          log_row=lambda conn, row: conn.execute("INSERT INTO count_test DEFAULT VALUES") and row)
    proxy = real_proxy(monkeypatch, LISTS)
    ask(proxy, home.addresses["tablet"], "one.example")  # the filter knows the household now
    conn.execute("DELETE FROM devices WHERE id = ?", (home.devices["tablet"],))
    conn.commit()
    ask(proxy, home.addresses["tablet"], "two.example")
    rows = conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0]
    assert conn.execute("SELECT COUNT(*) FROM count_test").fetchone()[0] == 2
    assert lifetime.totals(conn)["lookups"] == 2 and rows in (1, 2)


@pytest.mark.parametrize("log_row", [
    lambda _conn, _row: None,
    lambda _conn, row: {**row, "domain": "other.example", "threat_level": "none", "block_category": "none"},
    lambda _conn, _row: 1 / 0,
])
def test_a_dangerous_website_is_kept_by_name_whatever_a_feature_says(conn, home, monkeypatch, log_row):
    plant(monkeypatch, conn, "private_test", log_row=log_row)
    proxy = real_proxy(monkeypatch, LISTS)
    ask(proxy, home.addresses["phone"], "danger.example")
    ask(proxy, home.addresses["phone"], "school.example")
    assert "danger.example" in {row[0] for row in conn.execute("SELECT domain FROM traffic_logs")}
    assert "school.example" not in {row[0] for row in conn.execute("SELECT domain FROM traffic_logs")}
    alert, = conn.execute("SELECT title FROM alerts").fetchall()
    assert "danger.example" in alert[0]


def test_a_row_without_its_facts_still_says_what_was_dangerous():
    row = {"device_id": 1, "domain": "danger.example", "block_category": "malware", "was_blocked": 1,
           "threat_level": "high", "created_at": "2026-05-04T10:20:30+00:00"}
    assert reduce_row(row) == row
    harmless = reduce_row({**row, "domain": "school.example", "block_category": None, "threat_level": "none"})
    assert harmless["domain"] == NOT_KEPT and harmless["created_at"].startswith("2026-05-04T10:00")


def test_what_a_feature_counts_is_saved_with_the_row_or_not_at_all(conn, monkeypatch):
    def count(conn, row):
        conn.execute("INSERT INTO settings (key, value, updated_at) VALUES ('test_counted', 'yes', '')")
        return row

    plant(monkeypatch, conn, "count_test", log_row=count)
    conn.commit()
    models.log_traffic(conn, device_id=None, domain="school.example")
    stored, = conn.execute("SELECT domain FROM traffic_logs").fetchone()
    assert (stored, models.get_setting(conn, "test_counted")) == ("school.example", "yes")
    conn.rollback()  # the power went before the row was saved
    assert models.get_setting(conn, "test_counted") is None
    assert conn.execute("SELECT count(*) FROM traffic_logs").fetchone()[0] == 0


def test_a_website_that_is_not_kept_is_not_the_most_looked_up(conn, home, monkeypatch, auth_headers):
    plant(monkeypatch, conn, "private_test", log_row=lambda _conn, _row: 1 / 0)
    proxy = real_proxy(monkeypatch, LISTS)
    for _ in range(3):
        ask(proxy, home.addresses["phone"], "school.example")
    with TestClient(new_app(), headers=auth_headers) as client:
        for path in ("/traffic/summary", "/dashboard"):
            answer = client.get(path)
            assert answer.status_code == 200 and NOT_KEPT not in answer.text, path
        assert client.get("/traffic/summary").json()["lookups"] == 3, "it still counts"
        line = client.get(f"/devices/{home.devices['phone']}/traffic").json()[0]
        assert line["block_category"] == "not_kept", "what the page goes by to say 'Website not kept'"


# --- the danger list comes first, also before a feature that closes ----------------------

def test_a_family_hears_of_a_dangerous_website_also_while_most_websites_are_closed(conn, home, monkeypatch):
    closed = Decision(BLOCK, categories.POLICY, "homework", "homework", code="homework")
    plant(monkeypatch, conn, "homework_test", DNS=DnsHooks(before_lists=lambda _ctx: closed))
    proxy = real_proxy(monkeypatch, LISTS)
    phone = home.addresses["phone"]
    assert not is_open(proxy, phone, "school.example") and not is_open(proxy, phone, "danger.example")
    kinds = dict(conn.execute("SELECT domain, block_category FROM traffic_logs").fetchall())
    assert kinds == {"school.example": categories.POLICY, "danger.example": categories.THREAT}
    alert, = conn.execute("SELECT title FROM alerts").fetchall()
    assert "danger.example" in alert[0]


# --- until when a website is allowed ---------------------------------------------------------

@pytest.mark.parametrize("entries, minutes", [
    ([("household", None), ("device", 60)], None), ([("household", 60), ("device", None)], None),
    ([("household", 120), ("device", 60)], 120), ([("household", 60), ("device", 120)], 120),
])
def test_an_allowance_ends_when_the_last_one_ends(conn, home, monkeypatch, entries, minutes):
    phone = home.devices["phone"]
    for scope, long in entries:
        allowlist.add("doubleclick.net", scope, phone if scope == "device" else None, minutes=long)
    found = allowlist.lookup(QueryContext("doubleclick.net", device={"id": phone}, conn=conn))
    if minutes is None:
        assert found.until is None
    else:
        left = datetime.fromisoformat(found.until) - datetime.now(timezone.utc)
        assert minutes - 1 < left.total_seconds() / 60 <= minutes


# --- called at all ------------------------------------------------------------------------------

def test_the_functions_are_called_where_they_belong(conn, home, monkeypatch, auth_headers):
    called = []
    row = {key: "Test" for key in ("id", "name", "purpose", "data_sent")} | {"enabled": True}
    plant(monkeypatch, conn, "calls_test",
          before_cleanup=lambda _conn: called.append("before_cleanup"),
          clear_person_effects=lambda _conn, devices: called.append(devices),
          on_alert=lambda _conn, alert: called.append(alert["title"]),
          connections=lambda _conn: [row])
    models.create_alert(conn, None, "info", "Told", "")
    family.delete_person(conn, home.people["Leo"])
    conn.commit()
    maintenance.cleanup_database(conn)
    conn.commit()
    assert called == ["Told", [home.devices["tablet"]], "before_cleanup"]
    with TestClient(new_app(), headers=auth_headers) as client:
        assert row in client.get("/privacy/connections").json()["connections"]


def test_the_log_says_it_once_and_without_the_errors_words(conn, home, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)

    def wrong(_conn, by_device):
        for policy in by_device.values():
            policy["paused_until"] = "secret-name.example"

    plant(monkeypatch, conn, "wrong_test", DNS=DnsHooks(policies=wrong))
    for _ in range(3):
        read_snapshot(conn)
    assert "secret-name" not in caplog.text and caplog.text.count("wrong_test") == 1
