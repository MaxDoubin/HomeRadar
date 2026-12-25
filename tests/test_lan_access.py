"""A Mac that keeps Home Radar from seeing the home: told apart from everything that only looks like it.

No Mac runs these tests. A made-up one takes its place: the platform, the three system
commands it asks (``route``, ``ifconfig``, ``arp``, in the wording macOS prints) and the socket.
"""
from __future__ import annotations

import asyncio
import errno
import os
import socket
import subprocess
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from dnslib import DNSRecord

import backend.main as main
from backend import config, protection
from backend.alerts import email_digest
from backend.db import models
from backend.dns import proxy as proxy_module
from backend.dns.blocklists import BlocklistManager
from backend.dns.proxy import DNSProxy
from backend.monitor import address_guard, household_grade, lan_access
from backend.monitor.lan_access import HELD_BACK, NO_NETWORK, OK, UNKNOWN
from backend.timeline import get_timeline, weekly_summary

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
MAC_ADDRESS, ROUTER = "192.168.1.50", "192.168.1.1"

ROUTE = """   route to: default
destination: default
       mask: default
    gateway: {gateway}
  interface: en0
      flags: <UP,GATEWAY,DONE,STATIC,PRCLONING,GLOBAL>
 recvpipe  sendpipe  ssthresh  rtt,msec    rttvar  hopcount      mtu     expire
       0         0         0         0         0         0      1500         0
"""
ROUTE_VPN = """   route to: default
destination: default
       mask: default
  interface: utun3
      flags: <UP,DONE,CLONING,STATIC,GLOBAL>
"""
IFCONFIG = """en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tether f0:18:98:aa:bb:cc
\tinet6 fe80::1c2b:3d4e:5f60:7182%en0 prefixlen 64 secured scopeid 0xb
\tinet {address} netmask 0xffffff00 broadcast 192.168.1.255
\tnd6 options=201<PERFORMNUD,DAD>
\tstatus: active
"""
ARP = "? ({gateway}) at 0:11:22:3:44:55 on en0 ifscope [ethernet]\n"


class MadeUpMac:
    """Behaves like a Mac with macOS 15 on a home network, until a test changes it."""

    def __init__(self):
        self.route = ROUTE.format(gateway=ROUTER)
        self.ifconfig = IFCONFIG.format(address=MAC_ADDRESS)
        self.arp = ARP.format(gateway=ROUTER)
        self.answers: list[int | None] = []  # one errno per send; the last one stays
        self.sent: list[tuple[bytes, tuple]] = []
        self.multicast_error = errno.EHOSTUNREACH
        self.waited: list[float] = []
        self.on_wait = None

    def run(self, command, **_kwargs):
        text = {"/sbin/route": self.route, "/sbin/ifconfig": self.ifconfig, "/usr/sbin/arp": self.arp}[command[0]]
        if text is None:
            raise FileNotFoundError(command[0])
        return subprocess.CompletedProcess(command, 0, stdout=text, stderr="")

    def sleep(self, seconds):
        self.waited.append(seconds)
        if self.on_wait:
            self.on_wait()

    def switch(self, on: bool):
        """The switch in System Settings, Privacy & Security, Local Network."""
        self.answers = [None if on else errno.EHOSTUNREACH]


@pytest.fixture
def mac(monkeypatch):
    mac = MadeUpMac()

    class Socket:
        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def settimeout(self, _seconds):
            pass

        def sendto(self, data, address):
            mac.sent.append((data, address))
            if address[0].startswith(("224.", "239.")):
                raise OSError(mac.multicast_error, "refused")
            code = mac.answers.pop(0) if len(mac.answers) > 1 else (mac.answers or [None])[0]
            if code is not None:
                raise OSError(code, os.strerror(code))
            return len(data)

    # Only what lan_access itself sees is made up; the rest of the program runs on this computer.
    mac.system = SimpleNamespace(platform="darwin")
    mac.kernel = "24.6.0"
    mac.user = 501
    monkeypatch.setattr(lan_access, "sys", mac.system)
    monkeypatch.setattr(lan_access, "platform", SimpleNamespace(release=lambda: mac.kernel))
    monkeypatch.setattr(lan_access, "os", SimpleNamespace(geteuid=lambda: mac.user))
    monkeypatch.setattr(lan_access, "subprocess", SimpleNamespace(
        run=mac.run, SubprocessError=subprocess.SubprocessError))
    monkeypatch.setattr(lan_access, "time", SimpleNamespace(sleep=mac.sleep))
    monkeypatch.setattr(lan_access, "socket", SimpleNamespace(
        socket=Socket, AF_INET=socket.AF_INET, SOCK_DGRAM=socket.SOCK_DGRAM))
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", False)
    # The address check asks for this Mac's address with a socket of its own.
    monkeypatch.setattr(protection, "lan_ipv4", lambda: MAC_ADDRESS)
    monkeypatch.setattr(address_guard, "_is_ours", lambda address: False)
    return mac


@pytest.fixture
def conn(db_path):
    with models.get_conn(db_path) as c:
        yield c


# ---- the four states -------------------------------------------------------------------

def test_a_mac_that_lets_it_through_is_ok_and_one_empty_datagram_is_enough(mac):
    assert lan_access.check() == OK
    assert mac.sent == [(b"", (ROUTER, 9))]
    assert mac.waited == []


@pytest.mark.parametrize("code", [errno.EHOSTUNREACH, errno.EPERM, errno.EACCES])
def test_a_mac_that_refuses_twice_while_the_router_is_there_holds_it_back(mac, code):
    mac.answers = [code]
    assert lan_access.check() == HELD_BACK
    assert len(mac.sent) == 2 and mac.waited == [2.0]


def test_a_refusal_only_counts_when_the_second_try_two_seconds_later_fails_too(mac):
    mac.answers = [errno.EHOSTUNREACH, None]
    assert lan_access.check() == OK
    mac.answers = [errno.EHOSTUNREACH, errno.ENETDOWN]
    assert lan_access.check() == NO_NETWORK


@pytest.mark.parametrize("code", [errno.ENETUNREACH, errno.ENETDOWN])
def test_no_way_out_is_no_network(mac, code):
    mac.answers = [code]
    assert lan_access.check() == NO_NETWORK


def test_a_laptop_without_a_network_is_no_network_and_nothing_is_sent(mac):
    mac.answers = [errno.EHOSTUNREACH]
    mac.route = ""  # "route: writing to routing socket: not in table" goes to stderr
    assert lan_access.check() == NO_NETWORK
    mac.route = ROUTE.format(gateway=ROUTER)
    mac.ifconfig = "en0: flags=8863<UP> mtu 1500\n\tstatus: inactive\n"
    assert lan_access.check() == NO_NETWORK
    mac.ifconfig = IFCONFIG.format(address="169.254.10.20")  # what a Mac gives itself without a router
    assert lan_access.check() == NO_NETWORK
    assert mac.sent == []


def test_a_refused_multicast_proves_nothing_while_the_router_can_be_reached(mac):
    with lan_access.socket.socket() as sock, pytest.raises(OSError):
        sock.sendto(b"", ("239.255.255.250", 1900))  # what the search for devices gets on such a Mac
    mac.sent.clear()
    assert lan_access.check() == OK
    assert [address for _, address in mac.sent] == [(ROUTER, 9)]


def test_a_router_that_is_not_in_the_neighbor_table_may_simply_be_gone(mac):
    mac.answers = [errno.EHOSTUNREACH]
    for table in (f"{ROUTER} ({ROUTER}) -- no entry\n", f"? ({ROUTER}) at (incomplete) on en0 ifscope [ethernet]\n",
                  ARP.format(gateway="192.168.1.7"), "", None):
        mac.arp = table
        assert lan_access.check() == UNKNOWN, table


@pytest.mark.parametrize("change", [
    {"route": ROUTE_VPN},                                   # a VPN took the default route
    # The Mac knows each of these gateways, so that alone never makes them unclear.
    {"route": ROUTE.format(gateway="10.8.0.1"),             # the gateway is in another network
     "arp": ARP.format(gateway="10.8.0.1")},
    {"route": ROUTE.format(gateway=MAC_ADDRESS),            # this Mac is its own gateway
     "arp": ARP.format(gateway=MAC_ADDRESS)},
    {"route": ROUTE.format(gateway="8.8.4.1"),              # straight on the internet: no home
     "ifconfig": IFCONFIG.format(address="8.8.4.9"), "arp": ARP.format(gateway="8.8.4.1")},
    {"route": None}, {"ifconfig": None},                    # the commands can't be run
])
def test_everything_unclear_is_unknown(mac, change):
    mac.answers = [errno.EHOSTUNREACH]
    for name, value in change.items():
        setattr(mac, name, value)
    assert lan_access.check() == UNKNOWN


def test_an_error_nobody_expected_is_unknown(mac):
    mac.answers = [errno.ENOBUFS]
    assert lan_access.check() == UNKNOWN


def test_changing_networks_between_the_two_tries_is_not_a_refusal(mac):
    mac.answers = [errno.EHOSTUNREACH]
    mac.on_wait = lambda: setattr(mac, "ifconfig", IFCONFIG.format(address="192.168.1.77"))
    assert lan_access.check() == UNKNOWN


def test_a_second_address_on_the_same_connection_does_not_hide_the_home(mac):
    mac.answers = [errno.EHOSTUNREACH]
    mac.ifconfig = "en0: flags=8863<UP>\n\tinet 10.0.0.5 netmask 0xff000000 broadcast 10.255.255.255\n" + IFCONFIG.format(address=MAC_ADDRESS)
    assert lan_access.check() == HELD_BACK


# ---- who can be held back at all -------------------------------------------------------

@pytest.mark.parametrize("system", ["linux", "win32"])
@pytest.mark.parametrize("code", [None, errno.EHOSTUNREACH, errno.EPERM, errno.EACCES, errno.ENETDOWN])
def test_linux_and_windows_never_say_held_back_and_nothing_is_sent(mac, system, code):
    mac.system.platform = system
    mac.answers = [code]
    assert lan_access.check() == UNKNOWN
    assert mac.sent == [] and lan_access.asks_first() is False


@pytest.mark.parametrize("release, asks", [("23.6.0", False), ("24.0.0", True), ("25.2.0", True), ("odd", False)])
def test_only_macos_15_and_newer_ask(mac, release, asks):
    mac.kernel = release
    mac.answers = [errno.EHOSTUNREACH]
    assert lan_access.asks_first() is asks
    assert lan_access.check() == (HELD_BACK if asks else UNKNOWN)


def test_a_program_running_as_root_and_a_demo_are_never_held_back(mac, monkeypatch):
    mac.answers = [errno.EHOSTUNREACH]
    mac.user = 0
    assert lan_access.check() == UNKNOWN
    mac.user = 501
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    assert lan_access.check() == UNKNOWN and mac.sent == []


# ---- what is written down --------------------------------------------------------------

def lines(conn) -> list[str]:
    return [row["detail"] for row in conn.execute("SELECT detail FROM events WHERE event_type = 'lan_access' ORDER BY id")]


def test_one_line_when_it_begins_and_one_when_it_ends_and_never_an_alert(mac, conn):
    mac.switch(on=False)
    for minute in range(30):
        assert lan_access.look(conn, T0 + timedelta(minutes=minute)) == HELD_BACK
    assert lines(conn) == [lan_access.BEGAN]
    mac.switch(on=True)
    for minute in range(30, 33):
        assert lan_access.look(conn, T0 + timedelta(minutes=minute)) == OK
    assert lines(conn) == [lan_access.BEGAN, lan_access.ENDED]
    assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0
    newest, first = get_timeline(conn)["items"]
    assert (first["title"], first["ts"]) == (lan_access.BEGAN, T0.isoformat())
    assert newest["title"] == newest["detail"] == lan_access.ENDED and newest["severity"] == "info"


def test_the_minute_the_question_is_on_the_screen_is_no_story(mac, conn):
    mac.switch(on=False)
    assert lan_access.look(conn, T0) == HELD_BACK
    mac.switch(on=True)
    assert lan_access.look(conn, T0 + timedelta(seconds=15)) == OK
    assert lines(conn) == []


def test_opening_the_app_again_does_not_begin_the_story_again(mac, conn):
    mac.switch(on=False)
    for minute in (0, 1):
        lan_access.look(conn, T0 + timedelta(minutes=minute))
    lan_access.forget()  # a new start of the program knows only what is in the database
    assert lan_access.state() == UNKNOWN
    for minute in (10, 11):
        lan_access.look(conn, T0 + timedelta(minutes=minute))
    assert lines(conn) == [lan_access.BEGAN]


def test_a_look_weeks_ago_does_not_date_the_line_back(mac, conn):
    # The question was on the screen, and Home Radar was closed before anybody answered it.
    mac.switch(on=False)
    lan_access.look(conn, T0)
    lan_access.forget()
    later = T0 + timedelta(days=40)
    lan_access.look(conn, later)
    lan_access.look(conn, later + timedelta(seconds=30))
    assert lines(conn) == []
    lan_access.look(conn, later + timedelta(seconds=45))
    lan_access.look(conn, later + timedelta(days=9))
    assert lines(conn) == [lan_access.BEGAN]
    assert conn.execute("SELECT created_at FROM events WHERE event_type = 'lan_access'").fetchone()[0] == later.isoformat()


def test_a_look_on_another_connection_sees_that_the_line_is_written(mac, db_path):
    mac.switch(on=False)
    with models.get_conn(db_path) as scan, models.get_conn(db_path) as button:
        button.execute("PRAGMA busy_timeout = 100")
        lan_access.look(scan, T0)
        lan_access.look(scan, T0 + timedelta(minutes=1))
        lan_access.look(button, T0 + timedelta(minutes=2))
        assert lines(button) == [lan_access.BEGAN]


def test_the_line_leads_to_the_steps_only_while_there_is_something_to_fix(mac, conn):
    def shown():
        return {item["title"]: item["detail"] for item in get_timeline(conn)["items"]}
    mac.switch(on=False)
    for minute in (0, 1):
        lan_access.look(conn, T0 + timedelta(minutes=minute))
    assert shown() == {lan_access.BEGAN: "Open Protection to see how to fix it."}
    mac.switch(on=True)
    lan_access.look(conn, T0 + timedelta(minutes=2))
    assert shown() == {lan_access.BEGAN: lan_access.BEGAN, lan_access.ENDED: lan_access.ENDED}


def test_a_trip_without_network_neither_ends_nor_begins_it(mac, conn):
    mac.switch(on=False)
    lan_access.look(conn, T0)
    lan_access.look(conn, T0 + timedelta(minutes=1))
    mac.route = ""
    assert lan_access.look(conn, T0 + timedelta(minutes=2)) == NO_NETWORK
    mac.route = ROUTE.format(gateway=ROUTER)
    lan_access.look(conn, T0 + timedelta(minutes=3))
    assert lines(conn) == [lan_access.BEGAN]


def test_nothing_is_written_while_nothing_changes(mac, conn):
    def writes(minute):
        before = conn.total_changes
        lan_access.look(conn, T0 + timedelta(minutes=minute))
        return conn.total_changes - before
    assert writes(0) == 0  # a Mac that lets it through leaves no trace at all
    mac.switch(on=False)
    for minute in (1, 2):
        writes(minute)
    assert writes(3) == writes(4) == 0


def test_a_damaged_note_does_not_stop_the_check(mac, conn):
    for damaged in ("{", "[]"):
        models.set_settings(conn, {lan_access.STATE_KEY: damaged})
        mac.switch(on=False)
        assert lan_access.look(conn, T0) == HELD_BACK


def test_whoever_comes_while_somebody_is_looking_gets_that_answer(mac, db_path):
    looking, go_on = threading.Event(), threading.Event()

    def wait():
        looking.set()
        assert go_on.wait(10)

    mac.switch(on=False)
    mac.on_wait = wait
    found = []

    def look():
        with models.get_conn(db_path) as own:
            found.append(lan_access.look(own, T0))

    first, second = threading.Thread(target=look), threading.Thread(target=look)
    first.start()
    assert looking.wait(10)
    second.start()
    second.join(0.2)
    assert second.is_alive()
    go_on.set()
    first.join(10)
    second.join(10)
    assert found == [HELD_BACK, HELD_BACK] and len(mac.sent) == 2


def test_the_grade_and_the_weekly_email_do_not_count_it(mac, conn, monkeypatch):
    now = datetime.now(timezone.utc)
    before = household_grade.household_grade(conn)
    empty = weekly_summary(conn)
    mac.switch(on=False)
    for minutes in (5, 3):
        lan_access.look(conn, now - timedelta(minutes=minutes))
    assert lines(conn) == [lan_access.BEGAN]
    after = household_grade.household_grade(conn)
    assert after["score"] == before["score"]
    assert weekly_summary(conn)["counts"] == empty["counts"] and weekly_summary(conn)["highlights"] == empty["highlights"]
    assert lan_access.BEGAN not in str(email_digest.build_digest(conn))


# ---- what the dashboard is told --------------------------------------------------------

class Listening:
    failure = None

    def strangers_asked_lately(self, *_own):
        return False


@pytest.fixture
def served(mac, client, patched_db, auth_headers, monkeypatch):
    """The real app on the made-up Mac, with the filter running."""
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(config, "DNS_HOST", "0.0.0.0")
    monkeypatch.setattr("backend.services.dns_proxy", Listening())
    client.mac, client.db, client.token = mac, patched_db, auth_headers
    return client


def ask(client) -> dict:
    return client.get("/protection/status", headers=client.token).json()


def check_again(client) -> dict:
    return client.post("/protection/lan-access/check", headers=client.token).json()


def add_device(client, ip="192.168.1.60", hours_ago: float | None = 0.1, mac="AA:BB:CC:00:00:01"):
    with models.get_conn(client.db) as c:
        device_id = models.upsert_device(c, mac, ip, "tablet", "V")
        if hours_ago is not None:
            c.execute("INSERT INTO traffic_logs (device_id, domain, created_at) VALUES (?, 'example.com', ?)",
                      (device_id, (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()))


def test_nobody_is_called_protected_while_the_mac_holds_us_back_and_it_ends_by_itself(served):
    add_device(served)
    assert ask(served)["level"] == "protected"
    assert ask(served)["lan_access"] == {"state": "unknown", "in_use": False}  # nobody has looked yet
    served.mac.switch(on=False)
    main._run_lan_access()  # what the scan loop does once a minute
    held = ask(served)
    assert held["lan_access"] == {"state": "held_back", "in_use": True}
    assert (held["level"], held["headline"]) == ("unprotected", protection.HELD_BACK_IN_USE_HEADLINE)
    assert held["protected_devices"] == 0 and held["devices"][0]["coverage"] == "unknown"
    served.mac.switch(on=True)
    main._run_lan_access()
    free = ask(served)
    assert (free["lan_access"]["state"], free["level"]) == ("ok", "protected")


def test_with_the_filter_off_the_mac_is_still_the_headline(served, monkeypatch):
    # The desktop app runs like this, and it is the one a Mac asks about.
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    add_device(served)
    served.mac.switch(on=False)
    assert check_again(served) == {"state": "held_back", "in_use": False}
    status = ask(served)
    assert (status["level"], status["headline"]) == ("off", protection.HELD_BACK_HEADLINE)
    assert status["devices"][0]["coverage"] == "not_covered"


def test_the_mac_comes_before_a_changed_address(served):
    with models.get_conn(served.db) as c:
        address_guard.confirm(c, MAC_ADDRESS)
        moved = address_guard.Reading("ok", "192.168.1.73", None, "en0", None, ROUTER, 24)
        for minute in range(2):
            address_guard.check(c, T0 + timedelta(minutes=minute), moved)
    assert ask(served)["headline"].startswith("Home Radar's address changed")
    served.mac.switch(on=False)
    check_again(served)
    status = ask(served)
    assert status["address"]["state"] == "moved" and status["headline"] == protection.HELD_BACK_HEADLINE


@pytest.mark.parametrize("device, in_use", [
    ({}, True),
    ({"hours_ago": 23}, True),
    ({"hours_ago": 25}, False),                # nobody asks any more: the router is already put back
    ({"hours_ago": None}, False),              # found, but it never asked for a website
    ({"ip": MAC_ADDRESS}, False),              # only this Mac itself
])
def test_the_router_is_only_mentioned_when_another_device_uses_this_mac(served, device, in_use):
    add_device(served, **device)
    served.mac.switch(on=False)
    assert check_again(served) == {"state": "held_back", "in_use": in_use}


@pytest.mark.parametrize("asking, in_use", [
    ("192.168.1.60", True),     # the usual case on such a Mac: it asks, but was never found
    (MAC_ADDRESS, False),       # only this Mac itself, at its own address
    ("127.0.0.1", False),       # or from inside
])
def test_a_device_that_was_never_found_counts_as_somebody_who_asks(served, monkeypatch, asking, in_use):
    proxy = DNSProxy(BlocklistManager(Path(served.db).with_name("none.txt")), dynamic_upstream=False)
    proxy._udp_state = "listening"
    monkeypatch.setattr(proxy, "_learn_now", lambda _address: None)
    monkeypatch.setattr(proxy, "_forward", lambda _payload: b"")
    monkeypatch.setattr("backend.services.dns_proxy", proxy)
    served.mac.switch(on=False)
    assert check_again(served) == {"state": "held_back", "in_use": False}  # nobody asked yet
    proxy._handle(DNSRecord.question("example.com").pack(), (asking, 5353))
    assert check_again(served) == {"state": "held_back", "in_use": in_use}
    # A day later the router has been put back, or the device is gone.
    tomorrow = proxy_module.time.monotonic() + 25 * 3600
    monkeypatch.setattr(proxy_module, "time", SimpleNamespace(monotonic=lambda: tomorrow))
    assert check_again(served) == {"state": "held_back", "in_use": False}


def test_checking_again_needs_a_paired_device(served):
    served.mac.switch(on=False)
    assert served.post("/protection/lan-access/check").status_code == 401
    assert served.mac.sent == []


def test_a_scan_somebody_starts_looks_at_the_mac_too(served, monkeypatch):
    monkeypatch.setattr("backend.api.scan_routes.run_discovery_scan", lambda conn, wait: [])
    served.mac.switch(on=False)
    answer = served.post("/scan", headers=served.token)
    # The number alone would say that this is the whole home.
    assert (answer.status_code, answer.json()["devices_found"], answer.json()["lan_access"]) == (200, 0, "held_back")
    assert ask(served)["lan_access"]["state"] == "held_back"


def test_open_pages_hear_about_it_with_the_live_data(served):
    assert served.get("/dashboard", headers=served.token).json()["status"]["lan_access"] == "unknown"
    served.mac.switch(on=False)
    check_again(served)
    assert served.get("/dashboard", headers=served.token).json()["status"]["lan_access"] == "held_back"


def test_the_grade_never_sends_a_family_to_the_router_while_the_mac_holds_us_back(served):
    add_device(served)
    add_device(served, ip="192.168.1.61", hours_ago=None, mac="AA:BB:CC:00:00:02")
    with models.get_conn(served.db) as c:
        c.execute("UPDATE devices SET first_seen = ?", (T0.isoformat(),))
        before = household_grade.household_grade(c)
    assert "point-dns" in {a["id"] for a in before["actions"]}
    served.mac.switch(on=False)
    check_again(served)
    with models.get_conn(served.db) as c:
        after = household_grade.household_grade(c)
    assert after["score"] == before["score"]
    actions = {a["id"]: a for a in after["actions"]}
    assert actions["free-mac-then-point-dns"]["title"] == "Let Home Radar through on your Mac, then send your devices through it"
    assert "point-dns" not in actions and actions["free-mac-then-point-dns"]["target"]["screen"] == "dns"
    part = next(p for p in after["components"] if p["key"] == "dns_filtering")
    assert part["reason"] == protection.HELD_BACK_HEADLINE


@pytest.mark.parametrize("system, asks", [("darwin", True), ("linux", False), ("win32", False)])
def test_setup_says_whether_this_computer_will_ask_whatever_the_browser_is(served, system, asks):
    served.mac.system.platform = system
    phone = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}
    assert served.get("/setup", headers={**served.token, **phone}).json()["requirements"]["mac_asks_about_network"] is asks


# ---- the loop --------------------------------------------------------------------------

def run_loop(monkeypatch, on_sleep) -> list[str]:
    """Drive the real scan loop; ``on_sleep`` sees each pause and stops it with CancelledError."""
    did: list[str] = []
    monkeypatch.setattr(main, "_run_discovery", lambda: did.append("scan"))

    async def sleep(seconds):
        did.append(f"wait {seconds:g}")
        on_sleep(did)

    monkeypatch.setattr(main.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main._discovery_loop())
    main.watch_for_stalls(False)
    return did


def stop_after(count):
    def check(did):
        if len([d for d in did if d.startswith("wait")]) >= count:
            raise asyncio.CancelledError
    return check


def test_every_scan_is_followed_by_a_look_and_one_plain_minute(served, monkeypatch):
    assert run_loop(monkeypatch, stop_after(2)) == ["scan", "wait 60", "scan", "wait 60"]
    assert lan_access.state() == OK and len(served.mac.sent) == 2


def test_while_held_back_it_looks_every_15_seconds_and_scans_as_soon_as_it_may(served, monkeypatch):
    served.mac.switch(on=False)

    def on_sleep(did):
        if did == ["scan", "wait 15", "wait 15"]:
            served.mac.switch(on=True)
        stop_after(3)(did)

    assert run_loop(monkeypatch, on_sleep) == ["scan", "wait 15", "wait 15", "scan", "wait 60"]


def test_a_mac_that_stays_shut_is_still_scanned_once_a_minute(served, monkeypatch):
    served.mac.switch(on=False)
    assert run_loop(monkeypatch, stop_after(5)) == ["scan", "wait 15", "wait 15", "wait 15", "wait 15", "scan", "wait 15"]


def test_a_look_that_breaks_never_stops_the_scans(served, monkeypatch):
    monkeypatch.setattr(lan_access, "check", lambda: 1 / 0)
    assert run_loop(monkeypatch, stop_after(2)) == ["scan", "wait 60", "scan", "wait 60"]
    assert "ZeroDivisionError" in main.loop_status["lan_access"]["last_error"]
