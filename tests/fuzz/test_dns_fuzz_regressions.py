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
from tests.ports import free_port


def _bug(bug_id: str, reason: str):
    """Marker for a bug that is still open (none right now; kept for the next finding)."""
    return pytest.mark.xfail(strict=True, reason=f"{bug_id}: {reason}")


# ------------------------------------------------------------------ pure-function bugs
# DNS-FZ-01 (fixed; now a regression test): is_blocked() normalises the *query* name with the strict list-entry validator, so one label with a char outside [a-z0-9_-] makes a blocked parent domain resolve (blocklists.py normalize_domain/is_blocked)
@pytest.mark.parametrize(
    "name",
    ["a+b.evil.com", "*.evil.com", "x=y.evil.com", "\x00.evil.com", "é.evil.com", "a b.evil.com"],
)
def test_blocked_parent_with_odd_label_chars_is_still_blocked(tmp_path, name):
    bm = BlocklistManager(tmp_path / "bl.txt")
    bm.replace({"evil.com"})
    assert bm.is_blocked(name)


# DNS-FZ-02 (fixed; now a regression test): device allow/block rules use the same strict normaliser for the query name, so a per-device blocked_domains rule is bypassed by a label with a char outside [a-z0-9_-] (policy.py:_domain_matches)
def test_device_block_rule_not_bypassed_by_odd_label():
    policy = {"internet_enabled": True, "blocked_domains": ["kids.test"], "allowed_domains": []}
    assert POL.evaluate_policy(policy, "a+b.kids.test").blocked


# DNS-FZ-03 (fixed; now a regression test): per-device rules written as IDN ('bücher.de'), wildcard ('*.x.com')
# or leading-dot ('.x.com') were silently ignored. New saves of the wildcard / leading-dot forms are refused by
# the API (api/device_routes.py DevicePolicyUpdate); a rule ALREADY stored in that form (older version, restored
# backup) is now read as the suffix rule it meant (policy.py:normalize_rule) instead of never matching.
@pytest.mark.parametrize(
    "rule,query",
    [
        ("bücher.de", "xn--bcher-kva.de"),
        ("*.shop.test", "www.shop.test"),
        (".shop.test", "www.shop.test"),
        ("*.shop.test", "shop.test"),
        (" *.Shop.Test. ", "a.b.shop.test"),
    ],
)
def test_device_rule_forms_actually_match(rule, query):
    assert POL.evaluate_policy({"blocked_domains": [rule]}, query).blocked


# DNS-FZ-03: the same legacy spellings work as ALLOW rules and through the real decision pipeline, and a
# legacy rule never widens to something it did not say ('*.shop.test' is not 'test', not 'othershop.test').
@pytest.mark.parametrize("rule", ["*.shop.test", ".shop.test"])
def test_legacy_rule_forms_in_allow_lists_and_decide(rule):
    from backend.dns.decision import QueryContext, decide

    assert not POL.evaluate_policy(
        {"blocked_domains": ["shop.test"], "allowed_domains": [rule]}, "www.shop.test"
    ).blocked
    assert decide(QueryContext(domain="www.shop.test", policy={"blocked_domains": [rule]})).blocked
    for other in ("othershop.test", "test", "shop.test.evil.example", "www.shop.example"):
        assert not POL.evaluate_policy({"blocked_domains": [rule]}, other).blocked, other
        assert not decide(QueryContext(domain=other, policy={"blocked_domains": [rule]})).blocked, (
            other
        )


@pytest.mark.parametrize(
    "rule",
    [
        "*",
        "*.",
        ".",
        "*.*",
        "*.com",
        ".com",
        "**.shop.test",
        "*shop.test",
        "a.*.shop.test",
        "*.1.2.3.4",
    ],
)
def test_unusable_wildcard_rules_stay_inert(rule):
    assert POL.normalize_rule(rule) is None
    assert not POL.evaluate_policy({"blocked_domains": [rule]}, "www.shop.test").blocked


# DNS-FZ-24 (fixed; regression test): a damaged stored rule list (null, a bare string, non-string items)
# raised on every lookup for that device (policy.py:_entry_set).
@pytest.mark.parametrize(
    "policy,blocked",
    [
        ({"allowed_domains": None}, False),
        ({"blocked_domains": None}, False),
        ({"blocked_domains": [5, None, "kids.test"]}, True),
        ({"blocked_domains": "kids.test"}, True),
        ({"blocked_domains": {"kids.test": 1}}, False),
    ],
)
def test_damaged_rule_lists_do_not_crash(policy, blocked):
    assert (
        POL.evaluate_policy(policy, "www.kids.test", datetime(2025, 1, 1, 12, 0)).blocked is blocked
    )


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


# DNS-FZ-23 (fixed; regression test): a list line that looks like a mangled IP ('999.999.999.999') was stored as a
# domain although no lookup can ever match a numeric TLD (blocklists.py:normalize_domain vs query_suffixes)
def test_numeric_tld_entries_are_not_stored_as_domains(tmp_path):
    assert B.parse_blocklist("999.999.999.999\n0.0.0.0 1.2.3.04\nreal.example\n") == {
        "real.example"
    }
    bm = BlocklistManager(tmp_path / "bl.txt")
    bm.replace(B.parse_blocklist("999.999.999.999\nreal.example\n"))
    assert bm.is_blocked("x.real.example") and not bm.is_blocked("999.999.999.999")


# DNS-FZ-21 (fixed; now a regression test): normalize_domain never enforces the 253-char total name limit, so hostile list lines add unmatchable multi-hundred-byte entries (memory / blocklist.txt bloat) (blocklists.py:normalize_domain)
def test_overlong_domain_not_accepted():
    assert B.normalize_domain(".".join(["a" * 63] * 5)) is None


# ------------------------------------------------------------------ live proxy fixtures
@pytest.fixture
def live(patched_db, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DNS_TIMEOUT_SECONDS", 0.5)
    upstream = start_upstream(0)
    uport = upstream.addr[1]
    port = free_port()
    bm = BlocklistManager(tmp_path / "blocklist.txt")
    bm.replace({"blocked.test"})
    proxy = DNSProxy(
        bm, host="127.0.0.1", port=port, upstream=("127.0.0.1", uport), dynamic_upstream=False
    )
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    addr = ("127.0.0.1", port)
    for _ in range(50):
        if udp_roundtrip(build_query("warmup.example.test"), addr, 0.2):
            break
    yield type(
        "Live",
        (),
        {"addr": addr, "proxy": proxy, "upstream": upstream, "uport": uport, "db": patched_db},
    )
    proxy.stop()
    upstream.stop()


def _rcode(resp):
    return DNSRecord.parse(resp).header.rcode if resp else None


# ------------------------------------------------------------------ wire-level bugs
# DNS-FZ-07 (fixed; now a regression test): a packet with QR=1 (a *response*) is answered; two resolvers can ping-pong forever and it is a reflection primitive (proxy.py:_process/inspect_query never checks header.qr)
def test_response_packets_are_dropped(live):
    q = DNSRecord.question("x.blocked.test")
    q.header.qr = 1
    assert udp_roundtrip(q.pack(), live.addr, 1) is None


# DNS-FZ-08 (fixed; now a regression test): non-QUERY opcodes (IQUERY/STATUS/NOTIFY/UPDATE...) are forwarded upstream / answered NOERROR instead of NOTIMP (proxy.py:_process, error_response drops the opcode)
def test_non_query_opcode_gets_notimp_and_is_not_forwarded(live):
    before = live.upstream.counts.get("queries", 0)
    q = DNSRecord.question("opcode.example.test")
    q.header.opcode = 1
    resp = udp_roundtrip(q.pack(), live.addr, 2)
    assert _rcode(resp) == RCODE.NOTIMP and live.upstream.counts.get("queries", 0) == before


# DNS-FZ-09 (fixed; now a regression test): only question #1 is checked against blocklist/policy but the WHOLE packet (QDCOUNT=2) is forwarded upstream, so a second, blocked question rides along (proxy.py:inspect_query uses questions[0])
def test_multi_question_query_is_refused_not_forwarded(live):
    q = DNSRecord.question("second.example.test")
    q.add_question(DNSRecord.question("x.blocked.test").q)
    before = live.upstream.counts.get("queries", 0)
    udp_roundtrip(q.pack(), live.addr, 2)
    assert live.upstream.counts.get("queries", 0) == before


# DNS-FZ-10 (fixed; now a regression test): upstream reply is not validated (question section, txid, source address): a reply for ANOTHER name is relayed to the client AND cached under the asked name (proxy.py:_forward/_resolve, cache.py:put)
def test_reply_for_a_different_question_is_not_relayed_or_cached(live):
    resp = udp_roundtrip(build_query("wrongq1.example.test", qid=0x4242), live.addr, 3)
    if resp:
        x = DNSRecord.parse(resp)
        assert not any(str(rr.rdata) == "6.6.6.6" for rr in x.rr)
    assert live.proxy.cache.stats()["entries"] == 0 or all(
        "attacker" not in str(k) for k in live.proxy.cache._entries
    )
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
        assert (
            _rcode(udp_roundtrip(build_query("warm.example.test"), live.addr, 3)) == RCODE.NOERROR
        )
        live.upstream.force = "garbage"
        assert (
            _rcode(udp_roundtrip(build_query("fresh1.example.test"), live.addr, 3)) == RCODE.NOERROR
        )
    finally:
        live.upstream.force = None
        good.stop()


# DNS-FZ-13 (fixed; now a regression test): CNAME cloaking: an answer whose CNAME target is on the blocklist was passed to the client; responses were never inspected (proxy.py:_finish/_screen_aliases)
def test_cname_to_blocked_domain_is_not_returned(live):
    resp = udp_roundtrip(build_query("cname1.example.test"), live.addr, 3)
    assert resp is None or not any(
        "blocked.test" in str(rr.rdata) or "blocked.test" in str(rr.rname)
        for rr in DNSRecord.parse(resp).rr
    )


# DNS-FZ-13: the cloaked answer gets the SAME block reply as a direct hit, on every transport and from the
# cache, and is logged as a block in the target's category.
def test_cloaked_answer_is_blocked_like_a_direct_hit_and_logged(live):
    direct = DNSRecord.parse(
        udp_roundtrip(build_query("ads.blocked.test", edns=1232), live.addr, 3)
    )
    for attempt in range(3):  # first from upstream, then twice from the cache
        before = live.upstream.counts.get("queries", 0)
        raw = udp_roundtrip(build_query("cname2.example.test", edns=1232), live.addr, 3)
        cloaked = DNSRecord.parse(raw)
        assert cloaked.header.rcode == RCODE.NXDOMAIN and not cloaked.rr
        assert (
            [QTYPE[r.rtype] for r in cloaked.auth]
            == [QTYPE[r.rtype] for r in direct.auth]
            == ["SOA"]
        )
        assert (
            [o.code for r in cloaked.ar for o in r.rdata]
            == [o.code for r in direct.ar for o in r.rdata]
            == [15]
        )
        if attempt:
            assert (
                live.upstream.counts.get("queries", 0) == before
            )  # served (and screened) from the cache
    over_tcp = DNSRecord.parse(tcp_roundtrip(build_query("cname2.example.test"), live.addr, 3))
    assert over_tcp.header.rcode == RCODE.NXDOMAIN and not over_tcp.rr
    assert live.proxy.flush_logs()
    with models.get_conn(live.db) as c:
        rows = c.execute(
            "select was_blocked, block_category, threat_reason from traffic_logs where domain = 'cname2.example.test'"
        ).fetchall()
    assert len(rows) == 4
    for row in rows:
        assert row["was_blocked"] == 1 and row["block_category"] == dns_categories.ADS_TRACKERS
        assert "alias of ads.blocked.test" in row["threat_reason"]


def _proxy_with_canned_answers(tmp_path, blocked, answers):
    """A proxy whose upstream is a function: {qname: [zone lines]} -> reply (no sockets)."""
    from dnslib import RR as _RR

    bm = BlocklistManager(tmp_path / "blocklist.txt")
    bm.replace(set(blocked))
    proxy = DNSProxy(bm, port=0, dynamic_upstream=False)
    asked = []

    def forward(payload):
        req = DNSRecord.parse(payload)
        asked.append(str(req.q.qname))
        reply = req.reply()
        for line in answers.get(str(req.q.qname).rstrip(".").lower(), []):
            reply.add_answer(*_RR.fromZone(line))
        return reply.pack()

    proxy._forward = forward
    return proxy, asked


# DNS-FZ-13: ordinary CNAME chains (CDNs) still resolve; any blocked link in a longer chain, an HTTPS/SVCB
# alias-mode target, and a per-device blocked domain reached through an alias are all caught.
def test_cname_chain_screening_rules(patched_db, tmp_path):
    answers = {
        "www.shop.test": [
            "www.shop.test. 60 IN CNAME shop.cdn.test.",
            "shop.cdn.test. 60 IN CNAME edge7.cdn.test.",
            "edge7.cdn.test. 60 IN A 203.0.113.7",
        ],
        "deep.shop.test": [
            "deep.shop.test. 60 IN CNAME a.cdn.test.",
            "a.cdn.test. 60 IN CNAME x.tracker.test.",
            "x.tracker.test. 60 IN A 203.0.113.8",
        ],
        "svc.shop.test": ["svc.shop.test. 60 IN HTTPS 0 pool.tracker.test."],
        "game.shop.test": [
            "game.shop.test. 60 IN CNAME cdn.kidsgame.test.",
            "cdn.kidsgame.test. 60 IN A 203.0.113.9",
        ],
    }
    proxy, _ = _proxy_with_canned_answers(tmp_path, {"tracker.test"}, answers)
    with models.get_conn(patched_db) as c:
        kid = models.upsert_device(
            c, mac="aa:00:00:00:00:09", ip="10.0.0.9", hostname=None, vendor=None
        )
        models.set_device_policy(c, kid, blocked_domains=["kidsgame.test"])

    def ask(name, qtype="A", client="10.0.0.5"):
        return DNSRecord.parse(proxy._process(build_query(name, qtype), client))

    for _ in range(2):  # fresh, then cached
        ok = ask("www.shop.test")
        assert ok.header.rcode == RCODE.NOERROR and [QTYPE[r.rtype] for r in ok.rr] == [
            "CNAME",
            "CNAME",
            "A",
        ]
        assert ask("deep.shop.test").header.rcode == RCODE.NXDOMAIN
        assert ask("svc.shop.test", "HTTPS").header.rcode == RCODE.NXDOMAIN
        # the cached answer is shared, the decision is per device
        assert ask("game.shop.test").rr
        assert ask("game.shop.test", client="10.0.0.9").header.rcode == RCODE.NXDOMAIN
    proxy.stop()


# DNS-FZ-13: a DNAME moves a whole branch of names; it is screened like a CNAME whether or not the server
# also sends the CNAME it stands for, and even when the rule names only the moved name.
@pytest.mark.parametrize("with_cname", [True, False])
def test_dname_to_a_blocked_name_is_screened_like_a_cname(patched_db, tmp_path, with_cname):
    from dnslib import RR as _RR

    from backend.dns.cache import DNAME

    moves = {
        "a.b.old.test": ("old.test", "x.tracker.test", "a.b.x.tracker.test"),
        "one.old2.test": ("old2.test", "mixed.test", "one.mixed.test"),
        "two.old2.test": ("old2.test", "mixed.test", "two.mixed.test"),
        "fine.old3.test": ("old3.test", "cdn.test", "fine.cdn.test"),
    }
    proxy, asked = _proxy_with_canned_answers(tmp_path, {"tracker.test", "one.mixed.test"}, {})

    def forward(payload):
        req = DNSRecord.parse(payload)
        name = str(req.q.qname).rstrip(".")
        asked.append(name)
        owner, target, final = moves[name]
        reply = req.reply()
        reply.add_answer(_RR(owner, QTYPE.DNAME, rdata=DNAME(target), ttl=60))
        if with_cname:
            reply.add_answer(*_RR.fromZone(f"{name}. 60 IN CNAME {final}."))
        reply.add_answer(*_RR.fromZone(f"{final}. 60 IN A 203.0.113.8"))
        return reply.pack()
    proxy._forward = forward

    def ask(name):
        return DNSRecord.parse(proxy._process(build_query(name), "10.0.0.5"))
    for _ in range(2):   # fresh, then cached
        assert ask("a.b.old.test").header.rcode == RCODE.NXDOMAIN and not ask("a.b.old.test").rr
        assert ask("one.old2.test").header.rcode == RCODE.NXDOMAIN
        for name in ("two.old2.test", "fine.old3.test"):   # the rest of the branch keeps working
            answer = ask(name)
            assert answer.rr[0].rtype == QTYPE.DNAME and str(answer.rr[0].rdata) == moves[name][1] + "."
            assert answer.rr[-1].rtype == QTYPE.A
    assert sorted(asked) == sorted(moves)   # each resolved once, then served and screened from the cache
    assert proxy.flush_logs()
    with models.get_conn(patched_db) as c:
        reasons = {r[0] for r in c.execute("select threat_reason from traffic_logs where domain = 'a.b.old.test'")}
    assert len(reasons) == 1 and "alias of a.b.x.tracker.test" in reasons.pop()
    proxy.stop()


# DNS-FZ-13: a site the family allowlisted keeps working when it is served through an ad host (that is what the
# entry is for), but a THREAT-list alias still blocks it; a block-list update applies to already-cached answers.
def test_cname_screening_respects_allowlist_but_not_for_threats(patched_db, tmp_path):
    answers = {
        "news.shop.test": [
            "news.shop.test. 60 IN CNAME x.tracker.test.",
            "x.tracker.test. 60 IN A 203.0.113.8",
        ],
        "bad.shop.test": [
            "bad.shop.test. 60 IN CNAME c2.malware.test.",
            "c2.malware.test. 60 IN A 203.0.113.66",
        ],
        "late.shop.test": [
            "late.shop.test. 60 IN CNAME x.newtracker.test.",
            "x.newtracker.test. 60 IN A 203.0.113.5",
        ],
    }
    proxy, _ = _proxy_with_canned_answers(tmp_path, {"tracker.test"}, answers)
    threats = CategoryManager(tmp_path / "cats")
    threats.replace(dns_categories.THREAT, {"malware.test"})
    proxy.categories = threats
    with models.get_conn(patched_db) as c:
        dev = models.upsert_device(
            c, mac="aa:00:00:00:00:08", ip="10.0.0.8", hostname=None, vendor=None
        )
        models.set_device_policy(c, dev, allowed_domains=["shop.test"])

    def ask(name, client):
        return DNSRecord.parse(proxy._process(build_query(name), client))

    assert ask("news.shop.test", "10.0.0.5").header.rcode == RCODE.NXDOMAIN
    assert ask("news.shop.test", "10.0.0.8").rr  # allowlisted for this device
    assert (
        ask("bad.shop.test", "10.0.0.8").header.rcode == RCODE.NXDOMAIN
    )  # ...but never for a threat
    assert ask("late.shop.test", "10.0.0.5").rr
    proxy.blocklists.replace({"tracker.test", "newtracker.test"})
    assert (
        ask("late.shop.test", "10.0.0.5").header.rcode == RCODE.NXDOMAIN
    )  # cached answer, new list
    assert proxy.flush_logs()
    with models.get_conn(patched_db) as c:
        cats = [
            r[0]
            for r in c.execute(
                "select block_category from traffic_logs where domain = 'bad.shop.test'"
            )
        ]
        alerts = c.execute("select count(*) from alerts").fetchone()[0]
    assert cats == [dns_categories.THREAT] and alerts == 1
    proxy.stop()


# DNS-FZ-14 (fixed; now a regression test): cache is keyed on (qname,qtype,qclass) only: a reply cached for an EDNS/DO client (with an OPT record) is replayed to a plain non-EDNS client, violating RFC 6891 (cache.py:cache_key/get)
def test_cached_edns_reply_not_sent_to_plain_client(live):
    udp_roundtrip(build_query("edns1.example.test", edns=4096, do=True), live.addr, 3)
    plain = DNSRecord.parse(udp_roundtrip(build_query("edns1.example.test"), live.addr, 3))
    assert not any(a.rtype == QTYPE.OPT for a in plain.ar)


# DNS-FZ-15 (fixed; now a regression test): cached replies echoed the question name in the case of whichever client populated the cache, not the case of the current query, which breaks 0x20 case-randomising clients (cache.py:echo_question, used by proxy.py:_prepare/_resolve)
def test_cached_reply_echoes_query_case(live):
    udp_roundtrip(build_query("case1.example.test"), live.addr, 3)
    resp = DNSRecord.parse(udp_roundtrip(build_query("CaSe1.ExAmPlE.test"), live.addr, 3))
    assert str(resp.q.qname) == "CaSe1.ExAmPlE.test."


# DNS-FZ-15: every kind of reply (fresh, cached, over TCP, blocked, cloaked-CNAME block, negative) copies the
# question exactly as asked, byte for byte, and the answer records still parse and belong to the name.
@pytest.mark.parametrize(
    "name,qtype",
    [
        ("CaSe2.ExAmPlE.tEsT", "A"),
        ("cAsE3.eXaMpLe.TeSt", "AAAA"),
        ("X.bLoCkEd.TeSt", "A"),
        ("CnAmE3.eXample.Test", "A"),
        ("NxDomain2.Example.TEST", "A"),
    ],
)
def test_every_reply_copies_the_question_as_asked(live, name, qtype):
    udp_roundtrip(
        build_query(name.lower(), qtype), live.addr, 3
    )  # someone else fills the cache in lower case
    for send in (udp_roundtrip, udp_roundtrip, tcp_roundtrip):
        pkt = build_query(name, qtype, qid=0x2B2B)
        raw = send(pkt, live.addr, 3)
        end = pkt.index(b"\x00", 12) + 5
        assert raw[:2] == pkt[:2] and raw[12:end] == pkt[12:end]
        resp = DNSRecord.parse(raw)
        assert str(resp.q.qname) == name + "." and all(
            str(rr.rname).lower() == name.lower() + "." for rr in resp.rr
        )


def test_echo_question_never_touches_a_different_name():
    from backend.dns.cache import echo_question

    ask = build_query("AbC.example.test", qid=1)
    same = DNSRecord.parse(build_query("abc.example.test", qid=1)).reply().pack()
    other = DNSRecord.parse(build_query("xyz.example.test", qid=1)).reply().pack()
    assert str(DNSRecord.parse(echo_question(ask, same)).q.qname) == "AbC.example.test."
    assert echo_question(ask, other) == other
    for junk in (b"", b"\x00" * 12, ask[:20], same[:14]):
        assert echo_question(ask, junk) == junk and echo_question(junk, same) == same


# DNS-FZ-16 (fixed; now a regression test): UDP/TCP handlers share one 32-thread pool with an unbounded queue; 32+ queries to an unresponsive upstream make blocked-name and cached answers wait (proxy.py:__init__ ThreadPoolExecutor, _handle)
def test_pool_exhaustion_by_slow_upstream_does_not_block_local_answers(live):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for i in range(64):
        s.sendto(build_query(f"drop{i}.example.test"), live.addr)
    time.sleep(0.1)
    t = time.time()
    resp = udp_roundtrip(build_query("x.blocked.test"), live.addr, 0.3)  # needs no upstream at all
    assert resp is not None and time.time() - t < 0.3


# DNS-FZ-17 (fixed; now a regression test): TCP connections are served from the same pool with only a per-recv timeout: 40 trickling half-open connections (1 byte / 0.3s) hold every worker so UDP queries starve (proxy.py:_handle_tcp, _receive_exact)
def test_slowloris_tcp_does_not_starve_udp(live):
    conns = []
    for _ in range(40):
        c = socket.create_connection(live.addr, timeout=2)
        c.sendall(b"\x04\x00")
        conns.append(c)
    stop = threading.Event()

    def trickle():
        while not stop.is_set():
            for c in conns:
                try:
                    c.sendall(b"\x01")
                except OSError:
                    pass
            time.sleep(0.3)

    th = threading.Thread(target=trickle, daemon=True)
    th.start()
    try:
        time.sleep(0.2)
        assert udp_roundtrip(build_query("legit.example.test"), live.addr, 1.0) is not None
    finally:
        stop.set()
        [c.close() for c in conns]


# DNS-FZ-18 (fixed; now a regression test): the executor work queue is unbounded: a UDP flood is queued without limit (RSS grew 88 MB -> 1.4 GB in 20 s at 70k pps) and legit service never recovers (proxy.py:serve_forever pool.submit)
def test_work_queue_is_bounded_under_flood(live):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for i in range(6000):
        s.sendto(build_query(f"drop-flood{i}.example.test"), live.addr)
        if i % 50 == 0:
            time.sleep(
                0.003
            )  # let the listener drain its socket buffer so packets are not lost before queuing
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
        assert (
            _rcode(udp_roundtrip(build_query(f"dga{i}x.malware.test"), live.addr, 1))
            == RCODE.NXDOMAIN
        )
    live.proxy.flush_logs()
    with models.get_conn(live.db) as c:
        n = c.execute("select count(*) from alerts").fetchone()[0]
    assert 0 < n < 20, n  # still reported, but once per matched rule, not once per subdomain


# DNS-FZ-20 (fixed; now a regression test): a tiny EDNS query got a ~4 KB UDP reply (response/request ~88x), a reflection amplifier. UDP replies are now capped at 1232 bytes whatever the client advertises (bigger answers: TC=1, retry over TCP) and ANY over UDP gets a minimal RFC 8482 answer (proxy.py:udp_size_limit/_MAX_UDP_LIMIT/_minimal_any_reply)
def test_udp_amplification_ratio_is_limited(live):
    pkt = build_query("big1.example.test", "TXT", edns=4096)
    resp = udp_roundtrip(pkt, live.addr, 3)
    assert resp is not None and len(resp) / len(pkt) < 10


# DNS-FZ-20: an over-size answer is truncated (TC=1, question kept, no records) for every advertised size, and the
# full answer is still available over TCP, both fresh and from the cache.
@pytest.mark.parametrize("edns", [None, 512, 1232, 4096, 65535])
def test_big_answer_is_truncated_on_udp_and_complete_over_tcp(live, edns):
    pkt = build_query("big2.example.test", "TXT", edns=edns)
    for _ in range(2):
        raw = udp_roundtrip(pkt, live.addr, 3)
        short = DNSRecord.parse(raw)
        assert (
            short.header.tc == 1
            and not short.rr
            and str(short.q.qname) == "big2.example.test."
            and len(raw) <= 512
        )
        full = DNSRecord.parse(tcp_roundtrip(pkt, live.addr, 3))
        assert full.header.tc == 0 and len(full.rr) == 30


# DNS-FZ-20: the UDP reply never exceeds what the client can take: 512 bytes without EDNS, its advertised size
# with EDNS, and never more than 1232 bytes.
@pytest.mark.parametrize(
    "edns,limit",
    [(None, 512), (0, 512), (512, 512), (900, 900), (1232, 1232), (4096, 1232), (65535, 1232)],
)
def test_udp_reply_size_follows_the_client_and_is_capped(edns, limit):
    from backend.dns.proxy import truncate_for_udp, udp_size_limit

    pkt = build_query("sized.example.test", "TXT", edns=edns)
    assert udp_size_limit(pkt) == limit
    for size in (limit - 40, limit + 40):
        reply = DNSRecord.parse(pkt).reply()
        reply.add_answer(
            *__import__("dnslib").RR.fromZone(f'sized.example.test. 60 IN TXT "{"x" * 200}"') * 20
        )
        while len(reply.pack()) > size:
            reply.rr.pop()
        packed = reply.pack()
        out = truncate_for_udp(pkt, packed)
        assert len(out) <= limit
        assert (
            (out == packed)
            if len(packed) <= limit
            else (DNSRecord.parse(out).header.tc == 1 and len(out) < 100)
        )


# DNS-FZ-20: ANY over UDP is answered locally with one small HINFO record (RFC 8482) and is never sent upstream;
# a blocked name stays NXDOMAIN; ANY over TCP (source address proven by the handshake) still resolves.
def test_any_over_udp_is_minimal_and_not_forwarded(live):
    before = live.upstream.counts.get("queries", 0)
    for edns in (None, 4096):
        pkt = build_query("AnY1.example.test", "ANY", edns=edns)
        raw = udp_roundtrip(pkt, live.addr, 3)
        resp = DNSRecord.parse(raw)
        assert resp.header.rcode == RCODE.NOERROR and [QTYPE[r.rtype] for r in resp.rr] == ["HINFO"]
        assert str(resp.q.qname) == "AnY1.example.test." and len(raw) < len(pkt) * 3
        assert bool(edns) == any(a.rtype == QTYPE.OPT for a in resp.ar)
    assert live.upstream.counts.get("queries", 0) == before
    assert (
        _rcode(udp_roundtrip(build_query("x.blocked.test", "ANY"), live.addr, 3)) == RCODE.NXDOMAIN
    )
    over_tcp = DNSRecord.parse(tcp_roundtrip(build_query("any1.example.test", "ANY"), live.addr, 3))
    assert {QTYPE[r.rtype] for r in over_tcp.rr} == {"A", "AAAA", "TXT"}
    # ...and what TCP cached is not replayed to a UDP client
    again = DNSRecord.parse(udp_roundtrip(build_query("any1.example.test", "ANY"), live.addr, 3))
    assert [QTYPE[r.rtype] for r in again.rr] == ["HINFO"]


# DNS-FZ-20: the everyday lookups are untouched by the amplification limits.
@pytest.mark.parametrize("qtype", ["A", "AAAA", "TXT", "MX", "NS", "HTTPS"])
def test_normal_lookups_still_answer_over_udp(live, qtype):
    for edns in (None, 1232, 4096):
        resp = DNSRecord.parse(
            udp_roundtrip(
                build_query(f"normal-{qtype.lower()}.example.test", qtype, edns=edns), live.addr, 3
            )
        )
        assert resp.header.rcode == RCODE.NOERROR and resp.header.tc == 0
        assert (qtype == "HTTPS") or [QTYPE[r.rtype] for r in resp.rr] == [qtype]


# DNS-FZ-22 (fixed; regression test): a response packet (QR=1) from a source that is not a household address was
# answered with REFUSED when it reached DNSProxy._process/_prepare directly (the listeners drop such sources
# first, so this was not reachable from the wire; found by the in-process fuzzer).
def test_response_packet_from_public_source_gets_no_reply(live):
    q = DNSRecord.question("allowed.test", "ANY")
    q.header.qr = 1
    assert live.proxy._process(q.pack(), "8.8.8.8") is None
    assert (
        _rcode(live.proxy._process(DNSRecord.question("allowed.test").pack(), "8.8.8.8"))
        == RCODE.REFUSED
    )


# Overload shedding builds its SERVFAIL from the raw bytes; it must be the very packet the parsed path builds.
@pytest.mark.parametrize(
    "name,qtype,edns,rd",
    [
        ("a.example.test", "A", None, 1),
        ("MiXed.Example.TEST", "AAAA", 4096, 0),
        ("x." * 60 + "test", "TXT", 1232, 1),
    ],
)
def test_overload_reply_matches_parsed_servfail(name, qtype, edns, rd):
    from backend.dns.proxy import error_response, overload_reply

    pkt = build_query(name, qtype, rd=rd, edns=edns)
    assert overload_reply(pkt) == error_response(pkt, RCODE.SERVFAIL)
    for junk in (b"", pkt[:11], pkt[:15], pkt[:12] + b"\xc0\x0c" + pkt[14:]):
        assert overload_reply(junk) is None


# DNS-FZ-13: the household allowlist (the "Allow this site" button) is honoured the same way: the allowed site
# keeps working behind a tracker alias and during bedtime; a threat alias still blocks it until that alias itself
# is allowed with the explicit "yes, even though it is dangerous" confirmation.
def test_cname_screening_with_household_allowlist(patched_db, tmp_path):
    from backend.dns import allowlist

    answers = {
        "app.shop.test": [
            "app.shop.test. 60 IN CNAME x.tracker.test.",
            "x.tracker.test. 60 IN A 203.0.113.8",
        ],
        "bad.shop.test": [
            "bad.shop.test. 60 IN CNAME c2.malware.test.",
            "c2.malware.test. 60 IN A 203.0.113.66",
        ],
    }
    proxy, _ = _proxy_with_canned_answers(tmp_path, {"tracker.test"}, answers)
    threats = CategoryManager(tmp_path / "cats")
    threats.replace(dns_categories.THREAT, {"malware.test"})
    proxy.categories = threats
    with models.get_conn(patched_db) as c:
        kid = models.upsert_device(
            c, mac="aa:00:00:00:00:07", ip="10.0.0.7", hostname=None, vendor=None
        )
        models.set_device_policy(
            c, kid, block_start="00:00", block_end="23:59:59"
        )  # bedtime all day

    def rcode(name, client="10.0.0.5"):
        return DNSRecord.parse(proxy._process(build_query(name), client)).header.rcode

    try:
        assert rcode("app.shop.test") == RCODE.NXDOMAIN
        allowlist.add("shop.test", "household")
        proxy.invalidate_snapshot()
        assert rcode("app.shop.test") == RCODE.NOERROR
        assert (
            rcode("app.shop.test", "10.0.0.7") == RCODE.NOERROR
        )  # allowed through bedtime, alias included
        assert rcode("bad.shop.test") == RCODE.NXDOMAIN  # a dangerous alias is still blocked
        allowlist.add("malware.test", "household")  # allowed, but not confirmed as a threat
        assert rcode("bad.shop.test") == RCODE.NXDOMAIN
        allowlist.add("malware.test", "household", threat_confirmed=True)
        assert rcode("bad.shop.test") == RCODE.NOERROR
    finally:
        allowlist.invalidate()
        proxy.stop()
