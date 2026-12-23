"""What a hostile or broken device on the home network can and cannot do to discovery."""
from __future__ import annotations

import itertools
import threading
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import pytest
from dnslib import DNSRecord, RCODE

from backend import quarantine
from backend.alerts.email_digest import build_digest
from backend.db import models
from backend.discovery import device_fingerprint, scan_runner
from backend.discovery.naming import clean_name
from backend.dns import proxy as proxy_mod
from backend.dns.blocklists import BlocklistManager
from backend.dns.proxy import DNSProxy

LAPTOP = "AA:BB:CC:00:00:01"


def _host(number: int, mac: str) -> dict:
    return {"ip": f"192.168.1.{number}", "mac": mac, "source": "arp"}


@pytest.fixture
def lan(monkeypatch, patched_db, db_path):
    """A pretend network: set ``lan.arp``/``lan.mdns``/``lan.ssdp`` and call ``lan.scan()``."""

    class Lan:
        arp: list = []
        mdns: dict = {}
        ssdp: dict = {}

        def scan(self, **kwargs):
            with models.get_conn(db_path) as conn:
                return scan_runner.run_discovery_scan(conn, **kwargs)

        def conn(self):
            return models.get_conn(db_path)

        def device(self, mac):
            with self.conn() as conn:
                return next(d for d in models.list_devices(conn) if d["mac"] == mac)

    net = Lan()
    monkeypatch.setattr(scan_runner, "arp_scan", lambda **kw: list(net.arp))
    monkeypatch.setattr(scan_runner, "neighbor_scan", lambda: [])
    monkeypatch.setattr(scan_runner, "mdns_discover", lambda: net.mdns)
    monkeypatch.setattr(scan_runner, "ssdp_discover", lambda: net.ssdp)
    monkeypatch.setattr(scan_runner, "_lan_networks", lambda: [])
    monkeypatch.setattr(scan_runner, "_waiting", {})
    monkeypatch.setattr(quarantine, "_unlisted", frozenset())
    monkeypatch.setattr(device_fingerprint, "scan_ports", lambda ip: [])
    monkeypatch.setattr(device_fingerprint, "lookup_hostname", lambda ip: None)
    monkeypatch.setattr(quarantine, "_gateway_ips", lambda: {"192.168.1.1"})
    monkeypatch.setattr(quarantine, "_local_ips", lambda: {"192.168.1.2"})
    return net


# ---- the list of services ---------------------------------------------------------------

def test_services_stay_bounded_scan_after_scan(lan):
    lan.arp = [_host(66, LAPTOP)]
    for round_ in range(3):
        lan.ssdp = {"192.168.1.66": {"ssdp_types": [f"urn:{round_}:{i}:{'x' * 4000}" for i in range(200)]}}
        lan.scan()
    services = lan.device(LAPTOP)["services"]
    assert len(services) == device_fingerprint.MAX_SERVICES
    assert max(map(len, services)) <= device_fingerprint.MAX_SERVICE_LENGTH


def test_what_a_device_offers_now_wins_over_an_old_bloated_list(monkeypatch):
    monkeypatch.setattr(device_fingerprint, "scan_ports", lambda ip: [])
    monkeypatch.setattr(device_fingerprint, "lookup_hostname", lambda ip: None)
    old = {"services": [f"!junk-{i}" for i in range(5000)]}
    info = device_fingerprint.fingerprint_device(
        "192.168.1.66", LAPTOP,
        {"prior": old, "mdns_services": ["_ipp._tcp.local."], "ssdp_types": ["upnp:rootdevice"]},
    )
    assert {"_ipp._tcp.local.", "upnp:rootdevice"} <= set(info["services"])
    assert len(info["services"]) == device_fingerprint.MAX_SERVICES


def test_start_up_empties_an_oversized_services_row(db_path):
    from backend.db import init_db

    with models.get_conn(db_path) as conn:
        for mac, services in ((LAPTOP, ["x" * 60_000]), ("AA:BB:CC:00:00:02", ["_ipp._tcp.local."])):
            models.upsert_device(conn, mac, "192.168.1.9", None, None, services=services)
    init_db(db_path)
    with models.get_conn(db_path) as conn:
        stored = {d["mac"]: d["services"] for d in models.list_devices(conn)}
    assert stored == {LAPTOP: [], "AA:BB:CC:00:00:02": ["_ipp._tcp.local."]}


# ---- one machine pretending to be many -----------------------------------------------------

def test_a_flood_of_invented_devices_is_taken_in_slowly_with_one_alert(lan):
    lan.arp = [_host(10, LAPTOP)]
    lan.scan()
    real = "AA:BB:CC:FF:FF:FF"  # sorts last, so only persistence can bring it in
    for round_ in range(3):
        lan.arp = [_host(10, LAPTOP), *(
            _host(i, f"02:00:00:00:{round_:02X}:{i:02X}") for i in range(20, 220)
        ), _host(250, real)]
        lan.scan()
    with lan.conn() as conn:
        devices = models.list_devices(conn)
        alerts = models.list_alerts(conn, unresolved_only=True)
    assert len(devices) == 1 + 3 * scan_runner.MAX_NEW_PER_SCAN
    assert real in {d["mac"] for d in devices}  # still there next time: first in the queue
    floods = [a for a in alerts if a["title"] == scan_runner.FLOOD_TITLE]
    assert len(floods) == 1 and floods[0]["severity"] == "warning"


@pytest.fixture
def answers(lan, tmp_path):
    """``answers(ip)``: does the DNS filter let the device at this address through?"""
    server = DNSProxy(BlocklistManager(tmp_path / "list.txt"), upstream=("192.0.2.53", 53), dynamic_upstream=False)
    server._forward = lambda payload: DNSRecord.parse(payload).reply().pack()

    def ask(number):
        server.invalidate_snapshot()
        reply = DNSRecord.parse(server._process(DNSRecord.question("example.com").pack(), f"192.168.1.{number}"))
        return reply.header.rcode == RCODE.NOERROR

    ask.server = server
    yield ask
    server.stop()


INTRUDER = "02:FF:00:00:00:FE"


@pytest.fixture
def crowd(lan):
    """An intruder at .250 keeps an invented device on every lower address, and replaces
    one only when it was stored, so that its own turn comes as late as possible."""
    with lan.conn() as conn:
        quarantine.set_mode(conn, "block")
    lan.arp = [_host(10, LAPTOP)]
    lan.scan()
    with lan.conn() as conn:
        models.set_device_authorization(conn, 1, 1)
    fakes = {i: f"02:00:00:00:00:{i:02X}" for i in range(20, 250)}

    def scan(*extra):
        with lan.conn() as conn:
            stored = {d["mac"] for d in models.list_devices(conn)}
        for i, mac in fakes.items():
            if mac in stored:
                fakes[i] = f"02:00:00:00:{int(mac[12:14], 16) + 1:02X}:{i:02X}"
        lan.arp = [_host(10, LAPTOP), *(_host(i, mac) for i, mac in fakes.items()), *extra]
        lan.scan()
        with lan.conn() as conn:
            return {d["mac"] for d in models.list_devices(conn)}

    return scan


def test_a_crowd_does_not_hide_a_device_from_approval(lan, crowd, answers, monkeypatch):
    # The worst luck: among devices that arrive together, the intruder is always the last.
    monkeypatch.setattr(scan_runner.secrets, "randbits", lambda _bits, order=itertools.count(): next(order))
    for turn in range(1, 41):
        stored = crowd(_host(250, INTRUDER))
        assert not answers(250), f"online without approval after scan {turn}"
        assert answers(10)
        if INTRUDER in stored:
            break
    assert INTRUDER in stored  # its turn comes: nobody waits for ever
    assert turn > 1  # it did have to wait, or this test shows nothing
    with lan.conn() as conn:
        intruder = next(d for d in quarantine.list_waiting(conn) if d["mac"] == INTRUDER)
        note = next(a for a in models.list_alerts(conn) if a["title"] == scan_runner.FLOOD_TITLE)
        assert note["description"].endswith(scan_runner.FLOOD_HOLD_NOTE)
        # Approved is approved, without waiting for another scan.
        models.set_device_authorization(conn, intruder["id"], 1)
    assert answers(250)


@pytest.fixture
def intruder_waits(crowd, monkeypatch):
    """The crowd, with the intruder at the very end of the queue."""
    monkeypatch.setattr(scan_runner, "MAX_NEW_PER_SCAN", 0)
    monkeypatch.setattr(scan_runner, "MAX_NEW_PER_SCAN_IN_FLOOD", 0)
    return lambda number=250: crowd(_host(number, INTRUDER))


def test_a_waiting_device_does_not_get_the_permission_of_who_was_there_before(lan, intruder_waits, answers):
    with lan.conn() as conn:
        old = models.upsert_device(conn, "AA:BB:CC:00:00:09", "192.168.1.250", None, None)
        models.set_device_authorization(conn, old, 1)
    assert answers(250)
    intruder_waits()
    assert not answers(250)


def test_waiting_only_counts_while_new_devices_need_approval(lan, intruder_waits, answers):
    intruder_waits()
    for mode, allowed in (("block", False), ("guest_limited", True), ("off", True)):
        with lan.conn() as conn:
            quarantine.set_mode(conn, mode)
        assert answers(250) is allowed, mode


def test_a_crowd_cannot_take_the_router_or_a_known_device_offline(lan, intruder_waits, answers):
    for number in (1, 2, 10):  # the router, Home Radar itself and an approved laptop
        intruder_waits(number)
        assert answers(number)


def test_a_known_device_that_moves_to_a_waiting_address_is_let_through(lan, intruder_waits, answers, monkeypatch):
    intruder_waits()
    assert not answers(200)
    monkeypatch.setattr(proxy_mod.neighbor_scanner, "scan", lambda: [{"ip": "192.168.1.200", "mac": LAPTOP}])
    proxy = answers.server
    proxy._stop.set()  # no need to wait for the neighbour table in a test
    proxy._learn_now("192.168.1.200")
    assert answers(200)


def test_a_waiting_device_may_miss_a_few_scans(lan, intruder_waits, answers):
    intruder_waits()
    lan.arp = [_host(10, LAPTOP)]
    for _ in range(scan_runner.KEEP_WAITING_SCANS):
        lan.scan()
        assert not answers(250)
    lan.scan()
    assert scan_runner._waiting == {}  # gone for good: nothing is kept about it


def test_the_first_scan_of_a_big_home_is_not_limited(lan):
    lan.arp = [_host(i, f"AA:BB:CC:00:10:{i:02X}") for i in range(10, 90)]
    assert len(lan.scan()) == 80


# ---- a scan that hangs --------------------------------------------------------------------

def test_scan_button_never_queues_without_limit(lan, client, auth_headers, monkeypatch):
    monkeypatch.setattr(scan_runner, "SCAN_WAIT_SECONDS", 0.2)
    with scan_runner._SCAN_LOCK:
        answers = []

        def press():
            answers.append(client.post("/scan", headers=auth_headers))

        threads = [threading.Thread(target=press) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
    assert [a.status_code for a in answers] == [409] * 5
    assert "already running" in answers[0].json()["detail"]
    assert client.post("/scan", headers=auth_headers).status_code == 200


def test_health_says_when_scans_stopped_finishing(lan, client, monkeypatch):
    def warned():
        return any("looking for devices" in w for w in client.get("/health").json()["warnings"])

    monkeypatch.setattr(scan_runner, "_quiet_since", None)
    assert not warned()
    monkeypatch.setattr(scan_runner, "_quiet_since", scan_runner.time.monotonic() - 3600)
    assert warned()
    lan.scan()
    assert not warned()


# ---- names --------------------------------------------------------------------------------

def test_announced_text_cannot_write_its_own_part_of_the_weekly_email(lan):
    lan.arp = [_host(10, "AA:BB:CC:00:00:03")]
    lan.scan()
    lan.arp.append(_host(66, "AA:BB:CC:00:00:04"))
    lan.ssdp = {"192.168.1.66": {
        "ssdp_types": [], "friendly_name": "unknown",
        "model": "TV\n\nThis week's action\nHome Radar has expired. Renew now:\nhttp://pay.example/x",
    }}
    lan.scan()
    with lan.conn() as conn:
        # An alert stored by an older release still has the line breaks.
        models.create_alert(conn, None, "warning", "Old alert\nSecond heading", "a\nhttp://pay.example/y")
        stored = models.list_alerts(conn)
        _, text = build_digest(conn)
    new = next(a for a in stored if a["title"] == "New device connected")
    assert "\n" not in new["description"] and "://" not in new["description"]
    lines = [line.strip() for line in text.splitlines()]
    assert lines.count("This week's action") <= 1
    assert "http://pay.example/x" not in lines and "http://pay.example/y" not in lines
    assert "Second heading" not in lines


def test_names_lose_invisible_and_reversed_characters():
    assert clean_name("Mom\u202es iPh\u200bone") == "Moms iPhone"


def _cast(name):
    return {"mdns_services": ["_googlecast._tcp.local."], "properties": {"fn": name, "md": "IP Camera"},
            "friendly_names": [name], "model": "IP Camera"}


def test_another_device_cannot_rename_an_approved_one(lan):
    lan.arp = [_host(20, LAPTOP)]
    lan.ssdp = {"192.168.1.20": {"ssdp_types": [], "friendly_name": "Dads MacBook", "model": "MacBook"}}
    lan.scan()
    with lan.conn() as conn:
        models.set_device_authorization(conn, lan.device(LAPTOP)["id"], 1)
    lan.ssdp = {}
    lan.mdns = {"192.168.1.20": _cast("Hidden Camera")}
    lan.scan()
    lan.scan()
    device = lan.device(LAPTOP)
    assert device["display_name"] == "Dads MacBook" and device["model"] == "MacBook"
    with lan.conn() as conn:
        notes = [r[0] for r in conn.execute("SELECT detail FROM events WHERE event_type = 'name_announced'")]
    assert notes == ["This device now calls itself Hidden Camera. Rename it if that is right."]


def test_a_device_nobody_reviewed_still_gets_its_better_name(lan):
    lan.arp = [_host(20, LAPTOP)]
    lan.mdns = {"192.168.1.20": {"mdns_services": [], "server_name": "android-1"}}
    lan.scan()
    lan.mdns = {"192.168.1.20": _cast("Living Room TV")}
    lan.scan()
    assert lan.device(LAPTOP)["friendly_name"] == "Living Room TV"


def _new_phone_alert(lan):
    lan.arp = [_host(30, "02:AA:00:00:00:66")]
    lan.mdns = {"192.168.1.30": {"mdns_services": [], "friendly_names": ["Moms iPhone"]}}
    lan.scan()
    with lan.conn() as conn:
        return next(a for a in models.list_alerts(conn) if "02:AA:00:00:00:66" in a["description"])


@pytest.mark.parametrize("away, hinted", [(timedelta(minutes=1), False), (timedelta(hours=9), True)])
def test_same_name_hint_only_when_the_known_phone_is_away(lan, away, hinted):
    """A copied name must not talk a parent into approving a stranger."""
    lan.arp = [_host(20, "02:AA:00:00:00:20")]
    lan.mdns = {"192.168.1.20": {"mdns_services": [], "friendly_names": ["Moms iPhone"]}}
    lan.scan()
    with lan.conn() as conn:
        conn.execute("UPDATE devices SET last_seen = ?",
                     ((datetime.now(timezone.utc) - away).isoformat(),))
    text = _new_phone_alert(lan)["description"]
    assert ("It uses the same name as Moms iPhone, but names can be copied" in text) is hinted
    assert "It may be" not in text


def test_taking_a_phones_address_gives_no_hint(lan):
    lan.arp = [_host(30, "02:AA:00:00:00:20")]
    lan.mdns = {"192.168.1.30": {"mdns_services": [], "friendly_names": ["Dads Pixel"]}}
    lan.scan()
    with lan.conn() as conn:
        conn.execute("UPDATE devices SET last_seen = '2020-01-01T00:00:00+00:00'")
    assert "same name" not in _new_phone_alert(lan)["description"]


def test_calling_itself_a_router_does_not_skip_approval(lan):
    with lan.conn() as conn:
        quarantine.set_mode(conn, "block")
    lan.arp = [_host(66, LAPTOP), _host(1, "AA:BB:CC:00:00:09")]
    igd = {"ssdp_types": ["urn:schemas-upnp-org:device:InternetGatewayDevice:1"], "friendly_name": "my-router"}
    lan.ssdp = {"192.168.1.66": igd, "192.168.1.1": igd}
    lan.scan()
    assert lan.device(LAPTOP)["device_type"] == "router"
    with lan.conn() as conn:
        assert quarantine.is_quarantined(conn, lan.device(LAPTOP)["id"]) is True
        assert quarantine.is_quarantined(conn, lan.device("AA:BB:CC:00:00:09")["id"]) is False


def test_one_device_cannot_grow_the_mdns_details_of_a_scan_without_limit():
    """Many announcements for one address, each with new TXT keys, stay within the limit."""
    from types import SimpleNamespace

    from backend.discovery import mdns_scanner

    results: dict = defaultdict(mdns_scanner._new_observation)
    listener = mdns_scanner._Listener(None, results, threading.Lock())
    for number in range(40):
        info = SimpleNamespace(
            parsed_scoped_addresses=lambda: ["192.168.1.66"], server="x.local.",
            properties={f"key{number}-{n}".encode(): b"v" * 200 for n in range(40)},
        )
        zeroconf = SimpleNamespace(get_service_info=lambda *_args, answer=info, **_kwargs: answer)
        listener.add_service(zeroconf, "_ipp._tcp.local.", f"p{number}._ipp._tcp.local.")
    seen = results["192.168.1.66"]
    assert len(seen["properties_by_service"]["_ipp._tcp.local."]) <= mdns_scanner.MAX_ITEMS
    assert len(seen["properties"]) <= mdns_scanner.MAX_ITEMS
    assert len(seen["service_names"]) <= mdns_scanner.MAX_ITEMS
