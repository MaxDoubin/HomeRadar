"""DNS server reliability and security hardening (B5): TCP limits, answer-first
logging, validated upstream replies, failover, negative caching, listener restarts.

Everything runs against loopback sockets and in-process fakes: no real network.
"""
from __future__ import annotations

import os
import random
import socket
import struct
import threading
import time

import pytest
from dnslib import A, DNSRecord, QTYPE, RCODE, RR, SOA, EDNS0

from backend import config
from backend.db import models
from backend.dns import proxy as proxy_mod
from backend.dns.blocklists import BlocklistManager
from backend.dns.cache import DNSCache, cache_key
from backend.dns.proxy import DNSProxy, UpstreamError, classify_request


def make_proxy(tmp_path, blocked=(), **kwargs) -> DNSProxy:
    path = tmp_path / "blocklist.txt"
    path.write_text("".join(f"{name}\n" for name in blocked))
    kwargs.setdefault("dynamic_upstream", False)
    return DNSProxy(BlocklistManager(path), **kwargs)


def question(name="example.com", qtype="A", **kw) -> bytes:
    return DNSRecord.question(name, qtype).pack()


def answer_for(payload: bytes, ttl=60, ip="203.0.113.7") -> bytes:
    request = DNSRecord.parse(payload)
    reply = request.reply()
    reply.add_answer(RR(request.q.qname, QTYPE.A, rdata=A(ip), ttl=ttl))
    return reply.pack()


def free_port(kind=socket.SOCK_DGRAM) -> int:
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class FakeUpstream:
    """A loopback UDP server whose replies are chosen by ``handler(data) -> [bytes]``."""

    def __init__(self, handler):
        self.handler = handler
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self.received = 0
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(4096)
            except OSError:
                continue
            self.received += 1
            for reply in self.handler(data):
                self.sock.sendto(reply, addr)

    def close(self):
        self._stop.set()
        self.thread.join(timeout=2)
        self.sock.close()


def with_id(data: bytes, reply: bytes) -> bytes:
    return data[:2] + reply[2:]


# --- DNS-09: non-queries are never forwarded ------------------------------------------

def test_non_queries_are_not_forwarded(tmp_path, patched_db, monkeypatch):
    proxy = make_proxy(tmp_path)
    monkeypatch.setattr(proxy, "_forward", lambda p: pytest.fail("must not forward"))
    response_packet = answer_for(question())
    assert proxy._process(response_packet, "10.0.0.5") is None  # QR=1: dropped

    notify = bytearray(question())
    notify[2] |= 4 << 3  # opcode NOTIFY
    assert DNSRecord.parse(proxy._process(bytes(notify), "10.0.0.5")).header.rcode == RCODE.NOTIMP

    two = DNSRecord.question("a.example")
    two.add_question(DNSRecord.question("b.example").q)
    assert DNSRecord.parse(proxy._process(two.pack(), "10.0.0.5")).header.rcode == RCODE.FORMERR

    none = bytearray(question())
    none[4:6] = b"\x00\x00"
    assert DNSRecord.parse(proxy._process(bytes(none), "10.0.0.5")).header.rcode == RCODE.FORMERR
    assert classify_request(b"\x00" * 5) == (None, None)


def test_random_bytes_never_raise_or_hang(tmp_path, patched_db, monkeypatch):
    proxy = make_proxy(tmp_path)
    monkeypatch.setattr(proxy, "_forward", lambda p: (_ for _ in ()).throw(OSError("offline")))
    rng = random.Random(1234)
    valid = question("fuzz.example")
    started = time.monotonic()
    for index in range(600):
        if index % 3 == 0:  # mutate a valid packet
            data = bytearray(valid)
            for _ in range(rng.randint(1, 6)):
                data[rng.randrange(len(data))] = rng.randrange(256)
            payload = bytes(data)
        else:
            payload = os.urandom(rng.randint(0, 600))
        reply = proxy._process(payload, "10.0.0.5")
        assert reply is None or len(reply) <= 4096
    assert time.monotonic() - started < 30


# --- DNS-11: well-formed blocked replies ------------------------------------------------

def test_blocked_reply_has_soa_edns_and_extended_error(tmp_path, patched_db):
    proxy = make_proxy(tmp_path, blocked=["malware.example"])
    request = DNSRecord.question("malware.example", "A")
    request.add_ar(EDNS0(udp_len=1232, flags="do"))
    reply = DNSRecord.parse(proxy._process(request.pack(), "10.0.0.5"))
    assert reply.header.rcode == RCODE.NXDOMAIN
    soa = [r for r in reply.auth if r.rtype == QTYPE.SOA]
    assert soa and soa[0].ttl <= 60
    opt = [r for r in reply.ar if r.rtype == QTYPE.OPT][0]
    assert opt.ttl & 0x8000  # DO preserved
    code, text = opt.rdata[0].code, opt.rdata[0].data
    assert code == 15 and struct.unpack("!H", text[:2])[0] in (15, 17)

    plain = DNSRecord.parse(proxy._process(question("malware.example"), "10.0.0.5"))
    assert not [r for r in plain.ar if r.rtype == QTYPE.OPT]  # no EDNS in, none out


@pytest.mark.parametrize("qtype", ["A", "AAAA", "HTTPS", "TXT"])
def test_blocked_names_answer_every_type_consistently(tmp_path, patched_db, qtype):
    proxy = make_proxy(tmp_path, blocked=["malware.example"])
    reply = DNSRecord.parse(proxy._process(question("malware.example", qtype), "10.0.0.5"))
    assert reply.header.rcode == RCODE.NXDOMAIN and not reply.rr


# --- DNS-10: cache keying and negative caching -------------------------------------------

def _negative(payload: bytes, rcode: int, soa_ttl=100, minimum=40, with_soa=True) -> bytes:
    reply = DNSRecord.parse(payload).reply()
    reply.header.rcode = rcode
    if with_soa:
        reply.add_auth(RR("example.com", QTYPE.SOA, ttl=soa_ttl,
                          rdata=SOA("ns.example.com.", "h.example.com.", (1, 2, 3, 4, minimum))))
    return reply.pack()


def test_negative_answers_are_cached_per_soa_and_servfail_is_not():
    payload = question("nx.example.com")
    key = cache_key(payload)
    cache = DNSCache(16, 3600)
    assert cache.put(key, _negative(payload, RCODE.NXDOMAIN))
    assert DNSRecord.parse(cache.get(key, 9)).header.rcode == RCODE.NXDOMAIN
    assert cache.put(key, _negative(payload, RCODE.NOERROR))  # NODATA
    assert not cache.put(key, _negative(payload, RCODE.NXDOMAIN, with_soa=False))
    assert not cache.put(key, _negative(payload, RCODE.SERVFAIL))
    assert not cache.put(key, _negative(payload, RCODE.REFUSED))


def test_negative_ttl_is_capped(monkeypatch):
    monkeypatch.setattr(config, "DNS_NEGATIVE_MAX_TTL", 30)
    payload = question("nx.example.com")
    cache = DNSCache(16, 3600)
    cache.put(cache_key(payload), _negative(payload, RCODE.NXDOMAIN, soa_ttl=9999, minimum=9999))
    entry = next(iter(cache._entries.values()))
    assert entry[1] == 30


def test_positive_ttl_is_clamped_to_max():
    payload = question("big.example")
    cache = DNSCache(16, 100)
    cache.put(cache_key(payload), answer_for(payload, ttl=86400))
    assert next(iter(cache._entries.values()))[1] == 100


def test_cache_key_separates_dnssec_and_class_bits():
    plain = DNSRecord.question("a.example")
    do = DNSRecord.question("a.example")
    do.add_ar(EDNS0(udp_len=1232, flags="do"))
    cd = DNSRecord.question("a.example")
    cd.header.cd = 1
    keys = {cache_key(plain.pack()), cache_key(do.pack()), cache_key(cd.pack())}
    assert len(keys) == 3
    chaos = DNSRecord.question("a.example")
    chaos.q.qclass = 3
    assert cache_key(chaos.pack()) not in keys


# --- DNS-03: upstream replies are validated ------------------------------------------------

def test_spoofed_and_mismatched_upstream_replies_are_ignored(tmp_path, patched_db):
    payload = question("real.example")

    def handler(data):
        good = with_id(data, answer_for(payload, ip="203.0.113.7"))
        wrong_id = struct.pack("!H", (struct.unpack("!H", data[:2])[0] + 1) & 0xFFFF) + good[2:]
        other = DNSRecord.parse(data)
        other_q = answer_for(question("evil.example"), ip="6.6.6.6")
        return [wrong_id, with_id(data, other_q), good]  # wrong id, wrong question, then truth

    upstream = FakeUpstream(handler)
    try:
        proxy = make_proxy(tmp_path, upstream=("127.0.0.1", upstream.port))
        reply = DNSRecord.parse(proxy._forward(payload))
        assert str(reply.rr[0].rdata) == "203.0.113.7"
        assert reply.header.id == DNSRecord.parse(payload).header.id  # client ID restored
        assert proxy.stats()["dropped"]["spoofed_upstream_replies"] >= 1
        # the spoofed answers never reached the cache
        assert proxy.cache.get(cache_key(question("evil.example")), 1) is None
    finally:
        upstream.close()


def test_malformed_and_servfail_replies_fail_over(tmp_path, patched_db, monkeypatch):
    payload = question("fail.example")
    garbage = FakeUpstream(lambda data: [data[:2] + b"\x81\x80\x00\x01garbage"])
    servfail = FakeUpstream(lambda data: [_with_rcode(data, RCODE.SERVFAIL)])
    good = FakeUpstream(lambda data: [with_id(data, answer_for(payload))])
    try:
        proxy = make_proxy(tmp_path)
        order = [("127.0.0.1", garbage.port), ("127.0.0.1", servfail.port), ("127.0.0.1", good.port)]
        monkeypatch.setattr(proxy, "_upstreams", lambda: list(order))
        started = time.monotonic()
        reply = DNSRecord.parse(proxy._forward(payload))
        assert str(reply.rr[0].rdata) == "203.0.113.7"
        assert time.monotonic() - started < 2
        stats = proxy.stats()["upstreams"]["127.0.0.1"]  # all three share one address here
        assert stats["queries"] == 3 and stats["last_error"]
    finally:
        for fake in (garbage, servfail, good):
            fake.close()


def _with_rcode(data: bytes, rcode: int) -> bytes:
    reply = DNSRecord.parse(data).reply()
    reply.header.rcode = rcode
    return reply.pack()


def test_all_upstreams_failing_gives_servfail_and_is_not_cached(tmp_path, patched_db):
    bad = FakeUpstream(lambda data: [_with_rcode(data, RCODE.SERVFAIL)])
    try:
        proxy = make_proxy(tmp_path, upstream=("127.0.0.1", bad.port))
        reply = DNSRecord.parse(proxy._process(question("down.example"), "10.0.0.5"))
        assert reply.header.rcode == RCODE.SERVFAIL
        assert proxy.cache.stats()["entries"] == 0
    finally:
        bad.close()


def test_failing_upstream_recovers_after_cooldown(tmp_path, patched_db, monkeypatch):
    proxy = make_proxy(tmp_path, dynamic_upstream=False)
    proxy._record_upstream("1.1.1.1", None, "boom")
    proxy._record_upstream("1.1.1.1", None, "boom")
    proxy._upstream_stats["1.1.1.1"]["last_failure"] -= 3600  # long ago
    monkeypatch.setattr(config, "DNS_UPSTREAMS", ["1.1.1.1", "9.9.9.9"])
    proxy.dynamic_upstream = True
    # Neither is penalised now: ordering falls back to latency, both unknown.
    assert {item[0] for item in proxy._upstreams()} == {"1.1.1.1", "9.9.9.9"}


# --- DNS-19: in-flight coalescing -------------------------------------------------------

def test_waiters_share_owner_result_and_owner_failure_propagates(tmp_path):
    proxy = make_proxy(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def forward(payload):
        started.set()
        release.wait(5)
        raise OSError("upstream down")

    proxy._forward = forward
    results: list = []

    def run():
        try:
            proxy._resolve(question("same.example"))
            results.append("ok")
        except OSError as exc:
            results.append(str(exc))

    owner = threading.Thread(target=run)
    owner.start()
    assert started.wait(2)
    waiters = [threading.Thread(target=run) for _ in range(4)]
    for waiter in waiters:
        waiter.start()
    time.sleep(0.1)
    begin = time.monotonic()
    release.set()
    for thread in (owner, *waiters):
        thread.join(timeout=3)
    assert time.monotonic() - begin < 1.5  # no 3x-timeout waiting
    assert len(results) == 5 and "ok" not in results
    assert proxy._inflight == {}  # nothing leaked


def test_waiters_get_owner_answer_with_their_own_id(tmp_path):
    proxy = make_proxy(tmp_path)
    release = threading.Event()
    calls = []

    def forward(payload):
        calls.append(1)
        release.wait(5)
        return answer_for(payload, ttl=0)  # uncacheable: waiters must still share it

    proxy._forward = forward
    replies = {}
    first, second = question("shared.example"), question("shared.example")
    second = b"\x12\x34" + second[2:]

    def run(name, data):
        replies[name] = DNSRecord.parse(proxy._resolve(data)).header.id

    one = threading.Thread(target=run, args=("one", first))
    one.start()
    time.sleep(0.1)
    two = threading.Thread(target=run, args=("two", second))
    two.start()
    time.sleep(0.1)
    release.set()
    one.join(3)
    two.join(3)
    assert len(calls) == 1 and replies["two"] == 0x1234


# --- DNS-02 / REL-03 / REL-04: answer first, log later -------------------------------------

def test_answer_returns_while_database_is_locked(tmp_path, patched_db, db_path, monkeypatch):
    import sqlite3

    monkeypatch.setattr(config, "DNS_SNAPSHOT_TTL_SECONDS", 60.0)
    proxy = make_proxy(tmp_path, blocked=["malware.example"])
    proxy.async_logs = True
    assert proxy._process(question("malware.example"), "10.0.0.5")  # warm the snapshot
    proxy.flush_logs()
    locker = sqlite3.connect(db_path, isolation_level=None)
    locker.execute("BEGIN EXCLUSIVE")
    try:
        begin = time.monotonic()
        reply = DNSRecord.parse(proxy._process(question("malware.example"), "10.0.0.5"))
        assert reply.header.rcode == RCODE.NXDOMAIN
        assert time.monotonic() - begin < 0.5
    finally:
        locker.execute("ROLLBACK")
        locker.close()
    assert proxy.flush_logs(timeout=10)
    with models.get_conn(db_path) as conn:
        assert len(models.list_traffic(conn)) >= 2


def test_log_queue_is_bounded_and_counts_drops(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DNS_LOG_QUEUE_SIZE", 2)
    proxy = make_proxy(tmp_path)
    monkeypatch.setattr(proxy, "_start_writer", lambda: None)
    decision = proxy_mod.Decision()
    query = proxy_mod.QueryDecision("a.example", "A", False, None)
    for _ in range(5):
        proxy._record(query, decision, None, "10.0.0.5", b"x", b"y")
    stats = proxy.stats()
    assert stats["dropped"]["log_queue_full"] == 3 and stats["queues"]["log_pending"] == 2


def test_stop_flushes_pending_logs(tmp_path, patched_db, db_path, monkeypatch):
    proxy = make_proxy(tmp_path, blocked=["malware.example"])
    proxy.async_logs = True
    for _ in range(20):
        proxy._process(question("malware.example"), "10.0.0.5")
    proxy.stop()
    with models.get_conn(db_path) as conn:
        assert len(models.list_traffic(conn)) == 20


def test_unknown_client_logs_null_device(tmp_path, patched_db, db_path):
    proxy = make_proxy(tmp_path, blocked=["malware.example"])
    proxy._process(question("malware.example"), "10.9.9.9")
    with models.get_conn(db_path) as conn:
        assert models.list_traffic(conn)[0]["device_id"] is None


def test_policy_snapshot_ttl_and_invalidation(tmp_path, patched_db, db_path, monkeypatch):
    monkeypatch.setattr(config, "DNS_SNAPSHOT_TTL_SECONDS", 60.0)
    proxy = make_proxy(tmp_path)
    monkeypatch.setattr(proxy, "_resolve", lambda p: answer_for(p))
    with models.get_conn(db_path) as conn:
        device = models.upsert_device(conn, mac="AA:BB:CC:00:00:01", ip="10.0.0.20",
                                      hostname=None, vendor=None)
    assert DNSRecord.parse(proxy._process(question(), "10.0.0.20")).header.rcode == RCODE.NOERROR
    with models.get_conn(db_path) as conn:
        models.set_device_authorization(conn, device, 2)  # quarantine
    # still the cached view: no per-query SQLite
    assert DNSRecord.parse(proxy._process(question(), "10.0.0.20")).header.rcode == RCODE.NOERROR
    proxy.invalidate_snapshot()
    assert DNSRecord.parse(proxy._process(question(), "10.0.0.20")).header.rcode == RCODE.NXDOMAIN


def test_stale_queued_packets_are_dropped(tmp_path, patched_db):
    proxy = make_proxy(tmp_path, blocked=["malware.example"])
    sent = []
    proxy._socket = type("S", (), {"sendto": lambda self, d, c: sent.append(d)})()
    proxy._handle(question("malware.example"), ("10.0.0.5", 4000), time.monotonic() - 30)
    assert not sent and proxy.stats()["dropped"]["stale"] == 1
    proxy._handle(question("malware.example"), ("10.0.0.5", 4000), time.monotonic())
    assert len(sent) == 1


def test_rate_limiter_is_per_client(monkeypatch):
    monkeypatch.setattr(config, "DNS_RATE_LIMIT_QPS", 1.0)
    monkeypatch.setattr(config, "DNS_RATE_LIMIT_BURST", 3.0)
    limiter = proxy_mod._RateLimiter()
    assert [limiter.allow("10.0.0.1") for _ in range(5)] == [True, True, True, False, False]
    assert limiter.allow("10.0.0.2")


def test_allowed_networks_extend_the_acl(monkeypatch):
    monkeypatch.setattr(config, "DNS_ALLOW_PUBLIC_CLIENTS", False)
    assert not proxy_mod.client_is_allowed("8.8.8.9")
    monkeypatch.setattr(config, "DNS_ALLOWED_NETWORKS", ["8.8.8.0/24", "garbage"])
    assert proxy_mod.client_is_allowed("8.8.8.9")
    assert not proxy_mod.client_is_allowed("9.9.9.9")


# --- live loopback server ---------------------------------------------------------------

class Server:
    def __init__(self, proxy: DNSProxy, port: int):
        self.proxy, self.port = proxy, port
        self.thread = threading.Thread(target=proxy.serve_forever, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 5
        while proxy.listener_status()["udp"] != "listening" or \
                proxy.listener_status()["tcp"] != "listening":
            assert time.monotonic() < deadline, "listener did not start"
            time.sleep(0.02)

    def udp(self, payload: bytes, timeout=2.0) -> bytes | None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(payload, ("127.0.0.1", self.port))
            try:
                return sock.recvfrom(4096)[0]
            except socket.timeout:
                return None

    def tcp(self) -> socket.socket:
        return socket.create_connection(("127.0.0.1", self.port), timeout=3)

    def stop(self):
        self.proxy.stop()
        self.thread.join(timeout=5)


def recv_frame(sock: socket.socket) -> bytes:
    size = int.from_bytes(sock.recv(2), "big")
    data = b""
    while len(data) < size:
        data += sock.recv(size - len(data))
    return data


@pytest.fixture
def server(tmp_path, patched_db, monkeypatch):
    servers = []
    monkeypatch.setattr(config, "DNS_SNAPSHOT_TTL_SECONDS", 2.0)

    def start(blocked=("malware.example",), **kwargs):
        port = free_port()
        # the TCP and UDP sockets use the same number
        proxy = make_proxy(tmp_path, blocked=blocked, host="127.0.0.1", port=port, **kwargs)
        servers.append(Server(proxy, port))
        return servers[-1]

    yield start
    for item in servers:
        item.stop()


def test_dead_upstream_never_delays_blocked_or_cached_answers(server, monkeypatch):
    # The guarantee: an answer that needs no upstream never waits for one. Every lookup
    # stuck on the dead upstream holds a worker for DNS_TIMEOUT_SECONDS, so an answer that
    # queued behind them could not arrive in less than that. The timeout is the production
    # 3 s and the bound is half of it: far from both the failure being guarded against and
    # the plain CPU time the 3,000-packet flood costs on a busy test machine (it used to
    # be 1 s against a 1 s timeout, which a loaded machine could miss with nothing wrong).
    upstream_timeout = 3.0
    limit = upstream_timeout / 2
    monkeypatch.setattr(config, "DNS_TIMEOUT_SECONDS", upstream_timeout)
    monkeypatch.setattr(config, "DNS_RATE_LIMIT_QPS", 0)
    dead = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)  # bound, never answers
    dead.bind(("127.0.0.1", 0))
    try:
        srv = server(upstream=("127.0.0.1", dead.getsockname()[1]))
        cached = question("cached.example")
        srv.proxy.cache.put(cache_key(cached), answer_for(cached, ttl=300))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as flood:
            for index in range(3000):
                flood.sendto(question(f"miss{index}.example"), ("127.0.0.1", srv.port))
                if index % 150 == 149:
                    time.sleep(0.01)  # a burst, but not one bigger than any kernel buffer
        begin = time.monotonic()
        reply = srv.udp(question("malware.example"))
        assert reply is not None, srv.proxy.stats()
        blocked = DNSRecord.parse(reply)
        assert blocked.header.rcode == RCODE.NXDOMAIN
        assert time.monotonic() - begin < limit
        begin = time.monotonic()
        assert DNSRecord.parse(srv.udp(cached)).rr
        assert time.monotonic() - begin < limit
        # ...and the upstream really was saturated while those two were answered.
        assert srv.proxy.stats()["dropped"]["upstream_busy"] > 0
    finally:
        dead.close()


def test_tcp_round_trip_and_pipelining(server):
    srv = server()
    with srv.tcp() as conn:
        for name in ("malware.example", "a.malware.example", "malware.example"):
            payload = question(name)
            conn.sendall(len(payload).to_bytes(2, "big") + payload)
        # all three queries sent back to back; three ordered replies come back
        for _ in range(3):
            assert DNSRecord.parse(recv_frame(conn)).header.rcode == RCODE.NXDOMAIN


def test_slow_tcp_client_is_cut_off_and_does_not_starve_others(server, monkeypatch):
    monkeypatch.setattr(config, "DNS_TIMEOUT_SECONDS", 0.4)
    monkeypatch.setattr(config, "DNS_TCP_WORKERS", 2)
    monkeypatch.setattr(config, "DNS_TCP_MAX_PER_IP", 8)
    srv = server()
    slow = []
    for _ in range(2):  # occupy both TCP workers with a drip-feeding client
        conn = srv.tcp()
        conn.sendall(b"\x00\x1d\x12")  # promises 29 bytes, sends 1
        slow.append(conn)
    time.sleep(0.1)
    begin = time.monotonic()
    for conn in slow:
        conn.settimeout(3)
        assert conn.recv(1) == b""  # server hung up on the slow client
    assert time.monotonic() - begin < 2
    assert srv.proxy.stats()["tcp"]["timeouts"] >= 2
    with srv.tcp() as good:  # workers are free again
        payload = question("malware.example")
        good.sendall(len(payload).to_bytes(2, "big") + payload)
        assert DNSRecord.parse(recv_frame(good)).header.rcode == RCODE.NXDOMAIN
    for conn in slow:
        conn.close()


def test_idle_tcp_connection_is_closed(server, monkeypatch):
    monkeypatch.setattr(config, "DNS_TCP_IDLE_SECONDS", 0.3)
    srv = server()
    with srv.tcp() as conn:
        conn.settimeout(3)
        assert conn.recv(1) == b""


def test_per_ip_tcp_connection_cap(server, monkeypatch):
    monkeypatch.setattr(config, "DNS_TCP_MAX_PER_IP", 2)
    srv = server()
    held = [srv.tcp(), srv.tcp()]
    time.sleep(0.2)
    extra = srv.tcp()
    extra.settimeout(2)
    assert extra.recv(1) == b""  # refused: over the per-address cap
    assert srv.proxy.stats()["tcp"]["rejected"] >= 1
    for conn in (*held, extra):
        conn.close()


def test_tcp_acl_is_checked_right_after_accept(server, monkeypatch):
    srv = server()
    monkeypatch.setattr(proxy_mod, "client_is_allowed", lambda ip: False)
    conn = srv.tcp()
    conn.settimeout(2)
    assert conn.recv(1) == b""
    conn.close()
    assert srv.proxy.stats()["dropped"]["not_allowed"] >= 1


def test_udp_from_disallowed_client_is_dropped_silently(server, monkeypatch):
    srv = server()
    monkeypatch.setattr(proxy_mod, "client_is_allowed", lambda ip: False)
    assert srv.udp(question("malware.example"), timeout=0.5) is None


def test_listener_bind_failure_retries_and_recovers(tmp_path, patched_db, monkeypatch):
    port = free_port()
    blocker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    blocker.bind(("127.0.0.1", port))
    proxy = make_proxy(tmp_path, blocked=["malware.example"], host="127.0.0.1", port=port)
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while proxy.failure is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert proxy.failure and str(port) in proxy.failure
        assert proxy.listener_status()["udp"] == "retrying"
        blocker.close()  # the port frees up: the proxy must rebind by itself
        deadline = time.monotonic() + 8
        while proxy.listener_status()["udp"] != "listening" and time.monotonic() < deadline:
            time.sleep(0.05)
        assert proxy.listener_status()["udp"] == "listening"
        assert proxy.failure is None and proxy.listener_status()["restarts"] >= 1
        client = Server.__new__(Server)
        client.port = port
        assert DNSRecord.parse(Server.udp(client, question("malware.example"))).header.rcode \
            == RCODE.NXDOMAIN
    finally:
        proxy.stop()
        thread.join(timeout=5)


def test_health_includes_listener_state(client, monkeypatch, tmp_path):
    from backend import services

    monkeypatch.setattr(config, "DNS_ENABLED", True)
    proxy = make_proxy(tmp_path)
    monkeypatch.setattr(services, "dns_proxy", proxy)
    body = client.get("/health").json()
    assert body["dns"]["listener"]["udp"] == "stopped"
    assert set(body["dns"]["listener"]) == {"udp", "tcp", "restarts", "failure"}


# --- throughput sanity (a smoke check, deliberately without a timing assertion) -----------

def test_healthy_path_throughput_smoke(tmp_path, patched_db, monkeypatch, capsys):
    monkeypatch.setattr(config, "DNS_SNAPSHOT_TTL_SECONDS", 60.0)
    proxy = make_proxy(tmp_path, blocked=["malware.example"])
    proxy.async_logs = True
    cached = question("cached.example")
    proxy.cache.put(cache_key(cached), answer_for(cached, ttl=300))
    begin = time.monotonic()
    count = 1500
    for index in range(count):
        proxy._process(cached if index % 2 else question("malware.example"), "10.0.0.5")
    elapsed = time.monotonic() - begin
    with capsys.disabled():
        print(f"\n[dns smoke] {count / elapsed:.0f} qps in-process, "
              f"{elapsed / count * 1000:.2f} ms/query")
    assert proxy.flush_logs(timeout=20)


def test_upstream_error_type_is_exported():
    assert issubclass(UpstreamError, Exception)
