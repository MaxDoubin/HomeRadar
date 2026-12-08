"""One regression test per bug found by the DNS fuzz harness (see tests/fuzz/README.md).

A test marked ``xfail(strict=True)`` documents a bug that is STILL OPEN, so the suite stays green; a test
without the marker is a bug that has been fixed and is now an ordinary regression test.
When a fix lands the test XPASSes, strict mode turns that into a failure, and whoever fixed the bug
simply deletes the ``xfail`` marker. Reproducers are minimal; run one with
``pytest tests/fuzz/test_dns_fuzz_regressions.py -k BUG_ID --runxfail``.
"""
from __future__ import annotations

import json
import socket
import threading
import time
from datetime import datetime

import pytest
from dnslib import DNSRecord, QTYPE, RCODE

from backend import config
from backend.db import models
from backend.dns import blocklists as B
from backend.dns import policy as POL
from backend.dns import categories as dns_categories
from backend.dns.blocklists import BlocklistManager
from backend.dns.category_lists import CategoryManager
from backend.dns.proxy import DNSProxy
from tests.fuzz import common
from tests.fuzz.common import build_query, raw_query, tcp_roundtrip, udp_roundtrip
from tests.fuzz.fake_upstream import start as start_upstream


def _bug(bug_id: str, reason: str):
    return pytest.mark.xfail(strict=True, reason=f"{bug_id}: {reason}")


# ------------------------------------------------------------------ pure-function bugs
# DNS-FZ-01 (fixed; now a regression test): is_blocked() normalises the *query* name with the strict list-entry validator, so one label with a char outside [a-z0-9_-] makes a blocked parent domain resolve (blocklists.py normalize_domain/is_blocked)
@pytest.mark.parametrize("name", ["a+b.evil.com", "*.evil.com", "x=y.evil.com", "\x00.evil.com", "é.evil.com", "a b.evil.com"])
def test_blocked_parent_with_odd_label_chars_is_still_blocked(tmp_path, name):
    bm = BlocklistManager(tmp_path / "bl.txt")
    bm.replace({"evil.com"})
    assert bm.is_blocked(name)


# DNS-FZ-02 (fixed; now a regression test): device allow/block rules use the same strict normaliser for the query name, so a per-device blocked_domains rule is bypassed by a label with a char outside [a-z0-9_-] (policy.py:_domain_matches)
def test_device_block_rule_not_bypassed_by_odd_label():
    policy = {"internet_enabled": True, "blocked_domains": ["kids.test"], "allowed_domains": []}
    assert POL.evaluate_policy(policy, "a+b.kids.test").blocked


# DNS-FZ-03: per-device rules written as IDN ('bücher.de'), wildcard ('*.x.com') or leading-dot ('.x.com')
# were silently ignored. Fixed for IDN (regression test). The wildcard and leading-dot forms are now refused
# with a clear error when a policy is saved (api/device_routes.py DevicePolicyUpdate), but a rule already
# stored in that form is still ignored by evaluate_policy, so those two cases stay open.
_FZ03_OPEN = _bug("DNS-FZ-03", "STILL OPEN: a stored per-device rule in wildcard ('*.x.com') or leading-dot ('.x.com') form never matches: normalize_domain rejects it in policy.py:_entry_set (new saves are refused by the API, but existing/imported rows are silently ignored)")
@pytest.mark.parametrize("rule,query", [("bücher.de", "xn--bcher-kva.de"), pytest.param("*.shop.test", "www.shop.test", marks=_FZ03_OPEN), pytest.param(".shop.test", "www.shop.test", marks=_FZ03_OPEN)])
def test_device_rule_forms_actually_match(rule, query):
    assert POL.evaluate_policy({"blocked_domains": [rule]}, query).blocked


# DNS-FZ-04 (fixed; now a regression test): adblock cosmetic filter 'site.com##.selector' is cut at '#' and the host part is blocked for the whole site (blocklists.py:parse_blocklist line.split('#'))
def test_cosmetic_filter_does_not_block_whole_site():
    assert "youtube.com" not in B.parse_blocklist("youtube.com##.ytd-banner-promo-renderer\n")


# DNS-FZ-05 (fixed; now a regression test): '!' comment lines are tokenised, so any dotted word in a comment ('! see example.org for details') becomes a blocked domain (blocklists.py:parse_blocklist)
def test_adblock_comment_words_are_not_domains():
    assert "example.org" not in B.parse_blocklist("! see example.org for details\n")


# DNS-FZ-06 (fixed; now a regression test): evaluate_policy raised TypeError for a tz-aware clock ('21:00Z' / '21:00+05:00'): is_valid_clock accepted it but policy.py:_span compared aware vs naive time. _parse_time now drops the offset (the wall-clock window stays enforced) and is_valid_clock refuses such input
@pytest.mark.parametrize("clock", ["21:00Z", "21:00+05:00", "21:00-08:00"])
def test_timezone_aware_quiet_hours_do_not_crash(clock):
    policy = {"internet_enabled": True, "block_start": clock, "block_end": "07:00"}
    assert not POL.is_valid_clock(clock)
    # fail closed: the stored window is still enforced as household wall-clock time
    assert not POL.evaluate_policy(policy, "x.test", datetime(2025, 1, 1, 12, 0)).blocked
    assert POL.evaluate_policy(policy, "x.test", datetime(2025, 1, 1, 22, 0)).blocked
    assert POL.evaluate_policy(policy, "x.test", datetime(2025, 1, 1, 6, 59)).blocked


# DNS-FZ-21 (fixed; now a regression test): normalize_domain never enforces the 253-char total name limit, so hostile list lines add unmatchable multi-hundred-byte entries (memory / blocklist.txt bloat) (blocklists.py:normalize_domain)
def test_overlong_domain_not_accepted():
    assert B.normalize_domain(".".join(["a" * 63] * 5)) is None


# ------------------------------------------------------------------ live proxy fixtures
@pytest.fixture
def live(patched_db, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DNS_TIMEOUT_SECONDS", 0.5)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0)); uport = s.getsockname()[1]
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    upstream = start_upstream(uport)
    bm = BlocklistManager(tmp_path / "blocklist.txt")
    bm.replace({"blocked.test"})
    proxy = DNSProxy(bm, host="127.0.0.1", port=port, upstream=("127.0.0.1", uport), dynamic_upstream=False)
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    addr = ("127.0.0.1", port)
    for _ in range(50):
        if udp_roundtrip(build_query("warmup.example.test"), addr, 0.2):
            break
    yield type("Live", (), {"addr": addr, "proxy": proxy, "upstream": upstream, "uport": uport, "db": patched_db})
    proxy.stop(); upstream.stop()


def _rcode(resp):
    return DNSRecord.parse(resp).header.rcode if resp else None


# ------------------------------------------------------------------ wire-level bugs
# DNS-FZ-07 (fixed; now a regression test): a packet with QR=1 (a *response*) is answered; two resolvers can ping-pong forever and it is a reflection primitive (proxy.py:_process/inspect_query never checks header.qr)
def test_response_packets_are_dropped(live):
    q = DNSRecord.question("x.blocked.test"); q.header.qr = 1
    assert udp_roundtrip(q.pack(), live.addr, 1) is None


# DNS-FZ-08 (fixed; now a regression test): non-QUERY opcodes (IQUERY/STATUS/NOTIFY/UPDATE...) are forwarded upstream / answered NOERROR instead of NOTIMP (proxy.py:_process, error_response drops the opcode)
def test_non_query_opcode_gets_notimp_and_is_not_forwarded(live):
    before = live.upstream.counts.get("queries", 0)
    q = DNSRecord.question("opcode.example.test"); q.header.opcode = 1
    resp = udp_roundtrip(q.pack(), live.addr, 2)
    assert _rcode(resp) == RCODE.NOTIMP and live.upstream.counts.get("queries", 0) == before


# DNS-FZ-09 (fixed; now a regression test): only question #1 is checked against blocklist/policy but the WHOLE packet (QDCOUNT=2) is forwarded upstream, so a second, blocked question rides along (proxy.py:inspect_query uses questions[0])
def test_multi_question_query_is_refused_not_forwarded(live):
    q = DNSRecord.question("second.example.test"); q.add_question(DNSRecord.question("x.blocked.test").q)
    before = live.upstream.counts.get("queries", 0)
    udp_roundtrip(q.pack(), live.addr, 2)
    assert live.upstream.counts.get("queries", 0) == before


# DNS-FZ-10 (fixed; now a regression test): upstream reply is not validated (question section, txid, source address): a reply for ANOTHER name is relayed to the client AND cached under the asked name (proxy.py:_forward/_resolve, cache.py:put)
def test_reply_for_a_different_question_is_not_relayed_or_cached(live):
    resp = udp_roundtrip(build_query("wrongq1.example.test", qid=0x4242), live.addr, 3)
    if resp:
        x = DNSRecord.parse(resp)
        assert not any(str(rr.rdata) == "6.6.6.6" for rr in x.rr)
    assert live.proxy.cache.stats()["entries"] == 0 or all("attacker" not in str(k) for k in live.proxy.cache._entries)
    again = udp_roundtrip(build_query("wrongq1.example.test", qid=0x4243), live.addr, 3)
    assert not again or not any(str(rr.rdata) == "6.6.6.6" for rr in DNSRecord.parse(again).rr)


# DNS-FZ-11 (fixed; now a regression test): upstream reply with the wrong transaction id is relayed to the client verbatim (client drops it -> timeout) instead of being discarded (proxy.py:_forward never compares response id to request id)
def test_upstream_reply_with_wrong_txid_is_discarded(live):
    resp = udp_roundtrip(build_query("wrongid1.example.test", qid=0x1111), live.addr, 3)
    assert resp is None or DNSRecord.parse(resp).header.id == 0x1111


# DNS-FZ-12 (fixed; now a regression test): an unparseable upstream reply raises DNSError (not OSError) in _forward, so there is no failover to the next upstream and the broken upstream is never demoted (proxy.py:_forward except OSError)
def test_garbage_from_first_upstream_fails_over_to_second(live, monkeypatch):
    good = start_upstream(live.uport, "127.0.0.2")
    try:
        with models.get_conn(live.db) as c:
            models.set_settings(c, {"dns_upstream": "127.0.0.1,127.0.0.2"})
        live.proxy.dynamic_upstream = True
        # The fixture's 0.5 s budget leaves no time for a second upstream once the first has
        # used its share; give the proxy a realistic budget (production default is 3 s).
        monkeypatch.setattr(config, "DNS_TIMEOUT_SECONDS", 2.0)
        assert _rcode(udp_roundtrip(build_query("warm.example.test"), live.addr, 3)) == RCODE.NOERROR
        live.upstream.force = "garbage"
        assert _rcode(udp_roundtrip(build_query("fresh1.example.test"), live.addr, 3)) == RCODE.NOERROR
    finally:
        live.upstream.force = None; good.stop()


@_bug("DNS-FZ-13", "STILL OPEN: CNAME cloaking: an answer whose CNAME target is on the blocklist is passed to the client; responses are never inspected (proxy.py:_resolve)")
def test_cname_to_blocked_domain_is_not_returned(live):
    resp = udp_roundtrip(build_query("cname1.example.test"), live.addr, 3)
    assert resp is None or not any("blocked.test" in str(rr.rdata) or "blocked.test" in str(rr.rname) for rr in DNSRecord.parse(resp).rr)


# DNS-FZ-14 (fixed; now a regression test): cache is keyed on (qname,qtype,qclass) only: a reply cached for an EDNS/DO client (with an OPT record) is replayed to a plain non-EDNS client, violating RFC 6891 (cache.py:cache_key/get)
def test_cached_edns_reply_not_sent_to_plain_client(live):
    udp_roundtrip(build_query("edns1.example.test", edns=4096, do=True), live.addr, 3)
    plain = DNSRecord.parse(udp_roundtrip(build_query("edns1.example.test"), live.addr, 3))
    assert not any(a.rtype == QTYPE.OPT for a in plain.ar)


@_bug("DNS-FZ-15", "STILL OPEN: cached replies echo the question name in the case of whichever client populated the cache, not the case of the current query, which breaks 0x20 case-randomising clients (cache.py:get)")
def test_cached_reply_echoes_query_case(live):
    udp_roundtrip(build_query("case1.example.test"), live.addr, 3)
    resp = DNSRecord.parse(udp_roundtrip(build_query("CaSe1.ExAmPlE.test"), live.addr, 3))
    assert str(resp.q.qname) == "CaSe1.ExAmPlE.test."


# DNS-FZ-16 (fixed; now a regression test): UDP/TCP handlers share one 32-thread pool with an unbounded queue; 32+ queries to an unresponsive upstream make blocked-name and cached answers wait (proxy.py:__init__ ThreadPoolExecutor, _handle)
def test_pool_exhaustion_by_slow_upstream_does_not_block_local_answers(live):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for i in range(64):
        s.sendto(build_query(f"drop{i}.example.test"), live.addr)
    time.sleep(0.1)
    t = time.time()
    resp = udp_roundtrip(build_query("x.blocked.test"), live.addr, 0.3)   # needs no upstream at all
    assert resp is not None and time.time() - t < 0.3


# DNS-FZ-17 (fixed; now a regression test): TCP connections are served from the same pool with only a per-recv timeout: 40 trickling half-open connections (1 byte / 0.3s) hold every worker so UDP queries starve (proxy.py:_handle_tcp, _receive_exact)
def test_slowloris_tcp_does_not_starve_udp(live):
    conns = []
    for _ in range(40):
        c = socket.create_connection(live.addr, timeout=2); c.sendall(b"\x04\x00"); conns.append(c)
    stop = threading.Event()
    def trickle():
        while not stop.is_set():
            for c in conns:
                try: c.sendall(b"\x01")
                except OSError: pass
            time.sleep(0.3)
    th = threading.Thread(target=trickle, daemon=True); th.start()
    try:
        time.sleep(0.2)
        assert udp_roundtrip(build_query("legit.example.test"), live.addr, 1.0) is not None
    finally:
        stop.set(); [c.close() for c in conns]


# DNS-FZ-18 (fixed; now a regression test): the executor work queue is unbounded: a UDP flood is queued without limit (RSS grew 88 MB -> 1.4 GB in 20 s at 70k pps) and legit service never recovers (proxy.py:serve_forever pool.submit)
def test_work_queue_is_bounded_under_flood(live):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for i in range(6000):
        s.sendto(build_query(f"drop-flood{i}.example.test"), live.addr)
        if i % 50 == 0:
            time.sleep(0.003)   # let the listener drain its socket buffer so packets are not lost before queuing
    time.sleep(0.5)
    # _BoundedPool: fixed workers fed by bounded queues (fast path + upstream path)
    qsize = live.proxy._pool.pending() + live.proxy._upstream_pool.pending()
    assert qsize < 1000, qsize


# DNS-FZ-19 (fixed; now a regression test): every unique blocked subdomain creates a new alert + traffic row (create_alert_once keys on the full domain), so DGA-style lookups flood the alerts table and DB (proxy.py:_process create_alert_once)
def test_blocked_subdomain_flood_does_not_flood_alerts(live, tmp_path):
    # Only THREAT-list blocks raise alerts now, so the flood has to hit a threat entry to mean anything.
    threats = CategoryManager(tmp_path / "cats")
    threats.replace(dns_categories.THREAT, {"malware.test"})
    live.proxy.categories = threats
    for i in range(150):
        assert _rcode(udp_roundtrip(build_query(f"dga{i}x.malware.test"), live.addr, 1)) == RCODE.NXDOMAIN
    live.proxy.flush_logs()
    with models.get_conn(live.db) as c:
        n = c.execute("select count(*) from alerts").fetchone()[0]
    assert 0 < n < 20, n   # still reported, but once per matched rule, not once per subdomain


@_bug("DNS-FZ-20", "STILL OPEN: a tiny EDNS query gets a ~4 KB UDP reply (response/request ~88x); the per-client rate limit bounds the volume but not the ratio, so it is still a LAN reflection amplifier, and an open-resolver amplifier when HOMERADAR_DNS_ALLOW_PUBLIC_CLIENTS is on (proxy.py:udp_size_limit/_MAX_UDP_LIMIT)")
def test_udp_amplification_ratio_is_limited(live):
    pkt = build_query("big1.example.test", "TXT", edns=4096)
    resp = udp_roundtrip(pkt, live.addr, 3)
    assert resp is not None and len(resp) / len(pkt) < 10
