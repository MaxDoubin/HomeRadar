"""DNS: packets built to exhaust the server, reused addresses, and names that stay home."""
from __future__ import annotations

import struct

import pytest
from dnslib import DNSRecord, EDNS0, EDNSOption, QTYPE, RCODE

from backend.db import models
from backend.dns import proxy as proxy_mod
from backend.dns.blocklists import BlocklistManager
from backend.dns.proxy import DNSProxy, classify_request

CLIENT = "192.168.1.50"


@pytest.fixture
def proxy(patched_db, tmp_path):
    blocklists = BlocklistManager(tmp_path / "list.txt")
    server = DNSProxy(blocklists, upstream=("9.9.9.9", 53), dynamic_upstream=False)
    server.forwarded = []

    def forward(payload):
        server.forwarded.append(str(DNSRecord.parse(payload).q.qname).rstrip("."))
        return DNSRecord.parse(payload).reply().pack()

    server._forward = forward
    yield server
    server.stop()


def ask(proxy, name, qtype="A", client=CLIENT):
    answer = proxy._process(DNSRecord.question(name, qtype).pack(), client)
    return DNSRecord.parse(answer)


# ---- expensive packets --------------------------------------------------------------------

def _header(questions=1, answers=0, authority=0, additional=0):
    question = b"\x07example\x03com\x00\x00\x01\x00\x01"
    return struct.pack("!HHHHHH", 7, 0x0100, questions, answers, authority, additional) + question


@pytest.mark.parametrize("counts", [
    {"answers": 1}, {"authority": 200}, {"additional": 2}, {"questions": 2}, {"questions": 0},
])
def test_overloaded_packets_are_refused_before_parsing(monkeypatch, proxy, counts):
    """Hundreds of records with chained names cost the parser seconds, so it never sees them."""
    def parse(_payload):
        raise AssertionError("the parser was called")

    monkeypatch.setattr(proxy_mod.DNSRecord, "parse", parse)
    packet = _header(**counts) + b"\xc0\x0c" * 1500
    request, reply = classify_request(packet)
    assert request is None and reply[3] & 0xF == RCODE.FORMERR
    # Nor for clients outside the home, who get their refusal without any parsing.
    refused = proxy._process(packet, "8.8.8.8")
    assert refused[3] & 0xF == RCODE.REFUSED


def test_an_ordinary_query_with_edns_is_accepted():
    query = DNSRecord.question("example.com")
    query.add_ar(EDNS0(udp_len=1232))
    assert classify_request(query.pack())[0] is not None


# ---- who is at an address -----------------------------------------------------------------

def _device(conn, mac, last_seen, state):
    device_id = models.upsert_device(conn, mac, CLIENT, None, None)
    models.set_device_authorization(conn, device_id, state)
    conn.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (last_seen, device_id))
    return device_id


@pytest.mark.parametrize("old_state, new_state, rcode", [
    (2, 1, RCODE.NOERROR),   # a phone gets an address an old blocked tablet once had
    (1, 2, RCODE.NXDOMAIN),  # a blocked console cannot borrow an old laptop's permission
])
def test_an_address_belongs_to_whoever_was_seen_there_last(proxy, db_path, old_state, new_state, rcode):
    with models.get_conn(db_path) as conn:
        _device(conn, "AA:00:00:00:00:01", "2026-01-01T00:00:00+00:00", old_state)
        newest = _device(conn, "AA:00:00:00:00:02", "2026-06-01T00:00:00+00:00", new_state)
        assert models.find_device_by_ip(conn, CLIENT)["id"] == newest
    assert ask(proxy, "example.com").header.rcode == rcode
    proxy.flush_logs()
    with models.get_conn(db_path) as conn:
        assert [r["device_id"] for r in models.list_traffic(conn)] == [newest]


def test_a_known_device_at_a_new_address_gets_its_rules_quickly(monkeypatch, proxy, db_path):
    with models.get_conn(db_path) as conn:
        blocked = _device(conn, "AA:00:00:00:00:01", "2026-01-01T00:00:00+00:00", 2)
    monkeypatch.setattr(proxy_mod.neighbor_scanner, "scan", lambda: [
        {"ip": "192.168.1.77", "mac": "AA:00:00:00:00:01"},
        {"ip": "192.168.1.78", "mac": "AA:00:00:00:00:99"},
    ])
    assert ask(proxy, "example.com", client="192.168.1.77").header.rcode == RCODE.NOERROR
    proxy._stop.set()  # no need to wait for the neighbour table in a test
    proxy._learn_now("192.168.1.77")
    proxy._learn_now("192.168.1.78")  # not a known device: left to the next scan
    assert ask(proxy, "example.com", client="192.168.1.77").header.rcode == RCODE.NXDOMAIN
    with models.get_conn(db_path) as conn:
        assert models.get_device(conn, blocked)["ip"] == "192.168.1.77"
        assert len(models.list_devices(conn)) == 1


def test_looking_up_an_unknown_address_is_limited(monkeypatch, proxy):
    started = []
    monkeypatch.setattr(proxy_mod.threading, "Thread", lambda **kw: started.append(kw) or type(
        "T", (), {"start": lambda self: None})())
    proxy._learn_address(CLIENT)
    assert started == []  # not serving: nothing runs in the background
    proxy._udp_state = "listening"
    for _ in range(50):
        proxy._learn_address(CLIENT)
        proxy._learn_address("192.168.1.51")
    proxy._learn_address("127.0.0.1")
    assert len(started) == 1


# ---- the history cannot be flooded --------------------------------------------------------

def test_one_client_cannot_fill_the_history(monkeypatch, proxy, db_path):
    now = [1000.0]
    monkeypatch.setattr(proxy_mod.time, "monotonic", lambda: now[0])
    decision = proxy_mod.Decision()
    query = proxy_mod.QueryDecision("noise.example", "A", False, None)
    recorded = []
    monkeypatch.setattr(proxy._log_queue, "put_nowait", recorded.append)
    monkeypatch.setattr(proxy, "_start_writer", lambda: None)
    for _ in range(5000):
        proxy._record(query, decision, None, CLIENT, b"", b"")
    assert len(recorded) == proxy_mod.LOG_ROWS_BURST
    now[0] += 10
    for _ in range(5000):
        proxy._record(query, decision, None, CLIENT, b"", b"")
    assert len(recorded) == proxy_mod.LOG_ROWS_BURST + 10 * proxy_mod.LOG_ROWS_PER_SECOND
    # Another device, and a dangerous site from the noisy one, are still written down.
    before = len(recorded)
    proxy._record(query, decision, None, "192.168.1.51", b"", b"")
    threat = proxy_mod.Decision(action=proxy_mod.BLOCK, category=proxy_mod.dns_categories.THREAT)
    proxy._record(query, threat, None, CLIENT, b"", b"")
    assert len(recorded) == before + 2
    assert proxy.stats()["dropped"]["log_rate_limited"] > 0


# ---- what the upstream learns -------------------------------------------------------------

HOME_NAMES = [
    ("emma-iphone.lan", "A"), ("emma-iphone.local", "AAAA"), ("dads-work-laptop.home.arpa", "A"),
    ("wpad", "A"), ("nas.internal", "A"), ("9.1.168.192.in-addr.arpa", "PTR"),
    ("4.3.2.10.in-addr.arpa", "PTR"), ("1.0.31.172.in-addr.arpa", "PTR"),
    ("b._dns-sd._udp.0.1.168.192.in-addr.arpa", "PTR"),
    ("1.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.8.e.f.ip6.arpa", "PTR"),
]
PUBLIC_NAMES = [
    ("example.com", "A"), ("lan.example.com", "A"), ("com", "DS"), ("8.8.8.8.in-addr.arpa", "PTR"),
    ("1.0.32.172.in-addr.arpa", "PTR"), ("8.8.8.8.0.6.8.4.1.0.0.2.ip6.arpa", "PTR"),
]


@pytest.mark.parametrize("name, qtype", HOME_NAMES)
def test_names_of_home_devices_are_not_sent_to_a_public_resolver(proxy, name, qtype):
    assert ask(proxy, name, qtype).header.rcode == RCODE.NXDOMAIN
    assert proxy.forwarded == []


@pytest.mark.parametrize("name, qtype", PUBLIC_NAMES)
def test_public_names_are_still_forwarded(proxy, name, qtype):
    assert ask(proxy, name, qtype).header.rcode == RCODE.NOERROR
    assert proxy.forwarded == [name]


def test_the_familys_own_router_still_gets_home_names(proxy):
    proxy.upstream = ("192.168.1.1", 53)
    assert ask(proxy, "printer.lan").header.rcode == RCODE.NOERROR
    assert proxy.forwarded == ["printer.lan"]


def test_custom_records_still_answer_home_names(proxy, db_path):
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"custom_dns_records": '{"nas.lan": "192.168.1.9"}'})
    assert str(ask(proxy, "nas.lan").rr[0].rdata) == "192.168.1.9"


def test_the_upstream_is_not_told_which_device_asked():
    query = DNSRecord.question("HomeWork.example", "AAAA")
    query.add_ar(EDNS0(udp_len=4096, flags="do", opts=[
        EDNSOption(65001, bytes.fromhex("aabbcc001122")), EDNSOption(8, bytes.fromhex("00012000c0a80109")),
    ]))
    sent = proxy_mod.upstream_query(query.pack(), query, 4242)
    assert b"\xaa\xbb\xcc\x00\x11\x22" not in sent and b"\xc0\xa8\x01\x09" not in sent
    parsed = DNSRecord.parse(sent)
    assert parsed.header.id == 4242 and parsed.header.rd == query.header.rd
    assert (str(parsed.q.qname), parsed.q.qtype) == ("HomeWork.example.", QTYPE.AAAA)
    (opt,) = parsed.ar
    assert opt.rclass == 4096 and opt.ttl & 0x8000 and not opt.rdata
    plain = DNSRecord.question("example.com")
    assert DNSRecord.parse(proxy_mod.upstream_query(plain.pack(), plain, 1)).ar == []
