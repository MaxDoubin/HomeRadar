"""The address check: reading real `ip` output, telling a move from a hiccup, and one alert only.

The files in tests/data/ip/ are what `ip -j -d -4 addr show` and `ip -j -4 route show default`
printed (iproute2 6.1) in throwaway network namespaces set up as each file's "about" line says.
"""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import backend.main as main
from backend import config, mdns_advert, protection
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


def device(home: Home, mac: str, ip: str) -> int:
    return models.upsert_device(home.conn, mac, ip, mac, "V")


def asks(home: Home, device_id: int) -> None:
    home.conn.execute("INSERT INTO traffic_logs (device_id, domain, created_at) VALUES (?, 'a.com', ?)",
                      (device_id, home.now.isoformat()))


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


@pytest.mark.parametrize("name", ["vpn", "vpn_live"])  # the tunnel down, and connected
def test_a_vpn_is_never_taken_for_the_home_address(name):
    for prefer in ((), (OLD,), ("10.8.0.2",)):
        found = read(name, *prefer)
        assert found.address == OLD and found.others == ()


def test_a_second_connection_is_noticed_but_docker_networks_are_not():
    assert read("cable_and_wifi").others == (OLD,)
    assert read("cable_and_wifi", OLD).others == (NEW,)
    assert read("dhcp").others == read("vpn").others == ()


def test_an_address_that_runs_out_is_temporary_even_without_the_dynamic_mark():
    links, routes = recorded("static")
    links[1]["addr_info"][0]["valid_life_time"] = 3600
    assert ag.reading_from_ip(links, routes).temporary is True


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


def test_a_container_without_the_ip_command_does_not_offer_dockers_address(monkeypatch):
    monkeypatch.setattr(ag, "_in_container", lambda: True)
    monkeypatch.setattr(protection, "lan_ipv4", lambda: "172.17.0.2")
    assert ag.read_network() == ag.Reading("hidden")


@pytest.mark.parametrize("kernel, status", [
    ("6.10.14-linuxkit", "hidden"), ("5.15.167.4-microsoft-standard-WSL2", "hidden"), ("6.1.0-28-amd64", "ok"),
])
def test_docker_desktop_shows_its_virtual_machine_so_the_check_is_off_there(monkeypatch, kernel, status):
    links, routes = recorded("dhcp")
    monkeypatch.setattr(ag, "_ip_json", lambda *args: links if "addr" in args else routes)
    monkeypatch.setattr(ag.platform, "release", lambda: kernel)
    monkeypatch.setattr(ag, "_in_container", lambda: True)
    assert ag.read_network().status == status
    monkeypatch.setattr(ag, "_in_container", lambda: False)
    assert ag.read_network().status == "ok"


def test_without_ip_a_second_address_in_the_same_range_is_still_noticed(monkeypatch):
    monkeypatch.setattr(protection, "lan_ipv4", lambda: NEW)
    monkeypatch.setattr(ag, "_is_ours", lambda address: address in (OLD, NEW))
    assert ag.read_network().others == (OLD,)
    monkeypatch.setattr(ag, "_is_ours", lambda address: address == NEW)
    assert ag.read_network().others == ()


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


@pytest.mark.parametrize("address", ["", "0.0.0.0", "::", "::0", "homeradar.local", "192.168.1.300"])
def test_an_empty_or_every_address_is_never_ours(address):
    """Binding to "every address" always works, so it must not count as proof."""
    assert ag._is_ours(address) is False


def test_a_setting_of_every_address_does_not_hide_the_real_one(monkeypatch):
    monkeypatch.setattr(ag.sys, "platform", "darwin")
    monkeypatch.setattr(ag, "_ip_json", REAL_IP_JSON)
    monkeypatch.setattr(protection, "lan_ipv4", lambda: NEW)
    assert ag.read_network(["0.0.0.0"]).address == NEW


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
    # A friend's home often uses the same range, so the way out for a laptop is always there.
    assert "If this computer is away from home right now, change nothing." in alert["description"]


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


@pytest.mark.parametrize("name", ["cable_and_wifi", "vpn", "vpn_live"])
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
    text = home.alerts()[0]["description"]
    assert text.index("away from home or using a VPN, change nothing") < text.index("you have a new router")
    assert ag.describe(home.conn)["other_network"] is True


def test_a_wide_home_network_is_one_network(conn):
    def wide(address):
        return ag.Reading("ok", address, MAC, "eth0", True, "192.168.4.1", 22)

    home = Home(conn)
    home.pass_with(wide("192.168.4.20"))
    ag.note_self_test_passed(conn, home.now)
    home.pass_with(wide("192.168.5.31"), wide("192.168.5.31"))
    assert ag.describe(conn)["other_network"] is False
    assert "different network" not in home.alerts()[0]["description"]
    home.pass_with(wide("192.168.8.9"), wide("192.168.8.9"))
    assert ag.describe(conn)["other_network"] is True


def test_the_alert_does_not_claim_trouble_when_no_device_ever_used_it(home):
    home.pass_with(at(NEW), at(NEW))
    assert "No other device has used Home Radar yet" in home.alerts()[0]["description"]
    assert ag.describe(home.conn)["in_use"] is False


def test_the_alert_says_the_internet_may_seem_down_when_devices_use_it(home):
    asks(home, device(home, "AA:00:00:00:00:01", "192.168.1.20"))
    home.minute += 60 * 24 * 3  # days ago still counts
    home.pass_with(at(NEW), at(NEW))
    assert "the internet may seem down at home" in home.alerts()[0]["description"]
    assert ag.describe(home.conn)["in_use"] is True


def test_a_move_stays_unsettled_while_the_network_is_gone(home):
    home.pass_with(at(NEW), at(NEW), at(None))
    block = ag.describe(home.conn, home.now)
    assert block["state"] == "no_network" and block["moved_at"] == block["count_from"] != None  # noqa: E711
    assert block["other_network"] is False


def test_only_a_device_that_asks_after_the_move_ends_the_waiting(home, monkeypatch):
    phone = device(home, "AA:00:00:00:00:01", "192.168.1.20")
    asks(home, phone)
    home.minute += 1
    home.pass_with(at(NEW), at(NEW))
    monkeypatch.setattr(ag, "read_network", lambda prefer=(): at(NEW))
    ag.confirm(home.conn, NEW, home.now)
    confirmed = home.now
    home.pass_with(at(NEW))
    waiting = ag.describe(home.conn, home.now)["waiting"]
    assert waiting == {"old": OLD, "since": confirmed.isoformat(), "overdue": False}
    home.minute += 10
    assert ag.describe(home.conn, home.now)["waiting"]["overdue"] is True
    asks(home, phone)
    home.pass_with(at(NEW))
    assert ag.describe(home.conn, home.now)["waiting"] is None
    home.minute += 60 * 9
    home.pass_with(at(NEW))  # everyone asleep: that is not "waiting" again
    assert ag.describe(home.conn, home.now)["waiting"] is None


def test_nobody_waits_for_devices_that_never_used_it(home, monkeypatch):
    home.pass_with(at(NEW), at(NEW))
    monkeypatch.setattr(ag, "read_network", lambda prefer=(): at(NEW))
    ag.confirm(home.conn, NEW, home.now)
    assert ag.describe(home.conn, home.now)["waiting"] is None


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
    asks(home, device(home, MAC, OLD))
    home.pass_with(at(OLD))
    assert ag.describe(conn)["expected"] is None  # its own lookups prove nothing
    asks(home, device(home, "AA:00:00:00:00:01", "192.168.1.20"))
    home.pass_with(at(OLD))
    assert ag.describe(conn)["expected"] == OLD


def test_a_lookup_from_before_the_address_changed_does_not_vouch_for_the_new_one(conn):
    """The computer restarted into this version and came back with another address."""
    home = Home(conn)
    phone = device(home, "AA:00:00:00:00:01", "192.168.1.20")
    asks(home, phone)
    home.minute += 4
    home.pass_with(at(NEW))
    assert ag.describe(conn)["expected"] is None
    asks(home, phone)
    home.pass_with(at(NEW))
    assert ag.describe(conn)["expected"] == NEW


def test_with_cable_and_wifi_the_family_is_asked_and_unplugging_the_cable_is_no_alarm(conn, monkeypatch):
    """A lookup, or a passed self-test, doesn't show which of the two addresses the router has."""
    home = Home(conn)
    asks(home, device(home, "AA:00:00:00:00:01", "192.168.1.20"))
    monkeypatch.setattr(ag, "read_network", lambda prefer=(): read("cable_and_wifi", *[p for p in prefer if p]))
    home.pass_with(read("cable_and_wifi"))
    ag.note_self_test_passed(conn, home.now)
    block = ag.describe(conn, home.now)
    assert block["expected"] is None and block["choices"] == [NEW, OLD]
    with pytest.raises(ag.CannotConfirm):
        ag.confirm(conn, "192.168.1.99", home.now)

    ag.confirm(conn, OLD, home.now)
    block = ag.describe(conn, home.now)
    assert (block["expected"], block["address"], block["mac"], block["choices"]) == (OLD, OLD, WIFI_MAC, [])
    assert block["waiting"] is None and block["count_from"] is None  # nothing moved
    links, routes = recorded("cable_and_wifi")
    links = [link for link in links if link["ifname"] != "eth0"]
    routes = [route for route in routes if route["dev"] != "eth0"]
    for _ in range(3):
        home.pass_with(ag.reading_from_ip(links, routes, ag._preferred(ag._load(conn))))
    assert home.alerts() == [] and home.state() == "may_change"


def test_losing_the_address_the_family_picked_is_noticed(conn, monkeypatch):
    home = Home(conn)
    monkeypatch.setattr(ag, "read_network", lambda prefer=(): read("cable_and_wifi", *[p for p in prefer if p]))
    ag.confirm(conn, OLD, home.now)
    home.pass_with(at(NEW), at(NEW))
    assert f"was at {OLD} and is now at {NEW}" in home.alerts()[0]["description"]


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
    home.pass_with(at("10.0.0.9"), at("10.0.0.9"), at(OLD))
    assert home.state() == "steady"  # a trip away says nothing about the router at home
    home.pass_with(at(NEW), at(NEW), at(OLD))
    assert home.state() == "may_change"  # it moved anyway, so the tick is gone


def test_a_home_that_keeps_losing_the_address_is_told_so_for_a_while(home):
    home.pass_with(at(NEW), at(NEW))
    assert ag.describe(home.conn, home.now)["keeps_changing"] is False
    home.pass_with(at(OLD), at(NEW), at(NEW))
    assert ag.describe(home.conn, home.now)["keeps_changing"] is True
    assert ag.describe(home.conn, home.now + timedelta(days=120))["keeps_changing"] is False


def test_a_laptop_that_travels_is_not_told_its_address_keeps_changing(home):
    for _ in range(3):
        home.pass_with(at("10.0.0.9"), at("10.0.0.9"), at(OLD))
    block = ag.describe(home.conn, home.now)
    assert block["changes"] == 0 and block["keeps_changing"] is False


def test_the_stored_state_is_locked_before_it_is_read(patched_db):
    """The health loop and a person pressing a button must not overwrite each other."""
    with models.get_conn(patched_db) as first, models.get_conn(patched_db) as second:
        second.execute("PRAGMA busy_timeout = 0")
        ag._locked_state(first)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            ag._locked_state(second)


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
    _loop(patched_db, at(OLD), start=now - timedelta(minutes=10))
    _device(patched_db, "AA:00:00:00:00:01", "192.168.1.20", now - timedelta(minutes=9))
    _loop(patched_db, at(OLD), start=now - timedelta(minutes=8))  # a device is asking, so the address is remembered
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
    # The rescue card undoes what is still typed into the router: the old address.
    undo = json.dumps(setup["undo_steps"])
    assert setup["undo_address"] == OLD and OLD in undo and NEW not in undo

    assert client.post("/protection/address/confirm", json={"address": NEW}).status_code == 401
    assert client.post("/protection/address/confirm", json={"address": OLD}, headers=auth_headers).status_code == 409
    done = client.post("/protection/address/confirm", json={"address": NEW}, headers=auth_headers)
    assert done.status_code == 200 and done.json()["state"] == "may_change"
    assert client.get("/protection/status").json()["level"] == "protected"  # it asked after the move
    assert client.get("/alerts?unresolved_only=true").json() == []
    details = [e["title"] + str(e.get("detail") or "") for e in client.get("/timeline").json()["items"]]
    assert any(f"address was confirmed as {NEW}" in d for d in details)


@pytest.fixture
def moved_home(client, patched_db, network, monkeypatch):
    """Two devices asked at the old address 20 minutes ago; it changed 10 minutes ago."""
    from backend import services

    monkeypatch.setattr(services, "dns_proxy", type("P", (), {"failure": None})())
    now = datetime.now(timezone.utc)
    _loop(patched_db, at(OLD), start=now - timedelta(minutes=21))
    for last in ("1", "2"):
        _device(patched_db, f"AA:00:00:00:00:0{last}", f"192.168.1.2{last}", now - timedelta(minutes=20))
    _loop(patched_db, at(OLD), start=now - timedelta(minutes=19))
    network["reading"] = at(NEW)
    _loop(patched_db, at(NEW), 2, start=now - timedelta(minutes=10))
    ag.forget_reading()
    assert client.get("/protection/status").json()["address"]["state"] == "moved"
    return network


def test_the_familys_word_alone_never_turns_protection_green(client, auth_headers, patched_db, moved_home):
    client.post("/protection/address/confirm", json={"address": NEW}, headers=auth_headers)
    body = client.get("/protection/status").json()
    assert (body["level"], body["protected_devices"]) == ("unprotected", 0)
    assert body["headline"] == protection.WAITING_HEADLINE and body["address"]["waiting"]["overdue"] is False

    with models.get_conn(patched_db) as conn:  # ten minutes later still nobody
        later = datetime.now(timezone.utc) + timedelta(minutes=11)
        from backend import services
        body = protection.protection_status(conn, services.dns_proxy, later)
    assert body["headline"] == protection.OVERDUE_HEADLINE and body["address"]["waiting"]["overdue"] is True

    _device(patched_db, "AA:00:00:00:00:01", "192.168.1.21", datetime.now(timezone.utc))
    body = client.get("/protection/status").json()
    assert (body["level"], body["protected_devices"], body["address"]["waiting"]) == ("partial", 1, None)
    _device(patched_db, "AA:00:00:00:00:02", "192.168.1.22", datetime.now(timezone.utc))
    assert client.get("/protection/status").json()["level"] == "protected"


def test_nothing_is_protected_while_the_network_is_gone(client, patched_db, moved_home):
    moved_home["reading"] = at(None)
    _loop(patched_db, at(None))
    ag.forget_reading()
    body = client.get("/protection/status").json()
    assert body["address"]["state"] == "no_network"
    assert (body["level"], body["protected_devices"], body["headline"]) == ("unprotected", 0, protection.NO_NETWORK_HEADLINE)
    moved_home["reading"] = at(NEW)  # back, and the move is still not fixed
    ag.forget_reading()
    body = client.get("/protection/status").json()
    assert body["level"] == "unprotected" and OLD in body["headline"]


def test_a_healthy_home_is_not_protected_either_while_the_network_is_gone(client, patched_db, network, monkeypatch):
    from backend import services

    monkeypatch.setattr(services, "dns_proxy", type("P", (), {"failure": None})())
    _device(patched_db, "AA:00:00:00:00:01", "192.168.1.20", datetime.now(timezone.utc))
    assert client.get("/protection/status").json()["level"] == "protected"
    network["reading"] = at(None)
    ag.forget_reading()
    assert client.get("/protection/status").json()["level"] == "unprotected"


def test_a_filter_that_is_not_running_is_said_before_the_address(client, moved_home, monkeypatch):
    from backend import services

    monkeypatch.setattr(services, "dns_proxy", type("P", (), {"failure": "Address already in use"})())
    body = client.get("/protection/status").json()
    assert "isn't running right now" in body["headline"] and body["level"] == "unprotected"
    assert body["protected_devices"] == 0  # the old lookups don't come back either


@pytest.mark.parametrize("host, on_network", [("0.0.0.0", True), ("192.168.1.50", True), ("127.0.0.1", False), ("localhost", False)])
def test_the_rescue_card_knows_whether_a_phone_can_open_the_dashboard(client, network, monkeypatch, host, on_network):
    monkeypatch.setattr(config, "API_HOST", host)
    assert client.get("/protection/setup").json()["dashboard_on_network"] is on_network


def test_the_docker_image_says_that_its_dashboard_is_on_the_network():
    dockerfile = (Path(__file__).parents[1] / "docker/Dockerfile").read_text(encoding="utf-8")
    # backend.main listens where the next setting says, and the rescue card reads the same one.
    assert re.search(r"^CMD .*exec python3 -m backend\.main", dockerfile, re.M)
    assert re.search(r"^\s+HOMERADAR_API_HOST=0\.0\.0\.0 \\$", dockerfile, re.M)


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
        monkeypatch.setattr(protection, "run_self_test", lambda *_lists, ok=ok: {"ok": ok})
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
    monkeypatch.setattr(mdns_advert, "_lan_ipv4", lambda: OLD)

    def start(address=None):
        address = address or mdns_advert._lan_ipv4()
        if address is None:
            return None
        calls.append(("start", address))
        return "zc", type("Info", (), {"addresses": [bytes(int(p) for p in address.split("."))]})()

    monkeypatch.setattr(mdns_advert, "_start_mdns_advertisement", start)
    monkeypatch.setattr(mdns_advert, "_stop_mdns_advertisement", lambda ad: calls.append(("stop", ad[0])))
    yield calls
    mdns_advert._stop_announcing()


def test_the_phone_apps_are_told_the_address_that_was_found(monkeypatch):
    import zeroconf

    told = []

    class FakeZeroconf:
        def register_service(self, info, allow_name_change):
            told.append(info.parsed_addresses())

        def unregister_service(self, info):
            told.append("gone")

        def close(self):
            told.append("closed")

    monkeypatch.setattr(zeroconf, "Zeroconf", FakeZeroconf)
    monkeypatch.setattr(mdns_advert, "_lan_ipv4", lambda: OLD)
    first = mdns_advert._start_mdns_advertisement(NEW)
    mdns_advert._start_mdns_advertisement()
    mdns_advert._stop_mdns_advertisement(first)
    assert told == [[NEW], [OLD], "gone", "closed"]


def test_the_new_address_is_announced_again_once(patched_db, announcements, network):
    mdns_advert._begin_announcing()
    main._run_address_check()
    assert announcements == [("start", OLD)]
    network["reading"] = at(NEW)
    main._run_address_check()
    assert announcements == [("start", OLD)]  # one reading is not enough
    main._run_address_check()
    main._run_address_check()
    assert announcements == [("start", OLD), ("stop", "zc"), ("start", NEW)]


def test_an_appliance_that_started_without_a_network_is_announced_later(patched_db, announcements, network, monkeypatch):
    monkeypatch.setattr(mdns_advert, "_lan_ipv4", lambda: None)
    mdns_advert._begin_announcing()
    assert announcements == []
    main._run_address_check()
    assert announcements == [("start", OLD)]


def test_nothing_is_announced_when_announcing_is_off_or_over(patched_db, announcements, network):
    main._run_address_check()
    mdns_advert._begin_announcing()
    mdns_advert._stop_announcing()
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
