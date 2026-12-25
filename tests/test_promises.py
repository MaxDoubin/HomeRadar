"""What Home Radar says must be what it does.

"Test my protection" and "Is this website blocked?" are checked here against a REAL
filter: real sockets, real blocked replies and an upstream that answers like the internet.
"""
from __future__ import annotations

import json
import socket
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from dnslib import A, CNAME, EDNS0, DNSRecord, QTYPE, RCODE, RR, SOA

from backend import config, services
from backend.db import models
from backend.dns import allowlist, categories as cat, category_lists, safesearch
from backend.dns.blocklists import BlocklistManager
from backend.dns.category_lists import CategoryManager
from backend.dns.proxy import DNSProxy, is_own_block

ALIASES = {
    "cloaked.example": "ads.example",
    "trap.example": "malware.example",
    "news.example": "cdn.news-host.example",
}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Internet:
    """A loopback upstream. ``mode``: normal | missing | sinkhole | silent."""

    def __init__(self):
        self.mode = "normal"
        self.delay = 0.0
        self.asked: list[str] = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self._stop = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def answer(self, data: bytes) -> bytes | None:
        request = DNSRecord.parse(data)
        name = str(request.q.qname).rstrip(".").lower()
        self.asked.append(name)
        reply = request.reply()
        if self.mode == "silent":
            return None
        if self.mode == "missing" and name != "example.com":
            reply.header.rcode = RCODE.NXDOMAIN
            reply.add_auth(RR("example", QTYPE.SOA, rdata=SOA("ns.example.", "h.example.", (1, 2, 3, 4, 5))))
            return reply.pack()
        address = "0.0.0.0" if self.mode == "sinkhole" and name != "example.com" else "203.0.113.9"
        target = ALIASES.get(name)
        if target:
            reply.add_answer(RR(request.q.qname, QTYPE.CNAME, rdata=CNAME(target), ttl=60))
        reply.add_answer(RR(target or request.q.qname, QTYPE.A, rdata=A(address), ttl=60))
        return reply.pack()

    def _run(self):
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(4096)
            except OSError:
                continue
            answer = self.answer(data)
            time.sleep(self.delay)
            if answer:
                self.sock.sendto(answer, addr)

    def close(self):
        self._stop.set()


@pytest.fixture
def home(patched_db, tmp_path, monkeypatch):
    """A serving filter with a community list, a dangerous list and a few categories."""
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(config, "DNS_HOST", "127.0.0.1")
    monkeypatch.setattr(config, "DNS_PORT", _free_port())
    monkeypatch.setattr(config, "DNS_TIMEOUT_SECONDS", 0.6)
    lists = BlocklistManager(tmp_path / "blocklist.txt")
    lists.replace({"ads.example", "tracker.example"})
    kinds = CategoryManager(tmp_path / "categories")
    kinds.replace(cat.THREAT, {"malware.example", "phish.example"})
    monkeypatch.setattr(services, "blocklists", lists)
    monkeypatch.setattr(services, "categories", kinds)
    internet = Internet()
    proxy = DNSProxy(lists, host="127.0.0.1", port=config.DNS_PORT,
                     upstream=("127.0.0.1", internet.port), dynamic_upstream=False, categories=kinds)
    monkeypatch.setattr(services, "dns_proxy", proxy)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    deadline = time.monotonic() + 5
    while proxy.listener_status()["udp"] != "listening" and time.monotonic() < deadline:
        time.sleep(0.01)
    yield type("Home", (), {"proxy": proxy, "internet": internet, "lists": lists, "kinds": kinds, "db": patched_db})
    proxy.stop()
    internet.close()


def _self_test(client, headers) -> dict:
    response = client.post("/protection/self-test", headers=headers)
    assert response.status_code == 200
    return response.json()


# ---- "Test my protection" ----------------------------------------------------

def test_a_real_block_passes_the_self_test(home, client, auth_headers):
    body = _self_test(client, auth_headers)
    assert body["blocked_test"] == {
        "name": "ads.example", "passed": True, "detail": "A known bad website was blocked."}
    assert body["ok"] is True
    assert "ads.example" not in home.internet.asked


def test_the_dangerous_list_alone_can_prove_blocking(home, client, auth_headers):
    """Ad blocking switched off is a choice, not a failure, while dangerous sites are blocked."""
    with models.get_conn(home.db) as conn:
        category_lists.save_household_choice(conn, cat.ADS_TRACKERS, False)
    body = _self_test(client, auth_headers)
    assert body["ok"] is True and body["blocked_test"]["name"] == "malware.example"


def test_an_allowed_listed_site_is_not_used_as_proof(home, client, auth_headers):
    allowlist.add("ads.example", "household")
    body = _self_test(client, auth_headers)
    assert body["ok"] is True and body["blocked_test"]["name"] == "tracker.example"


def test_everything_listed_is_allowed(home, client, auth_headers):
    home.kinds.replace(cat.THREAT, set())
    with models.get_conn(home.db) as conn:
        category_lists.save_household_choice(conn, cat.ADS_TRACKERS, False)
    blocked = _self_test(client, auth_headers)["blocked_test"]
    assert blocked["passed"] is False and blocked["name"] is None
    assert "Your settings allow" in blocked["detail"]


def test_no_list_loaded(home, client, auth_headers):
    home.kinds.replace(cat.THREAT, set())
    home.lists._domains = set()
    body = _self_test(client, auth_headers)
    assert body["allowed_test"]["passed"] is True and body["ok"] is False
    assert "no blocklist loaded" in body["blocked_test"]["detail"]


def test_protection_off_asks_nothing(home, client, auth_headers, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    body = _self_test(client, auth_headers)
    assert body["ok"] is False and "turned off" in body["summary"]
    assert home.internet.asked == []


@pytest.mark.parametrize("mode", ["missing", "sinkhole"])
def test_a_block_by_somebody_else_is_not_credited_to_us(home, client, auth_headers, monkeypatch, mode):
    """Another DNS service answers on our port: its 'no' must not look like our 'no'."""
    home.internet.mode = mode
    monkeypatch.setattr(config, "DNS_PORT", home.internet.port)
    body = _self_test(client, auth_headers)
    assert body["allowed_test"]["passed"] is True
    assert body["blocked_test"]["passed"] is False and body["ok"] is False
    assert "wasn't Home Radar that stopped it" in body["blocked_test"]["detail"]


def test_an_unfiltered_answer_is_reported_as_not_blocked(home, client, auth_headers, monkeypatch):
    monkeypatch.setattr(config, "DNS_PORT", home.internet.port)
    body = _self_test(client, auth_headers)
    assert body["ok"] is False and "NOT blocked" in body["blocked_test"]["detail"]


def test_wrong_port_says_so_quickly(home, client, auth_headers, monkeypatch):
    wrong = _free_port()
    monkeypatch.setattr(config, "DNS_PORT", wrong)
    body = _self_test(client, auth_headers)
    assert body["ok"] is False
    for part in ("allowed_test", "blocked_test"):
        assert body[part]["detail"] == (
            "The filter isn't answering on this computer. Restart Home Radar, then try again.")
    assert "isn't answering" in body["summary"]


def test_a_slow_internet_is_not_blamed_on_the_filter(home, client, auth_headers):
    """The internet never answers: blocking still passes, and the advice is about the internet."""
    home.internet.mode = "silent"
    body = _self_test(client, auth_headers)
    assert body["blocked_test"]["passed"] is True
    assert body["allowed_test"]["passed"] is False
    assert "internet connection" in body["allowed_test"]["detail"]


def test_a_slow_but_working_internet_passes(home, client, auth_headers):
    home.internet.delay = 0.35
    assert _self_test(client, auth_headers)["ok"] is True


def test_a_pause_on_this_machine_is_named_as_the_cause(home, client, auth_headers):
    with models.get_conn(home.db) as conn:
        device = models.upsert_device(conn, "02:00:00:00:00:99", "127.0.0.1", "homeradar", None)
        models.set_device_policy(conn, device, internet_enabled=False)
    body = _self_test(client, auth_headers)
    assert body["allowed_test"]["passed"] is False
    assert "Home Radar blocked this normal website itself" in body["allowed_test"]["detail"]


# ---- every kind of blocked reply carries the mark -----------------------------

def _policy(conn, device, **values):
    models.set_device_policy(conn, device, **values)


@pytest.mark.parametrize("edns", [False, True])
@pytest.mark.parametrize("kind", ["ads", "threat", "category", "custom", "paused", "bedtime",
                                  "blocked", "quarantine", "bypass", "alias"])
def test_every_blocking_style_is_recognised(home, kind, edns):
    names = {"ads": "ads.example", "threat": "malware.example", "category": "tiktok.com",
             "custom": "homework-thief.example", "bypass": "use-application-dns.net",
             "alias": "cloaked.example"}
    with models.get_conn(home.db) as conn:
        device = models.upsert_device(conn, "02:00:00:00:00:01", "192.168.1.20", "tablet", None)
        if kind == "category":
            category_lists.set_device_mode(conn, device, cat.SOCIAL, "on")
        elif kind == "custom":
            _policy(conn, device, blocked_domains=["homework-thief.example"])
        elif kind == "paused":
            _policy(conn, device, internet_enabled=False)
        elif kind == "bedtime":
            _policy(conn, device, block_start="00:00", block_end="23:59:59")
        elif kind == "blocked":
            conn.execute("UPDATE devices SET is_authorized = 2 WHERE id = ?", (device,))
        elif kind == "quarantine":
            models.set_settings(conn, {"quarantine_mode": "block"})
            conn.execute("INSERT INTO device_quarantine (device_id, quarantined, quarantined_at)"
                         " VALUES (?, 1, ?)", (device, models._now()))
        elif kind == "bypass":
            models.set_settings(conn, {"block_bypass_canaries": "true"})
    question = DNSRecord.question(names.get(kind, "example.org"))
    if edns:
        question.add_ar(EDNS0(udp_len=1232))
    reply = DNSRecord.parse(home.proxy._process(question.pack(), "192.168.1.20"))
    assert is_own_block(reply)
    if edns:  # either mark is enough: some software strips the other one
        reply.auth = []
        assert is_own_block(reply)


def test_other_answers_never_carry_the_mark(home):
    home.internet.mode = "missing"
    missing = DNSRecord.parse(home.proxy._process(DNSRecord.question("gone.example").pack(), "192.168.1.20"))
    assert missing.header.rcode == RCODE.NXDOMAIN and not is_own_block(missing)
    home.internet.mode = "normal"
    fine = DNSRecord.parse(home.proxy._process(DNSRecord.question("fine.example").pack(), "192.168.1.20"))
    assert fine.rr and not is_own_block(fine)
    # Another filter's "Blocked" (the same standard code, its own words) is not ours either.
    from dnslib import EDNSOption

    other = DNSRecord.question("ads.example").reply()
    other.header.rcode = RCODE.NXDOMAIN
    other.add_ar(EDNS0(udp_len=1232, opts=[EDNSOption(15, b"\x00\x0fBlocked")]))
    assert not is_own_block(DNSRecord.parse(other.pack()))


# ---- "Is this website blocked?" -----------------------------------------------

NAMES = [
    "example.org", "ads.example", "sub.tracker.example", "malware.example", "tiktok.com",
    "instagram.com", "draftkings.com", "homework-thief.example", "school.example",
    "use-application-dns.net", "dns.google", "www.google.com", "www.youtube.com",
    "cloaked.example", "trap.example", "news.example", "printer.home", "allowed-trap.example",
]
ALIASES["allowed-trap.example"] = "malware.example"


def _build_household(conn) -> dict[str, int | None]:
    """One device per way the filter can treat a device differently."""
    ids: dict[str, int | None] = {"nobody": None}

    def add(name: str) -> int:
        number = len(ids)
        ids[name] = models.upsert_device(
            conn, f"02:00:00:00:01:{number:02X}", f"192.168.1.{100 + number}", name, None)
        return ids[name]

    now = datetime.now(timezone.utc)
    add("plain")
    category_lists.set_device_mode(conn, add("no social media"), cat.SOCIAL, "on")
    category_lists.set_device_mode(conn, add("ads allowed"), cat.ADS_TRACKERS, "off")
    category_lists.set_device_mode(conn, add("may gamble"), cat.GAMBLING, "off")
    _policy(conn, add("own rules"), blocked_domains=["homework-thief.example"],
            allowed_domains=["school.example", "ads.example", "tiktok.com"])
    _policy(conn, add("paused"), internet_enabled=False)
    paused = add("paused for an hour")
    models.set_device_policy(conn, paused)
    conn.execute("UPDATE device_policies SET paused_until = ? WHERE device_id = ?",
                 ((now + timedelta(hours=1)).isoformat(), paused))
    _policy(conn, add("bedtime"), block_start="00:00", block_end="23:59:59",
            allowed_domains=["school.example"])
    weekly = add("weekly bedtime")
    models.set_device_policy(conn, weekly)
    conn.execute("UPDATE device_policies SET school_start='00:00', school_end='23:59:59',"
                 " weekend_start='00:00', weekend_end='23:59:59' WHERE device_id = ?", (weekly,))
    conn.execute("UPDATE devices SET is_authorized = 2 WHERE id = ?", (add("blocked"),))
    for name, until in (("waiting", None), ("guest", now + timedelta(hours=2)),
                        ("guest pass over", now - timedelta(hours=2))):
        conn.execute(
            "INSERT INTO device_quarantine (device_id, quarantined, quarantined_at, guest_pass_until)"
            " VALUES (?, 1, ?, ?)", (add(name), now.isoformat(), until and until.isoformat()))
    conn.execute("INSERT INTO device_safesearch_overrides (device_id, safesearch, youtube_restricted)"
                 " VALUES (?, 0, 'strict')", (add("own SafeSearch"),))
    return ids


def _what_happens(home, address: str, name: str) -> tuple[str, str | None]:
    reply = DNSRecord.parse(home.proxy._process(DNSRecord.question(name).pack(), address))
    with models.get_conn(home.db) as conn:
        logged = conn.execute("SELECT was_blocked, block_category FROM traffic_logs ORDER BY id DESC LIMIT 1").fetchone()
    if is_own_block(reply):
        assert logged["was_blocked"]
        return "blocked", logged["block_category"]
    first = reply.rr[0]
    safe_hosts = {safesearch.YOUTUBE_STRICT, safesearch.YOUTUBE_MODERATE, "forcesafesearch.google.com"}
    if first.rtype == QTYPE.CNAME and str(first.rdata).rstrip(".") in safe_hosts:
        return "safe", None
    return "opens", None


@pytest.mark.parametrize("settings", [
    {},
    {"quarantine_mode": "block", "block_bypass_canaries": "true", "block_public_doh": "true",
     "safesearch_enabled": "true", "youtube_restricted": "moderate",
     "dns_categories": {cat.GAMBLING: True}},
    {"quarantine_mode": "guest_limited", "dns_categories": {cat.ADS_TRACKERS: False}},
], ids=["defaults", "strict", "ads allowed, guests limited"])
def test_the_website_check_says_what_really_happens(home, client, settings):
    with models.get_conn(home.db) as conn:
        ids = _build_household(conn)
        values = dict(settings)
        kinds = values.pop("dns_categories", None)
        values["custom_dns_records"] = json.dumps({"printer.home": "192.168.1.9"})
        if kinds:
            values[category_lists.SETTING_KEY] = json.dumps(kinds)
        models.set_settings(conn, values)
        addresses = {name: (conn.execute("SELECT ip FROM devices WHERE id = ?", (device,)).fetchone()[0]
                            if device else "192.168.1.250") for name, device in ids.items()}
    allowlist.add("allowed-trap.example", "household")
    allowlist.add("instagram.com", "device", ids["no social media"])
    wrong, seen = [], set()
    for who, device in ids.items():
        for name in NAMES:
            params = {"domain": name} | ({"device_id": device} if device else {})
            said = client.get("/dns/check", params=params).json()
            claim = ("blocked", said["category"]) if said["blocked"] else (
                "safe" if said["safe_version"] else "opens", None)
            real = _what_happens(home, addresses[who], name)
            seen.add(real)
            if claim != real:
                wrong.append((who, name, claim, real))
    assert wrong == []
    assert {("opens", None), ("blocked", cat.THREAT), ("blocked", cat.POLICY)} <= seen
    if settings.get("quarantine_mode") == "block":
        assert {("safe", None), ("blocked", cat.QUARANTINE), ("blocked", cat.BYPASS),
                ("blocked", cat.GAMBLING), ("blocked", cat.SOCIAL)} <= seen


def test_check_explains_a_site_that_forwards_to_a_blocked_one(home, client, auth_headers):
    ads = client.get("/dns/check", params={"domain": "cloaked.example"}).json()
    assert ads["blocked"] and ads["redirects_to"] == "ads.example" and ads["overridable"]
    allowed = client.post("/dns/allow", json={"domain": "cloaked.example"}, headers=auth_headers)
    assert allowed.status_code == 201
    assert client.get("/dns/check", params={"domain": "cloaked.example"}).json()["blocked"] is False

    trap = client.get("/dns/check", params={"domain": "trap.example"}).json()
    assert trap["blocked"] and trap["redirects_to"] == "malware.example"
    assert trap["overridable"] is False and "won't help" in trap["explanation"]


def test_check_is_open_about_protection_being_off(home, client, monkeypatch):
    assert client.get("/dns/check", params={"domain": "ads.example"}).json()["protection_on"] is True
    monkeypatch.setattr(services, "dns_proxy", None)
    off = client.get("/dns/check", params={"domain": "malware.example"}).json()
    assert off["protection_on"] is False
    assert off["blocked"] is True and off["category"] == cat.THREAT  # what would happen


def test_check_works_when_the_internet_does_not(home, client):
    home.internet.mode = "silent"
    said = client.get("/dns/check", params={"domain": "example.org"}).json()
    assert said["blocked"] is False and said["redirects_to"] is None


# ---- an address that changes hands ---------------------------------------------

def _ips(conn) -> dict[str, str | None]:
    return {row["hostname"]: row["ip"] for row in conn.execute("SELECT hostname, ip FROM devices")}


def test_a_new_device_gets_its_own_rules_not_the_old_owners(home, client):
    with models.get_conn(home.db) as conn:
        old = models.upsert_device(conn, "02:00:00:00:02:01", "192.168.1.30", "old tablet", None)
        _policy(conn, old, internet_enabled=False)
        new = models.upsert_device(conn, "02:00:00:00:02:02", "192.168.1.30", "work laptop", None)
        assert _ips(conn) == {"old tablet": None, "work laptop": "192.168.1.30"}
    assert _what_happens(home, "192.168.1.30", "example.org") == ("opens", None)
    home.proxy._process(DNSRecord.question("malware.example").pack(), "192.168.1.30")
    with models.get_conn(home.db) as conn:
        assert {row[0] for row in conn.execute("SELECT DISTINCT device_id FROM traffic_logs")} == {new}
        assert [row[0] for row in conn.execute("SELECT device_id FROM alerts WHERE alert_key LIKE 'blocked-dns:%'")] == [new]
        # The old tablet comes back somewhere else: its own pause comes back with it.
        models.upsert_device(conn, "02:00:00:00:02:01", "192.168.1.31", None, None)
        assert _ips(conn) == {"old tablet": "192.168.1.31", "work laptop": "192.168.1.30"}
    assert _what_happens(home, "192.168.1.31", "example.org")[0] == "blocked"
    assert client.get("/devices").status_code == 200


@pytest.mark.parametrize("newest_first", [True, False])
def test_two_rows_with_one_address_from_an_older_version(home, newest_first):
    """Databases from before this fix can still hold the address twice."""
    with models.get_conn(home.db) as conn:
        first = models.upsert_device(conn, "02:00:00:00:03:01", "192.168.1.40", "first", None)
        second = models.upsert_device(conn, "02:00:00:00:03:02", "192.168.1.41", "second", None)
        current, gone = (first, second) if newest_first else (second, first)
        conn.execute("UPDATE devices SET ip = '192.168.1.40'")
        conn.execute("UPDATE devices SET last_seen = '2026-01-02T00:00:00+00:00' WHERE id = ?", (current,))
        conn.execute("UPDATE devices SET last_seen = '2026-01-01T00:00:00+00:00' WHERE id = ?", (gone,))
        _policy(conn, gone, internet_enabled=False)
        assert models.find_device_by_ip(conn, "192.168.1.40")["id"] == current
        assert models.devices_by_ip(models.list_devices(conn))["192.168.1.40"]["id"] == current
    assert _what_happens(home, "192.168.1.40", "example.org") == ("opens", None)


def _new_scan(monkeypatch, *, arp=(), neighbors=()):
    """One discovery round over these sources, with replies finishing in any order."""
    from backend.discovery import scan_runner

    monkeypatch.setattr(config, "LAN_SUBNET", "192.168.1.0/24")
    monkeypatch.setattr(scan_runner, "arp_scan", lambda **_: [dict(host) for host in arp])
    monkeypatch.setattr(scan_runner, "neighbor_scan", lambda: [dict(host) for host in neighbors])
    monkeypatch.setattr(scan_runner, "mdns_discover", dict)
    monkeypatch.setattr(scan_runner, "ssdp_discover", dict)
    # The order replies finish in must not matter: hand them over as a race would, both ways.
    monkeypatch.setattr(
        scan_runner,
        "fingerprint_device",
        lambda ip, mac, seen: {
            "ip": ip,
            "mac": mac,
            "hostname": None,
            "vendor": None,
            "model": None,
            "device_type": "phone",
            "confidence": 0.5,
            "open_ports": [],
            "services": [],
            "discovery_sources": seen["sources"],
            "fingerprint": {},
            "full_scan": True,
            "mac_randomized": True,
        },
    )
    return scan_runner


OLD_MAC, NEW_MAC = "02:00:00:00:02:01", "02:00:00:00:02:02"


@pytest.mark.parametrize("old_mac, new_mac", [(OLD_MAC, NEW_MAC), (NEW_MAC, OLD_MAC)])
@pytest.mark.parametrize("reverse", [False, True])
def test_an_old_cache_entry_never_keeps_the_address(home, monkeypatch, old_mac, new_mac, reverse):
    """ARP hears the new device on .30 while the system still remembers the old one there."""
    scan_runner = _new_scan(
        monkeypatch,
        arp=[{"ip": "192.168.1.30", "mac": new_mac, "source": "arp"}],
        neighbors=[{"ip": "192.168.1.30", "mac": old_mac, "state": "STALE"}],
    )
    ready = scan_runner.as_completed
    monkeypatch.setattr(
        scan_runner,
        "as_completed",
        lambda futures: sorted(ready(futures), key=list(futures).index, reverse=reverse),
    )
    with models.get_conn(home.db) as conn:
        old = models.upsert_device(conn, old_mac, "192.168.1.30", "old tablet", None)
        _policy(conn, old, internet_enabled=False)
        scan_runner.run_discovery_scan(conn)
        assert models.find_device_by_ip(conn, "192.168.1.30")["mac"] == new_mac
        assert models.get_device(conn, old)["ip"] is None
    assert _what_happens(home, "192.168.1.30", "example.org") == ("opens", None)


def test_two_devices_answering_on_one_address_are_both_kept(home, monkeypatch):
    """A real address clash: one of them gets it, always the same one, and none is lost."""
    clash = [{"ip": "192.168.1.30", "mac": mac, "source": "arp"} for mac in (OLD_MAC, NEW_MAC)]
    owners = set()
    for order in (clash, clash[::-1]):
        scan_runner = _new_scan(monkeypatch, arp=order)
        with models.get_conn(home.db) as conn:
            scan_runner.run_discovery_scan(conn)
            rows = {row["mac"]: row["ip"] for row in models.list_devices(conn)}
        assert set(rows) == {OLD_MAC, NEW_MAC}
        owners.add(tuple(mac for mac, ip in rows.items() if ip))
    assert owners in ({(OLD_MAC,)}, {(NEW_MAC,)})


def test_a_phone_with_a_new_private_address_is_still_recognised(home, monkeypatch):
    """Handing over the address must not lose the hint that this may be the same phone.

    The hint comes from the name the phone announces, not from the address: routers give
    old addresses to strangers (tests/test_hostile_devices.py)."""
    scan_runner = _new_scan(
        monkeypatch, arp=[{"ip": "192.168.1.30", "mac": NEW_MAC, "source": "arp"}]
    )
    seen_as = scan_runner.fingerprint_device
    monkeypatch.setattr(
        scan_runner, "fingerprint_device", lambda *seen: {**seen_as(*seen), "friendly_name": "Sofias iPhone"}
    )
    with models.get_conn(home.db) as conn:
        old = models.upsert_device(conn, OLD_MAC, "192.168.1.30", "Sofias iPhone", None)
        conn.execute(
            "UPDATE devices SET mac_randomized = 1, last_seen = '2026-01-01T00:00:00+00:00' WHERE id = ?",
            (old,),
        )
        scan_runner.run_discovery_scan(conn)
        assert models.get_device(conn, old)["ip"] is None
        alert = conn.execute(
            "SELECT description FROM alerts WHERE title = 'New device connected'"
        ).fetchone()
    assert "It uses the same name as Sofias iPhone" in alert["description"]


def test_an_address_that_moves_stays_in_both_histories(home):
    with models.get_conn(home.db) as conn:
        tablet = models.upsert_device(conn, OLD_MAC, "192.168.1.30", "tablet", None)
        laptop = models.upsert_device(conn, NEW_MAC, "192.168.1.30", "laptop", None)
        models.upsert_device(conn, OLD_MAC, "192.168.1.31", "tablet", None)
        models.upsert_device(conn, OLD_MAC, "192.168.1.31", "tablet", None)  # nothing new

        def history(device):
            return [
                row[0]
                for row in conn.execute(
                    "SELECT detail FROM events WHERE device_id = ? AND event_type = 'ip_changed' ORDER BY id",
                    (device,),
                )
            ]

        assert history(tablet) == [
            "192.168.1.30 -> none (now used by another device)",
            "none -> 192.168.1.31",
        ]
        assert history(laptop) == []


# ---- testing the protection is not a visit ---------------------------------------


def test_the_self_test_leaves_no_trace(home, client, auth_headers):
    """With ad blocking off it asks for a dangerous name. Nobody at home went there."""
    from backend.monitor.trust_scoring import refresh_device_trust

    with models.get_conn(home.db) as conn:
        computer = models.upsert_device(conn, "02:00:00:00:00:99", "127.0.0.1", "homeradar", None)
        category_lists.save_household_choice(conn, cat.ADS_TRACKERS, False)
        before = refresh_device_trust(conn, computer)
    body = _self_test(client, auth_headers)
    assert body["ok"] is True and body["blocked_test"]["name"] in {
        "malware.example",
        "phish.example",
    }
    home.proxy.flush_logs()
    with models.get_conn(home.db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0] == 0
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE alert_key LIKE 'blocked-dns:%'"
            ).fetchone()[0]
            == 0
        )
        after = refresh_device_trust(conn, computer)
        assert replace(after, computed_at=before.computed_at) == before
    # The very same lookup by a person still counts, also from this computer.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(5)
        sock.sendto(DNSRecord.question("malware.example").pack(), ("127.0.0.1", config.DNS_PORT))
        assert is_own_block(DNSRecord.parse(sock.recv(4096)))
    home.proxy.flush_logs()
    with models.get_conn(home.db) as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE alert_key LIKE 'blocked-dns:%'"
            ).fetchone()[0]
            == 1
        )


# ---- "Is this website blocked?" asked about the home -------------------------------


def test_a_check_for_the_home_names_the_devices_that_block_it(home, client, auth_headers):
    with models.get_conn(home.db) as conn:
        tablet = models.upsert_device(
            conn, "02:00:00:00:04:01", "192.168.1.50", "kids-tablet", None
        )
        _policy(conn, tablet, blocked_domains=["games.example"])
        night = models.upsert_device(conn, "02:00:00:00:04:02", "192.168.1.51", "console", None)
        _policy(conn, night, block_start="00:00", block_end="23:59:59")
        models.upsert_device(conn, "02:00:00:00:04:03", "192.168.1.52", "laptop", None)

    def check(name, device=None):
        params = {"domain": name} | ({"device_id": device} if device else {})
        return client.get("/dns/check", params=params).json()

    games = check("games.example")
    assert games["blocked"] is False
    assert {item["device_id"] for item in games["blocked_on"]} == {tablet, night}
    # The tablet has a rule about this very site; the console is simply at bedtime.
    assert {item["device_id"]: item["all_websites"] for item in games["blocked_on"]} == {
        tablet: False,
        night: True,
    }
    assert "kids-tablet" in {item["name"] for item in games["blocked_on"]}
    assert [item["device_id"] for item in check("example.org")["blocked_on"]] == [night]
    # A site that forwards to a listed one is looked up once and judged for everybody.
    assert check("ads.example")["blocked"] is True and check("ads.example")["blocked_on"] == []
    # Asked about one device, the answer is about that device alone.
    assert check("games.example", tablet)["blocked_on"] == []
    asleep = check("example.org", night)
    assert asleep["blocked"] is True and asleep["bedtime_until"] == "23:59"
    assert check("games.example", tablet)["bedtime_until"] is None


def test_a_check_for_the_home_names_the_devices_a_block_does_not_hold_for(
    home, client, auth_headers
):
    with models.get_conn(home.db) as conn:
        laptop = models.upsert_device(conn, "02:00:00:00:04:11", "192.168.1.61", "laptop", None)
        _policy(conn, laptop, allowed_domains=["ads.example"])
        paused = models.upsert_device(conn, "02:00:00:00:04:12", "192.168.1.62", "console", None)
        _policy(conn, paused, allowed_domains=["ads.example"], internet_enabled=False)
        phone = models.upsert_device(conn, "02:00:00:00:04:13", "192.168.1.63", "phone", None)
        models.upsert_device(conn, "02:00:00:00:04:14", "192.168.1.64", "tv", None)
    allowlist.add("ads.example", "device", phone, minutes=60)

    def check(name, device=None):
        params = {"domain": name} | ({"device_id": device} if device else {})
        return client.get("/dns/check", params=params).json()

    ads = check("ads.example")
    assert ads["blocked"] is True and ads["blocked_on"] == []
    # Not the paused console: its own rule does not help while it is paused.
    assert {(item["device_id"], item["name"]) for item in ads["open_on"]} == {
        (laptop, "laptop"),
        (phone, "phone"),
    }
    # The names given are the devices for which the filter really lets it through.
    for address, opens in (("61", True), ("62", False), ("63", True), ("64", False)):
        assert (_what_happens(home, f"192.168.1.{address}", "ads.example")[0] == "opens") is opens
    assert check("malware.example")["open_on"] == []
    assert check("example.org")["open_on"] == []  # not blocked at home: see blocked_on
    assert check("ads.example", paused)["open_on"] == []  # asked about one device only


def test_an_allowed_site_that_becomes_dangerous_is_blocked_again(home, client, auth_headers):
    """The exception the always-allowed list now names."""
    with models.get_conn(home.db) as conn:
        models.upsert_device(conn, "02:00:00:00:04:04", "192.168.1.60", "kid", None)
    assert (
        client.post(
            "/dns/allow", json={"domain": "school.example"}, headers=auth_headers
        ).status_code
        == 201
    )
    assert _what_happens(home, "192.168.1.60", "school.example") == ("opens", None)
    home.kinds.replace(cat.THREAT, {"school.example"})
    assert _what_happens(home, "192.168.1.60", "school.example") == ("blocked", cat.THREAT)
    entry = client.get("/dns/allow", headers=auth_headers).json()["household"][0]
    assert entry["blocked_as_dangerous"] is True
    confirmed = client.post(
        "/dns/allow",
        json={"domain": "school.example", "confirm_threat": True},
        headers=auth_headers,
    )
    assert confirmed.status_code == 201
    assert _what_happens(home, "192.168.1.60", "school.example") == ("opens", None)
    assert (
        client.get("/dns/allow", headers=auth_headers).json()["household"][0][
            "blocked_as_dangerous"
        ]
        is False
    )


def test_blocking_a_device_says_whether_protection_is_on(home, client, auth_headers, monkeypatch):
    with models.get_conn(home.db) as conn:
        device = models.upsert_device(conn, "02:00:00:00:04:05", "192.168.1.61", "stranger", None)

    def block():
        return client.patch(
            f"/devices/{device}/authorization", json={"state": 2}, headers=auth_headers
        ).json()

    assert block()["protection_on"] is True
    monkeypatch.setattr(services, "dns_proxy", None)
    off = block()
    assert off["protection_on"] is False and off["is_authorized"] == 2
