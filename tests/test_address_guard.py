"""The address check: reading real `ip` output, telling a move from a hiccup, and one alert only.

The files in tests/data/ip/ are what `ip -j -d -4 addr show` and `ip -j -4 route show default`
printed (iproute2 6.1) in throwaway network namespaces set up as each file's "about" line says.
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import backend.main as main
from backend import config, protection
from backend.db import models
from backend.monitor import address_guard as ag

DATA = Path(__file__).parent / "data" / "ip"
REAL_IP_JSON = ag._ip_json  # conftest replaces it for every test
T0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
OLD, NEW = "192.168.1.50", "192.168.1.73"
MAC, WIFI_MAC = "B8:27:EB:12:34:56", "DC:A6:32:AA:BB:CC"


def recorded(name: str) -> tuple[list, list]:
    data = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
    return data["addr"], data["route"]


def read(name: str, *prefer: str, container: bool = False) -> ag.Reading:
    return ag.reading_from_ip(*recorded(name), prefer, container=container)


def at(address: str | None, mac: str | None = MAC, temporary: bool = True) -> ag.Reading:
    if address is None:
        return ag.Reading("no_network")
    return ag.Reading("ok", address, mac, "eth0", temporary, "192.168.1.1", 24)


@pytest.fixture(autouse=True)
def _filter_on(monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(config, "DNS_HOST", "0.0.0.0")


@pytest.fixture
def conn(db_path):
    with models.get_conn(db_path) as c:
        yield c


class Home:
    """Drives the health loop one reading per minute."""

    def __init__(self, conn):
        self.conn, self.minute = conn, 0

    @property
    def now(self):
        return T0 + timedelta(minutes=self.minute)

    def pass_with(self, *readings: ag.Reading):
        announced = None
        for reading in readings:
            announced = ag.check(self.conn, self.now, reading)
            self.minute += 1
        return announced

    def state(self) -> str:
        return ag.describe(self.conn, self.now)["state"]

    def alerts(self, open_only=False):
        where = " AND is_resolved = 0" if open_only else ""
        return self.conn.execute(f"SELECT * FROM alerts WHERE alert_key = 'address-moved'{where} ORDER BY id").fetchall()


@pytest.fixture
def home(conn):
    """A home whose self-test passed at 192.168.1.50."""
    home = Home(conn)
    home.pass_with(at(OLD))
    ag.note_self_test_passed(conn, home.now)
    return home


# ---- reading recorded `ip` output -----------------------------------------------------

def test_a_fixed_address_is_not_temporary():
    r = read("static")
    assert (r.status, r.address, r.mac, r.temporary, r.router, r.prefix) == ("ok", OLD, MAC, False, "192.168.1.1", 24)


def test_an_address_from_the_router_is_temporary():
    r = read("dhcp")
    assert (r.address, r.mac, r.temporary) == (NEW, MAC, True)


def test_old_dhcp_clients_that_hide_the_lease_are_still_recognised_by_their_route():
    links, routes = recorded("static")
    routes[0]["protocol"] = "dhcp"
    assert ag.reading_from_ip(links, routes).temporary is True


def test_cable_and_wifi_use_the_default_route_unless_the_known_address_is_still_held():
    assert read("cable_and_wifi").address == NEW
    kept = read("cable_and_wifi", OLD)
    assert (kept.address, kept.mac, kept.interface) == (OLD, WIFI_MAC, "wlan0")
    assert read("cable_and_wifi", "192.168.1.99").address == NEW


def test_an_address_left_on_an_unplugged_cable_does_not_count():
    assert read("unplugged_cable", OLD).address == NEW


def test_a_vpn_is_never_taken_for_the_home_address():
    for prefer in ((), (OLD,), ("10.8.0.2",)):
        assert read("vpn", *prefer).address == OLD


@pytest.mark.parametrize("name", ["no_network", "self_assigned"])
def test_no_usable_address_is_no_network(name):
    assert read(name, OLD).status == "no_network"


def test_docker_bridge_mode_hides_the_address_but_a_place_on_the_network_does_not():
    assert read("docker_bridge", container=True) == ag.Reading("hidden")
    assert read("docker_macvlan", container=True).address == "192.168.1.60"
    assert read("dhcp", container=True).address == NEW  # host networking


@pytest.mark.parametrize("links, routes", [
    ([], []), ([{}, None, "x", {"ifname": "eth0"}], [None, {"dst": "default"}]),
    ([{"ifname": "eth0", "flags": ["UP", "LOWER_UP"], "addr_info": [{"family": "inet", "local": "nonsense"}]}],
     [{"dst": "default", "dev": "eth0"}]),
])
def test_odd_output_is_no_network_and_never_an_error(links, routes):
    assert ag.reading_from_ip(links, routes).status == "no_network"


def test_ip_is_run_with_fixed_arguments_no_shell_and_a_timeout(monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        assert kwargs["timeout"] <= 5 and not kwargs.get("shell")
        links, routes = recorded("dhcp")
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(links if "addr" in argv else routes))

    monkeypatch.setattr(ag.sys, "platform", "linux")
    monkeypatch.setattr(ag, "_ip_json", REAL_IP_JSON)
    monkeypatch.setattr(ag.subprocess, "run", fake_run)
    assert ag.read_network(["$(reboot)"]).address == NEW
    assert calls == [["ip", "-j", "-d", "-4", "addr", "show"], ["ip", "-j", "-4", "route", "show", "default"]]


@pytest.mark.parametrize("failure", [
    FileNotFoundError("ip"), subprocess.TimeoutExpired("ip", 3),
    subprocess.CompletedProcess([], 1, stdout=""), subprocess.CompletedProcess([], 0, stdout="not json"),
])
def test_without_a_working_ip_command_the_plain_lookup_is_used(monkeypatch, failure):
    def fake_run(*args, **kwargs):
        if isinstance(failure, Exception):
            raise failure
        return failure

    monkeypatch.setattr(ag.sys, "platform", "linux")
    monkeypatch.setattr(ag, "_ip_json", REAL_IP_JSON)
    monkeypatch.setattr(ag.subprocess, "run", fake_run)
    monkeypatch.setattr(protection, "lan_ipv4", lambda: OLD)
    r = ag.read_network()
    assert (r.status, r.address, r.mac, r.temporary) == ("ok", OLD, None, None)


def test_mac_and_windows_never_run_ip_and_a_vpn_there_does_not_look_like_a_move(monkeypatch):
    monkeypatch.setattr(ag.sys, "platform", "darwin")
    monkeypatch.setattr(ag, "_ip_json", REAL_IP_JSON)
    monkeypatch.setattr(ag.subprocess, "run", lambda *a, **k: pytest.fail("ip must not run here"))
    monkeypatch.setattr(protection, "lan_ipv4", lambda: "10.8.0.2")  # the VPN answers the route lookup
    monkeypatch.setattr(ag, "_is_ours", lambda address: address == OLD)
    assert ag.read_network([OLD]).address == OLD
    monkeypatch.setattr(ag, "_is_ours", lambda address: False)
    assert ag.read_network([OLD]).address == "10.8.0.2"


def test_holding_an_address_is_checked_on_this_computer():
    assert ag._is_ours("127.0.0.1") is True
    assert ag._is_ours("192.0.2.77") is False


# ---- state changes ----------------------------------------------------------------------

def test_states_of_a_calm_home(home):
    assert home.state() == "may_change"
    home.pass_with(at(OLD, temporary=False))
    assert home.state() == "steady"
    home.pass_with(at(None))
    assert home.state() == "no_network"
    home.pass_with(ag.Reading("hidden"))
    assert home.state() == "unknown" and ag.describe(home.conn)["reason"] == "container"
    assert home.alerts() == []


def test_two_matching_readings_make_one_critical_alert_with_the_fix(home):
    home.pass_with(at(NEW))
    assert home.alerts() == [] and home.state() != "moved"
    home.pass_with(at(NEW))
    assert home.state() == "moved"
    home.pass_with(*[at(NEW)] * 5)
    (alert,) = home.alerts()
    assert alert["severity"] == "critical" and alert["is_resolved"] == 0
    assert f"at {OLD} and is now at {NEW}" in alert["description"]
    assert f"find the DNS server {OLD} and change it to {NEW}" in alert["description"]
    assert "different network" not in alert["description"] and "different connection" not in alert["description"]


def test_the_grade_does_not_call_it_a_threat(home):
    from backend.monitor.household_grade import is_threat_alert

    home.pass_with(at(NEW), at(NEW))
    assert is_threat_alert(dict(home.alerts()[0])) is False


def test_going_back_resolves_the_alert_by_itself(home):
    home.pass_with(at(NEW), at(NEW))
    assert len(home.alerts(open_only=True)) == 1
    home.pass_with(at(OLD))
    assert home.alerts(open_only=True) == [] and home.state() == "may_change"


def test_confirming_accepts_the_new_address(home, monkeypatch):
    home.pass_with(at(NEW), at(NEW))
    monkeypatch.setattr(ag, "read_network", lambda prefer=(): at(NEW))
    ag.confirm(home.conn, NEW, home.now)
    assert home.alerts(open_only=True) == []
    assert ag.describe(home.conn)["expected"] == NEW and home.state() == "may_change"
    home.pass_with(at(NEW), at(NEW))
    assert len(home.alerts()) == 1
    home.pass_with(at(OLD), at(OLD))  # now the old one is the wrong one
    assert len(home.alerts(open_only=True)) == 1


def test_moving_again_before_the_fix_updates_the_same_alert(home):
    home.pass_with(at(NEW), at(NEW), at("192.168.1.90"), at("192.168.1.90"))
    (alert,) = home.alerts()
    assert "change it to 192.168.1.90" in alert["description"] and NEW not in alert["description"]


def test_an_alert_the_family_closed_does_not_come_back_for_the_same_move(home):
    home.pass_with(at(NEW), at(NEW))
    models.resolve_alert(home.conn, home.alerts()[0]["id"])
    home.pass_with(*[at(NEW)] * 5)
    assert len(home.alerts()) == 1 and home.state() == "moved"


@pytest.mark.parametrize("readings", [
    [at(NEW), at(OLD), at(NEW), at(OLD)],  # flapping between two addresses
    [at(None)] * 10 + [at(OLD)],  # router restarting, or a night asleep
    [at(NEW), at(None), at(NEW), at(OLD)],  # one odd reading on each side of a gap
    [ag.Reading("hidden")] * 3,
])
def test_hiccups_never_raise_an_alert(home, readings):
    home.pass_with(*readings)
    assert home.alerts() == []


@pytest.mark.parametrize("name", ["cable_and_wifi", "vpn"])
def test_a_cable_next_to_wifi_or_a_vpn_never_raises_an_alert(home, name):
    prefer = ag._preferred(ag._load(home.conn))
    home.pass_with(*[read(name, *prefer)] * 4)
    assert home.alerts() == [] and home.state() == "may_change"


def test_switching_from_wifi_to_cable_alone_says_going_back_works_too(home):
    home.pass_with(at(NEW, WIFI_MAC), at(NEW, WIFI_MAC))
    assert "different connection than before" in home.alerts()[0]["description"]
    assert ag.describe(home.conn)["other_connection"] is True


def test_another_network_says_to_change_nothing_when_away(home):
    home.pass_with(at("10.0.0.9"), at("10.0.0.9"))
    assert "away from home or using a VPN" in home.alerts()[0]["description"]
    assert ag.describe(home.conn)["other_network"] is True


def test_the_self_test_does_not_settle_a_move(home):
    """It runs inside this computer, so it passes even while the router points nowhere."""
    home.pass_with(at(NEW), at(NEW))
    ag.note_self_test_passed(home.conn, home.now)
    assert ag.describe(home.conn)["expected"] == OLD and home.state() == "moved"


def test_a_self_test_before_the_first_check_still_needs_two_readings(conn, monkeypatch):
    monkeypatch.setattr(ag, "read_network", lambda prefer=(): at(OLD))
    ag.note_self_test_passed(conn, T0)
    home = Home(conn)
    home.pass_with(at(NEW))
    assert home.alerts() == []


def test_nothing_is_remembered_or_alerted_until_the_home_uses_it(conn, monkeypatch):
    home = Home(conn)
    home.pass_with(at(OLD), at(OLD), at(NEW), at(NEW))
    assert home.alerts() == [] and ag.describe(conn)["expected"] is None
    monkeypatch.setattr(config, "DNS_HOST", "127.0.0.1")  # only this computer can ask
    ag.note_self_test_passed(conn, home.now)
    assert ag.describe(conn)["expected"] is None


def test_a_home_already_using_it_is_guarded_without_a_new_self_test(conn):
    home = Home(conn)
    device = models.upsert_device(conn, "AA:00:00:00:00:01", "192.168.1.20", "phone", "V")
    own = models.upsert_device(conn, MAC, OLD, "appliance", "V")

    def lookup(device_id):
        conn.execute("INSERT INTO traffic_logs (device_id, domain, created_at) VALUES (?, 'a.com', ?)",
                     (device_id, home.now.isoformat()))

    lookup(own)
    home.pass_with(at(OLD))
    assert ag.describe(conn)["expected"] is None  # its own lookups prove nothing
    lookup(device)
    home.pass_with(at(OLD))
    assert ag.describe(conn)["expected"] == OLD


def test_no_alert_while_filtering_is_switched_off(home, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    home.pass_with(*[at(NEW)] * 3)
    assert home.alerts() == []


def test_a_reservation_makes_it_steady_until_the_router_breaks_it(home, monkeypatch):
    monkeypatch.setattr(ag, "read_network", lambda prefer=(): at(OLD))
    ag.set_reserved(home.conn, True, OLD)
    assert home.state() == "steady"
    ag.set_reserved(home.conn, False)
    assert home.state() == "may_change"
    ag.set_reserved(home.conn, True)
    home.pass_with(at(NEW), at(NEW), at(OLD))
    assert home.state() == "may_change"  # it moved anyway, so the tick is gone


def test_a_home_that_keeps_losing_the_address_is_told_so_for_a_while(home):
    home.pass_with(at(NEW), at(NEW))
    assert ag.describe(home.conn, home.now)["keeps_changing"] is False
    home.pass_with(at(OLD), at(NEW), at(NEW))
    assert ag.describe(home.conn, home.now)["keeps_changing"] is True
    assert ag.describe(home.conn, home.now + timedelta(days=120))["keeps_changing"] is False


def test_unchanged_readings_write_nothing(home):
    home.pass_with(at(OLD))
    before = home.conn.execute("SELECT updated_at FROM settings WHERE key = ?", (ag.STATE_KEY,)).fetchone()[0]
    home.pass_with(at(OLD), at(OLD))
    assert home.conn.execute("SELECT updated_at FROM settings WHERE key = ?", (ag.STATE_KEY,)).fetchone()[0] == before


@pytest.mark.parametrize("stored", ["not json", "[]", "7"])
def test_a_damaged_memory_starts_over(conn, stored):
    models.set_settings(conn, {ag.STATE_KEY: stored})
    assert ag.check(conn, T0, at(OLD)) == OLD


def test_demo_mode_never_looks_at_the_machine_or_alerts(conn, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    monkeypatch.setattr(ag, "_ip_json", lambda *a: pytest.fail("demo mode read the real network"))
    assert ag.check(conn) is None and ag.check(conn, reading=at(NEW)) is None
    ag.note_self_test_passed(conn)
    block = ag.describe(conn)
    assert block["simulated"] is True and block["address"] == ag.DEMO_ADDRESS and block["expected"] is None
    assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0


# ---- IPv6 name servers ----------------------------------------------------------------------

def test_ipv6_name_servers_are_found_and_our_own_is_not_counted(tmp_path, monkeypatch):
    path = tmp_path / "resolv.conf"
    path.write_text("# x\nnameserver 192.168.1.1\nnameserver ::1\nnameserver fe80::1%eth0\n"
                    "nameserver 2001:db8::53\nnameserver 2001:db8::53\nnameserver 2001:db8::99\nnameserver bad:\nnameserver\n")
    monkeypatch.setattr(ag, "_RESOLVER_FILES", (str(tmp_path / "missing"), str(path)))
    monkeypatch.setattr(ag, "_is_ours", lambda address: address == "2001:db8::99")
    assert ag.ipv6_name_servers() == ["fe80::1", "2001:db8::53"]


# ---- through the API ----------------------------------------------------------------------

def _loop(patched_db, reading, times=1, start=None):
    start = start or datetime.now(timezone.utc)
    with models.get_conn(patched_db) as conn:
        for index in range(times):
            ag.check(conn, start + timedelta(seconds=index), reading)


@pytest.fixture
def network(monkeypatch):
    """What this computer's address is, for the API and the health loop alike."""
    box = {"reading": at(OLD)}
    monkeypatch.setattr(ag, "read_network", lambda prefer=(): box["reading"])
    return box


def _device(db, mac, ip, asked_at):
    with models.get_conn(db) as conn:
        device_id = models.upsert_device(conn, mac, ip, mac, "V")
        conn.execute("UPDATE devices SET first_seen = ? WHERE id = ?", ((T0 - timedelta(days=30)).isoformat(), device_id))
        conn.execute("INSERT INTO traffic_logs (device_id, domain, created_at) VALUES (?, 'a.com', ?)",
                     (device_id, asked_at.isoformat()))


def test_status_says_protection_is_not_working_after_a_move(client, auth_headers, patched_db, network, monkeypatch):
    from backend import services

    monkeypatch.setattr(services, "dns_proxy", type("P", (), {"failure": None})())
    now = datetime.now(timezone.utc)
    _device(patched_db, "AA:00:00:00:00:01", "192.168.1.20", now - timedelta(minutes=9))
    _loop(patched_db, at(OLD))  # a device is asking, so the address is remembered
    body = client.get("/protection/status").json()
    assert body["level"] == "protected" and body["address"]["state"] == "may_change"

    network["reading"] = at(NEW)
    _loop(patched_db, at(NEW), 2, start=now - timedelta(minutes=5))
    ag.forget_reading()
    body = client.get("/protection/status").json()
    assert body["level"] == "unprotected" and body["protected_devices"] == 0
    assert OLD in body["headline"] and NEW in body["headline"]
    assert body["address"]["state"] == "moved" and body["lan_ip"] == NEW

    # One device already asks the new address: partly working, still not "protected".
    _device(patched_db, "AA:00:00:00:00:01", "192.168.1.20", now)
    body = client.get("/protection/status").json()
    assert body["level"] == "partial" and body["protected_devices"] == 1

    setup = client.get("/protection/setup").json()
    assert setup["recommended_dns"] == NEW and setup["address"]["state"] == "moved"

    assert client.post("/protection/address/confirm", json={"address": NEW}).status_code == 401
    assert client.post("/protection/address/confirm", json={"address": OLD}, headers=auth_headers).status_code == 409
    done = client.post("/protection/address/confirm", json={"address": NEW}, headers=auth_headers)
    assert done.status_code == 200 and done.json()["state"] == "may_change"
    assert client.get("/protection/status").json()["level"] == "protected"
    assert client.get("/alerts?unresolved_only=true").json() == []
    details = [e["title"] + str(e.get("detail") or "") for e in client.get("/timeline").json()["items"]]
    assert any(f"address was confirmed as {NEW}" in d for d in details)


@pytest.mark.parametrize("body", [{"address": "x"}, {"address": "1" * 40}, {"address": 7}])
def test_confirm_refuses_nonsense(client, auth_headers, network, body):
    assert client.post("/protection/address/confirm", json=body, headers=auth_headers).status_code == 422


def test_confirm_without_a_body_and_without_a_network(client, auth_headers, network):
    assert client.post("/protection/address/confirm", headers=auth_headers).json()["expected"] == OLD
    for reading in (at(None), ag.Reading("hidden")):
        network["reading"] = reading
        for path, body in (("confirm", {}), ("reserved", {"reserved": True})):
            answer = client.post(f"/protection/address/{path}", json=body, headers=auth_headers)
            assert answer.status_code == 409 and answer.json()["detail"]


def test_reserved_over_the_api(client, auth_headers, network):
    body = client.post("/protection/address/reserved", json={"reserved": True, "address": OLD}, headers=auth_headers).json()
    assert body["state"] == "steady" and body["reserved"] is True
    body = client.post("/protection/address/reserved", json={"reserved": False}, headers=auth_headers).json()
    assert body["state"] == "may_change"


def test_a_container_is_not_given_dockers_private_address(client, network):
    network["reading"] = ag.Reading("hidden")
    setup = client.get("/protection/setup").json()
    assert setup["recommended_dns"] is None and setup["address"]["state"] == "unknown"


def test_a_passed_self_test_remembers_the_address_and_a_failed_one_does_not(client, auth_headers, network, monkeypatch):
    for ok, expected in ((False, None), (True, OLD)):
        monkeypatch.setattr(protection, "run_self_test", lambda blocklist, ok=ok: {"ok": ok})
        client.post("/protection/self-test", headers=auth_headers)
        assert client.get("/protection/status").json()["address"]["expected"] == expected


def test_demo_visitors_can_look_but_not_confirm(patched_db, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    with TestClient(main.app, client=("203.0.113.9", 40000)) as visitor:
        assert visitor.get("/protection/setup").json()["address"]["simulated"] is True
        assert visitor.post("/protection/address/confirm", json={}).status_code == 403


# ---- announcing the new address -------------------------------------------------------------

@pytest.fixture
def announcements(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_lan_ipv4", lambda: OLD)

    def start(address=None):
        address = address or main._lan_ipv4()
        if address is None:
            return None
        calls.append(("start", address))
        return "zc", type("Info", (), {"addresses": [bytes(int(p) for p in address.split("."))]})()

    monkeypatch.setattr(main, "_start_mdns_advertisement", start)
    monkeypatch.setattr(main, "_stop_mdns_advertisement", lambda ad: calls.append(("stop", ad[0])))
    yield calls
    main._stop_announcing()


def test_the_new_address_is_announced_again_once(patched_db, announcements, network):
    main._begin_announcing()
    main._run_address_check()
    assert announcements == [("start", OLD)]
    network["reading"] = at(NEW)
    main._run_address_check()
    assert announcements == [("start", OLD)]  # one reading is not enough
    main._run_address_check()
    main._run_address_check()
    assert announcements == [("start", OLD), ("stop", "zc"), ("start", NEW)]


def test_an_appliance_that_started_without_a_network_is_announced_later(patched_db, announcements, network, monkeypatch):
    monkeypatch.setattr(main, "_lan_ipv4", lambda: None)
    main._begin_announcing()
    assert announcements == []
    main._run_address_check()
    assert announcements == [("start", OLD)]


def test_nothing_is_announced_when_announcing_is_off_or_over(patched_db, announcements, network):
    main._run_address_check()
    main._begin_announcing()
    main._stop_announcing()
    main._run_address_check()
    assert announcements == [("start", OLD), ("stop", "zc")]


def test_the_health_loop_runs_the_check_even_with_the_internet_test_off(monkeypatch):
    import asyncio

    ran = []
    monkeypatch.setattr(config, "HEALTH_CHECK_ENABLED", False)
    monkeypatch.setattr(main, "_run_health", lambda: ran.append("internet"))

    def address_check():
        ran.append("address")
        raise RuntimeError("one failure must not end the loop")

    monkeypatch.setattr(main, "_run_address_check", address_check)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(main.asyncio, "sleep", lambda seconds: real_sleep(0))

    async def run():
        task = asyncio.create_task(main._health_loop())
        while len(ran) < 2:
            await real_sleep(0.01)
        task.cancel()

    asyncio.run(run())
    assert set(ran) == {"address"}
