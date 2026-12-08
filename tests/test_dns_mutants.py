"""Behaviour tests for dns/policy.py, dns/cache.py and dns/blocklists.py.

Written to kill survivors found by mutation testing (docs/quality/MUTATION_TESTING.md):
policy precedence, quiet-hour boundaries across midnight, TTL maths, LRU order,
blocklist parsing and update safety.
"""
from __future__ import annotations

import io
import urllib.error
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from dnslib import A, DNSRecord, QTYPE, RCODE, RR, EDNS0

from backend.dns import blocklists as bl
from backend.dns import policy as pol
from backend.dns.cache import DNSCache, cache_key

# ======================================================================
# policy.py
# ======================================================================

NOW = datetime(2026, 3, 4, 12, 0)


def test_no_policy_never_blocks():
    assert pol.evaluate_policy(None, "x.example.com") == pol.PolicyDecision(False)
    assert pol.evaluate_policy({}, "x.example.com") == pol.PolicyDecision(False)


def test_paused_internet_blocks_everything_with_reason():
    d = pol.evaluate_policy({"internet_enabled": False}, "anything.example.com", NOW)
    assert d == pol.PolicyDecision(True, "internet paused for device")
    # enabled by default when key absent, and explicitly True
    assert not pol.evaluate_policy({"internet_enabled": True}, "a.example.com", NOW).blocked
    assert not pol.evaluate_policy({"blocked_domains": []}, "a.example.com", NOW).blocked


def test_pause_beats_allow_list():
    d = pol.evaluate_policy(
        {"internet_enabled": False, "allowed_domains": ["school.edu"]}, "www.school.edu", NOW
    )
    assert d.blocked and d.reason == "internet paused for device"


def test_custom_block_rule_matches_parents_only_not_suffix_strings():
    p = {"blocked_domains": ["Games.Example.com."]}
    d = pol.evaluate_policy(p, "cdn.games.example.com", NOW)
    assert d == pol.PolicyDecision(True, "custom device domain rule")
    assert pol.evaluate_policy(p, "games.example.com", NOW).blocked
    assert pol.evaluate_policy(p, "GAMES.EXAMPLE.COM.", NOW).blocked
    assert not pol.evaluate_policy(p, "example.com", NOW).blocked  # parent of rule
    assert not pol.evaluate_policy(p, "notgames.example.com", NOW).blocked
    assert not pol.evaluate_policy(p, "games.example.com.evil.org", NOW).blocked


def test_bare_tld_entries_and_junk_never_match():
    assert not pol._domain_matches("a.example.com", ["com"])
    assert not pol._domain_matches("com", ["com"])
    assert not pol._domain_matches("", ["example.com"])
    assert not pol._domain_matches("10.0.0.1", ["example.com"])
    assert not pol._domain_matches("a.example.com", [])
    assert not pol._domain_matches("a.example.com", ["", "# comment"])
    assert pol._domain_matches("example.com", ["example.com"])  # exact
    assert pol._domain_matches("a.b.example.com", ["b.example.com"])


def test_allow_beats_block_and_schedule():
    p = {
        "allowed_domains": ["homework.org"],
        "blocked_domains": ["homework.org"],
        "block_start": "00:00",
        "block_end": "23:59",
    }
    assert not pol.evaluate_policy(p, "api.homework.org", datetime(2026, 1, 1, 3, 0)).blocked


def test_block_rule_beats_schedule_reason():
    p = {"blocked_domains": ["x.com"], "block_start": "00:00", "block_end": "23:59"}
    d = pol.evaluate_policy(p, "x.com", datetime(2026, 1, 1, 3, 0))
    assert d.reason == "custom device domain rule"


@pytest.mark.parametrize(
    "hhmm,expected",
    [
        ("20:59", False),
        ("21:00", True),  # start inclusive
        ("23:59", True),
        ("00:00", True),  # past midnight
        ("06:59", True),
        ("07:00", False),  # end exclusive
        ("12:00", False),
    ],
)
def test_overnight_quiet_hours_boundaries(hhmm, expected):
    h, m = map(int, hhmm.split(":"))
    p = {"block_start": "21:00", "block_end": "07:00"}
    d = pol.evaluate_policy(p, "a.example.com", datetime(2026, 1, 1, h, m))
    assert d.blocked is expected
    if expected:
        assert d.reason == "scheduled pause 21:00:00-07:00:00"
    else:
        assert d.reason is None


@pytest.mark.parametrize(
    "hhmm,expected",
    [("08:59", False), ("09:00", True), ("12:00", True), ("16:59", True), ("17:00", False)],
)
def test_same_day_window_boundaries(hhmm, expected):
    h, m = map(int, hhmm.split(":"))
    p = {"block_start": "09:00", "block_end": "17:00"}
    assert pol.evaluate_policy(p, "a.example.com", datetime(2026, 1, 1, h, m)).blocked is expected


def test_seconds_matter_at_window_edges():
    p = {"block_start": "21:00", "block_end": "07:00"}
    assert pol.evaluate_policy(p, "a.example.com", datetime(2026, 1, 1, 20, 59, 59)).blocked is False
    assert pol.evaluate_policy(p, "a.example.com", datetime(2026, 1, 1, 21, 0, 0)).blocked is True
    assert pol.evaluate_policy(p, "a.example.com", datetime(2026, 1, 1, 6, 59, 59)).blocked is True
    assert pol.evaluate_policy(p, "a.example.com", datetime(2026, 1, 1, 7, 0, 0)).blocked is False


def test_timezone_aware_now_uses_wall_clock_not_utc():
    zone = ZoneInfo("America/New_York")
    p = {"block_start": "21:00", "block_end": "07:00"}
    late = datetime(2026, 1, 1, 22, 0, tzinfo=zone)  # 03:00 UTC next day, still quiet
    noon = datetime(2026, 1, 1, 12, 0, tzinfo=zone)
    assert pol.evaluate_policy(p, "a.example.com", late).blocked
    assert not pol.evaluate_policy(p, "a.example.com", noon).blocked


def test_incomplete_or_invalid_schedule_does_not_block():
    t = datetime(2026, 1, 1, 23, 0)
    for p in (
        {"block_start": "21:00"},
        {"block_end": "07:00"},
        {"block_start": "", "block_end": ""},
        {"block_start": "nope", "block_end": "07:00"},
        {"block_start": "21:00", "block_end": "25:99"},
        {"block_start": "21:00", "block_end": "21:00"},  # equal => empty, not 24h
    ):
        assert not pol.evaluate_policy(p, "a.example.com", t).blocked, p


def test_schedule_window_and_parse_helpers():
    assert pol.schedule_window(None) is None
    assert pol.schedule_window({}) is None
    assert pol.schedule_window({"block_start": "21:00", "block_end": "07:30"}) == (
        time(21, 0),
        time(7, 30),
    )
    assert pol.schedule_window({"block_start": "09:00", "block_end": "09:00"}) is None
    assert pol.is_valid_clock("21:00") and pol.is_valid_clock("07:30:00")
    assert not pol.is_valid_clock(None) and not pol.is_valid_clock("")
    assert not pol.is_valid_clock("24:00") and not pol.is_valid_clock("abc")


def test_in_window_direct():
    assert pol.in_window(time(9), time(17), time(9))
    assert not pol.in_window(time(9), time(17), time(17))
    assert pol.in_window(time(22), time(6), time(22))
    assert pol.in_window(time(22), time(6), time(5, 59, 59))
    assert not pol.in_window(time(22), time(6), time(6))
    assert not pol.in_window(time(22), time(6), time(21, 59, 59))


def test_resolve_timezone():
    assert pol.resolve_timezone(None) is None
    assert pol.resolve_timezone("") is None
    assert pol.resolve_timezone("Not/AZone") is None
    assert str(pol.resolve_timezone("Europe/Paris")) == "Europe/Paris"


def test_timezone_for_precedence(monkeypatch):
    monkeypatch.setenv("HOMERADAR_TIMEZONE", "Asia/Tokyo")
    monkeypatch.setenv("TZ", "Europe/Paris")
    zone, name, source = pol.timezone_for("America/Chicago")
    assert (name, source) == ("America/Chicago", "household") and str(zone) == "America/Chicago"
    zone, name, source = pol.timezone_for(None)
    assert (name, source) == ("Asia/Tokyo", "environment")
    zone, name, source = pol.timezone_for("Bad/Zone")  # bad household falls to env
    assert name == "Asia/Tokyo"
    monkeypatch.delenv("HOMERADAR_TIMEZONE")
    assert pol.timezone_for(None)[1] == "Europe/Paris"
    monkeypatch.setenv("TZ", "Bad/Zone")
    zone, name, source = pol.timezone_for(None)
    assert zone is None and source == "system"


def test_unknown_timezone_warning_names_the_bad_value(caplog):
    import logging

    with caplog.at_level(logging.WARNING, logger="homeradar.policy"):
        assert pol.resolve_timezone("Mars/Olympus") is None
    assert "Unknown household timezone 'Mars/Olympus'; using the system clock" in caplog.text


def test_system_fallback_reports_real_local_zone_name(monkeypatch):
    monkeypatch.delenv("HOMERADAR_TIMEZONE", raising=False)
    monkeypatch.delenv("TZ", raising=False)
    zone, name, source = pol.timezone_for(None)
    assert zone is None and source == "system"
    assert name == str(datetime.now().astimezone().tzname()) != "None"
    # household_now with no usable zone is the (aware) system clock
    assert pol.household_now(None).utcoffset() is not None


def test_household_now_uses_requested_zone(monkeypatch):
    monkeypatch.delenv("HOMERADAR_TIMEZONE", raising=False)
    monkeypatch.delenv("TZ", raising=False)
    now = pol.household_now("Asia/Tokyo")
    assert str(now.tzinfo) == "Asia/Tokyo"
    assert pol.household_now(None).tzinfo is not None


def test_next_schedule_change_open_and_close():
    start, end = time(21, 0), time(7, 0)
    # daytime: next change is tonight's start
    assert pol.next_schedule_change(start, end, datetime(2026, 1, 1, 12, 0)) == datetime(2026, 1, 1, 21, 0)
    # evening (inside window): next change is tomorrow 07:00
    assert pol.next_schedule_change(start, end, datetime(2026, 1, 1, 22, 0)) == datetime(2026, 1, 2, 7, 0)
    # after midnight (inside window): 07:00 same day
    assert pol.next_schedule_change(start, end, datetime(2026, 1, 2, 3, 0)) == datetime(2026, 1, 2, 7, 0)
    # exactly at the start boundary: we are inside; change at next 07:00
    assert pol.next_schedule_change(start, end, datetime(2026, 1, 1, 21, 0)) == datetime(2026, 1, 2, 7, 0)
    # exactly at end boundary: outside, next change is that evening
    assert pol.next_schedule_change(start, end, datetime(2026, 1, 2, 7, 0)) == datetime(2026, 1, 2, 21, 0)
    # seconds/microseconds are dropped from the boundary
    got = pol.next_schedule_change(time(9, 0), time(17, 30), datetime(2026, 1, 1, 8, 0, 5, 123))
    assert got == datetime(2026, 1, 1, 9, 0, 0, 0)
    got = pol.next_schedule_change(time(9, 0, 30), time(17, 30), datetime(2026, 1, 1, 8, 0))
    assert got == datetime(2026, 1, 1, 9, 0, 30)
    # same-day window, already past close => tomorrow's open
    assert pol.next_schedule_change(time(9), time(17), datetime(2026, 1, 1, 18, 0)) == datetime(2026, 1, 2, 9, 0)


# ======================================================================
# cache.py
# ======================================================================

def _resp(name="example.test", ttl=120, request_id=42, rcode=RCODE.NOERROR, answers=1, extra=None):
    q = DNSRecord.question(name)
    q.header.id = request_id
    r = q.reply()
    r.header.rcode = rcode
    for i in range(answers):
        r.add_answer(RR(name, QTYPE.A, rdata=A(f"192.0.2.{i + 1}"), ttl=ttl))
    for rr in extra or []:
        r.add_ar(rr)
    return r.pack()


def _key(name="example.test"):
    return cache_key(DNSRecord.question(name).pack())


def test_cache_key_is_case_insensitive_and_includes_type_and_class():
    # (name, type, class, edns, DO, CD, RD): everything that can change the answer
    plain = ("example.test.", QTYPE.A, 1, False, False, False, True)
    assert cache_key(DNSRecord.question("EXAMPLE.test").pack()) == plain
    k_aaaa = cache_key(DNSRecord.question("example.test", "AAAA").pack())
    assert k_aaaa == ("example.test.", QTYPE.AAAA, 1, False, False, False, True)
    assert k_aaaa != _key("example.test")


def test_cache_key_separates_edns_dnssec_and_recursion_variants():
    from dnslib import EDNS0

    def key(edns=None, cd=0, rd=1):
        q = DNSRecord.question("example.test")
        q.header.cd = cd
        q.header.rd = rd
        if edns is not None:
            q.add_ar(EDNS0(flags=edns, udp_len=1232))
        return cache_key(q.pack())

    assert key() == ("example.test.", QTYPE.A, 1, False, False, False, True)
    assert key(edns="") == ("example.test.", QTYPE.A, 1, True, False, False, True)
    # a DNSSEC (DO) or checking-disabled query must never share a plain answer
    assert key(edns="do") == ("example.test.", QTYPE.A, 1, True, True, False, True)
    assert key(cd=1) == ("example.test.", QTYPE.A, 1, False, False, True, True)
    assert key(rd=0) == ("example.test.", QTYPE.A, 1, False, False, False, False)


def test_cache_constructor_clamps_and_starts_empty():
    c = DNSCache(capacity=0, max_ttl=0)
    assert c.capacity == 1 and c.max_ttl == 1
    c = DNSCache(capacity=-5, max_ttl=-5)
    assert c.capacity == 1 and c.max_ttl == 1
    assert DNSCache().capacity == 4096 and DNSCache().max_ttl == 3600
    assert DNSCache().stats() == {"entries": 0, "capacity": 4096, "hits": 0, "misses": 0, "hit_rate": 0.0}


def test_put_only_caches_successful_answers():
    c = DNSCache()
    k = _key()
    assert c.put(k, _resp()) is True
    assert c.put(_key("b.test"), _resp("b.test", rcode=RCODE.NXDOMAIN)) is False
    assert c.put(_key("c.test"), _resp("c.test", rcode=RCODE.SERVFAIL)) is False
    assert c.put(_key("d.test"), _resp("d.test", answers=0)) is False
    assert c.put(_key("e.test"), _resp("e.test", ttl=0)) is False
    assert c.stats()["entries"] == 1


def test_put_uses_smallest_answer_ttl_capped_by_max_ttl():
    c = DNSCache(max_ttl=100)
    q = DNSRecord.question("m.test")
    r = q.reply()
    r.add_answer(RR("m.test", QTYPE.A, rdata=A("192.0.2.1"), ttl=500))
    r.add_answer(RR("m.test", QTYPE.A, rdata=A("192.0.2.2"), ttl=30))
    k = cache_key(q.pack())
    with patch("backend.dns.cache.time.monotonic", side_effect=[0.0, 10.0]):
        assert c.put(k, r.pack())
        got = DNSRecord.parse(c.get(k, 1))
    assert all(rr.ttl == 20 for rr in got.rr)  # min(30)-10, not 500 or the cap

    c2 = DNSCache(max_ttl=100)
    q2 = DNSRecord.question("m2.test")
    r2 = q2.reply()
    r2.add_answer(RR("m2.test", QTYPE.A, rdata=A("192.0.2.1"), ttl=500))
    with patch("backend.dns.cache.time.monotonic", side_effect=[0.0, 10.0]):
        c2.put(cache_key(q2.pack()), r2.pack())
        got = DNSRecord.parse(c2.get(cache_key(q2.pack()), 1))
    assert got.rr[0].ttl == 90  # capped at max_ttl=100 then aged 10s


def test_entry_expires_exactly_at_ttl():
    c = DNSCache()
    k = _key()
    with patch("backend.dns.cache.time.monotonic", side_effect=[0.0, 119.9, 120.0]):
        c.put(k, _resp(ttl=120))
        assert c.get(k, 1) is not None
        assert c.get(k, 1) is None  # expires == now => expired
    s = c.stats()
    assert s["hits"] == 1 and s["misses"] == 1 and s["entries"] == 0
    assert s["hit_rate"] == 0.5


def test_miss_counts_and_unknown_key():
    c = DNSCache()
    assert c.get(_key("nothing.test"), 1) is None
    assert c.stats()["misses"] == 1 and c.stats()["hits"] == 0


def test_cached_reply_keeps_request_id_ttl_and_all_sections():
    c = DNSCache()
    q = DNSRecord.question("s.test")
    r = q.reply()
    r.add_answer(RR("s.test", QTYPE.A, rdata=A("192.0.2.1"), ttl=100))
    r.add_auth(RR("test", QTYPE.A, rdata=A("192.0.2.9"), ttl=1000))
    r.add_ar(RR("ns.test", QTYPE.A, rdata=A("192.0.2.8"), ttl=50))
    r.header.id = 7
    k = cache_key(q.pack())
    with patch("backend.dns.cache.time.monotonic", side_effect=[0.0, 40.0]):
        c.put(k, r.pack())
        got = DNSRecord.parse(c.get(k, 31337))
    assert got.header.id == 31337
    assert got.rr[0].ttl == 60
    assert got.auth[0].ttl == 60  # clamped to remaining, was 1000
    assert got.ar[0].ttl == 50  # lower than remaining stays


def test_cache_does_not_extend_ttl_beyond_original():
    c = DNSCache()
    k = _key()
    with patch("backend.dns.cache.time.monotonic", side_effect=[0.0, 0.0]):
        c.put(k, _resp(ttl=60))
        got = DNSRecord.parse(c.get(k, 1))
    assert got.rr[0].ttl == 60


def test_stored_id_is_zeroed_and_opt_record_untouched():
    c = DNSCache()
    q = DNSRecord.question("o.test")
    q.add_ar(EDNS0(flags="do", udp_len=1232))  # DO bit lives in the "ttl" field
    r = q.reply()
    r.add_answer(RR("o.test", QTYPE.A, rdata=A("192.0.2.1"), ttl=100))
    r.add_ar(EDNS0(flags="do", udp_len=1232))
    k = cache_key(q.pack())
    opt_ttl = DNSRecord.parse(r.pack()).ar[0].ttl
    with patch("backend.dns.cache.time.monotonic", side_effect=[0.0, 90.0]):
        c.put(k, r.pack())
        stored = DNSRecord.parse(c._entries[k][2])
        assert stored.header.id == 0
        got = DNSRecord.parse(c.get(k, 5))
    assert got.ar[0].ttl == opt_ttl != 0
    assert got.rr[0].ttl == 10


def test_lru_eviction_order_and_get_refreshes_recency():
    c = DNSCache(capacity=2)
    a, b, d = _key("a.test"), _key("b.test"), _key("d.test")
    c.put(a, _resp("a.test"))
    c.put(b, _resp("b.test"))
    assert c.get(a, 1) is not None  # a becomes most-recent
    c.put(d, _resp("d.test"))  # evicts b, not a
    assert c.get(b, 1) is None
    assert c.get(a, 1) is not None
    assert c.get(d, 1) is not None
    assert c.stats()["entries"] == 2


def test_overwriting_key_refreshes_recency_and_value():
    c = DNSCache(capacity=2)
    a, b, d = _key("a.test"), _key("b.test"), _key("d.test")
    c.put(a, _resp("a.test"))
    c.put(b, _resp("b.test"))
    c.put(a, _resp("a.test"))  # re-put a => b is now the oldest
    c.put(d, _resp("d.test"))
    assert c.get(b, 1) is None and c.get(a, 1) is not None


def test_clear_resets_entries_and_counters_and_stats_rounding():
    c = DNSCache()
    k = _key()
    c.put(k, _resp())
    c.get(k, 1)
    c.get(_key("zz.test"), 1)
    c.get(_key("zz.test"), 1)
    assert c.stats()["hit_rate"] == round(1 / 3, 3) == 0.333
    c.clear()
    assert c.stats() == {"entries": 0, "capacity": 4096, "hits": 0, "misses": 0, "hit_rate": 0.0}
    assert c.get(k, 1) is None


# ======================================================================
# blocklists.py
# ======================================================================

@pytest.mark.parametrize(
    "value,expected",
    [
        ("Example.COM", "example.com"),
        ("  example.com.  ", "example.com"),
        ("sub-1.ex_ample.co.uk", "sub-1.ex_ample.co.uk"),
        ("", None),
        ("   ", None),
        ("#comment.com", None),
        ("!adblock.com", None),
        ("[Adblock Plus].com", None),
        ("http://example.com", None),
        ("example.com/path", None),
        ("example", None),
        ("localhost", None),
        ("localhost.localdomain", None),
        ("local", None),
        ("broadcasthost", None),
        ("127.0.0.1", None),
        ("::1", None),
        ("a b.com", None),
        ("a..com", None),
        (".com", None),
        ("a" * 63 + ".com", "a" * 63 + ".com"),
        ("a" * 64 + ".com", None),
        ("exa$mple.com", None),
        ("exämple.com", "xn--exmple-cua.com"),  # IDN entries are stored as punycode
        ("EXÄMPLE.com", "xn--exmple-cua.com"),
        ("-ok.com", "-ok.com"),
        ("0.com", "0.com"),
        ("Z9.com", "z9.com"),
    ],
)
def test_normalize_domain_table(value, expected):
    assert bl.normalize_domain(value) == expected


def test_parse_blocklist_formats_and_comments():
    text = "\n".join(
        [
            "# full comment",
            "",
            "0.0.0.0 ads.example.com",
            "127.0.0.1 track.example.com other.example.net  # trailing comment",
            ":: v6.example.org",
            "192.168.1.1 router.lan.com",  # not a hosts-file sink address: prose, ignored
            "||adblock.example.com^",
            "||important.example.com^$important",
            "||limited.example.com^$third-party",  # option-limited rule: would over-block
            "*.wild.example.com",
            "plain.example.com",
            "ONE.example.com two.example.com",  # several words, not a hosts entry: prose
            "cosmetic.example.com##.banner",
            "! see comment.example.org for details",
            "localhost",
            "0.0.0.0 localhost",
            "||^",
        ]
    )
    got = bl.parse_blocklist(text)
    assert got == {
        "ads.example.com",
        "track.example.com",
        "other.example.net",
        "v6.example.org",
        "adblock.example.com",
        "important.example.com",
        "wild.example.com",
        "plain.example.com",
    }


def test_parse_blocklist_exception_rules_apply_to_the_exact_domain_only():
    text = "ads.example.com\nsub.ads.example.com\nkeep.example.com\n@@||ads.example.com^\n@@plain.example.com\n"
    blocked, exceptions = bl.parse_blocklist_rules(text)
    assert blocked == {"ads.example.com", "sub.ads.example.com", "keep.example.com"}
    assert exceptions == {"ads.example.com"}  # "@@" without "||" is not a domain rule
    assert bl.parse_blocklist(text) == {"sub.ads.example.com", "keep.example.com"}


def test_parse_blocklist_hosts_line_drops_only_the_address():
    # first field is a sink address => skipped; the domain after it is kept
    assert bl.parse_blocklist("0.0.0.0 a.example.com") == {"a.example.com"}
    # every name after a sink address is kept
    assert bl.parse_blocklist("127.0.0.1 a.example.com b.example.com") == {"a.example.com", "b.example.com"}
    # a line of several words that does not start with a sink address is prose,
    # not a list of domains, so nothing on it is blocked
    assert bl.parse_blocklist("b.example.com c.example.com") == set()
    assert bl.parse_blocklist("b.example.com") == {"b.example.com"}


def test_blocklist_manager_matching(tmp_path: Path):
    p = tmp_path / "list.txt"
    p.write_text("ads.example.com\nbad.org\n")
    m = bl.BlocklistManager(p)
    assert m.count == 2
    assert m.is_blocked("ads.example.com")
    assert m.is_blocked("ADS.example.com.")
    assert m.is_blocked("x.y.ads.example.com")
    assert m.is_blocked("bad.org")
    assert not m.is_blocked("example.com")  # parent of a listed domain
    assert not m.is_blocked("org")
    assert not m.is_blocked("notbad.org")
    assert not m.is_blocked("bad.org.evil.net")
    assert not m.is_blocked("")
    assert not m.is_blocked("127.0.0.1")


def test_manager_load_missing_file_and_reload(tmp_path: Path):
    m = bl.BlocklistManager(tmp_path / "nope.txt")
    assert m.count == 0 and m.load() == 0
    (tmp_path / "nope.txt").write_text("a.example.com\nb.example.com\n")
    assert m.load() == 2 and m.count == 2
    (tmp_path / "nope.txt").write_bytes(b"c.example.com\n\xff\xfe junk\n")
    assert m.load() >= 1 and m.is_blocked("c.example.com") and not m.is_blocked("a.example.com")


def test_replace_persists_sorted_and_creates_parent(tmp_path: Path):
    p = tmp_path / "nested" / "dir" / "list.txt"
    m = bl.BlocklistManager(p)
    m.replace({"b.example.com", "a.example.com"})
    assert p.read_text() == "a.example.com\nb.example.com\n"
    assert m.count == 2
    assert list(p.parent.iterdir()) == [p]
    # replace() must copy: mutating the caller's set afterwards must not alter state
    src = {"z.example.com"}
    m.replace(src)
    src.add("y.example.com")
    assert m.count == 1
    assert bl.BlocklistManager(p).count == 1


@pytest.mark.parametrize(
    "url,ok",
    [
        ("https://lists.example.com/hosts.txt", True),
        ("HTTPS://lists.example.com/hosts.txt", True),
        ("http://lists.example.com/hosts.txt", False),
        ("ftp://lists.example.com/h", False),
        ("https://", False),
        ("/relative", False),
        ("https://user:pw@lists.example.com/h", False),
        ("https://user@lists.example.com/h", False),
        ("file:///etc/passwd", False),
    ],
)
def test_validated_https_url(url, ok):
    if ok:
        assert bl._validated_https_url(url)
    else:
        with pytest.raises(ValueError):
            bl._validated_https_url(url)


def test_friendly_errors():
    http = urllib.error.HTTPError("https://h.example.com/x", 503, "no", {}, io.BytesIO())
    assert bl.friendly_update_error("https://h.example.com/x", http) == (
        "h.example.com answered with an error (HTTP 503). We'll try again later."
    )
    assert bl.friendly_update_error("http://h.example.com/x", ValueError("x")) == (
        "This blocklist address isn't a valid HTTPS link."
    )
    assert bl.friendly_update_error("https://h.example.com/x", OSError("down")) == (
        "Couldn't reach h.example.com. Check the internet connection."
    )
    # no hostname => the raw source is named
    assert "not-a-url" in bl.friendly_update_error("not-a-url", OSError("x"))


def test_summarize_update_messages_and_shape():
    ok = bl.UpdateResult("https://a.example.com", 5, "ok")
    bad = bl.UpdateResult("https://b.example.com", 0, "error", "boom", "friendly")
    s = bl.summarize_update([ok, ok], 12345)
    assert s["ok"] is True
    assert s["message"] == "Blocklists updated. Blocking 12,345 known bad domains."
    s = bl.summarize_update([bad, bad], 1234)
    assert s["ok"] is False
    assert s["message"].startswith("Couldn't update the blocklists just now")
    assert "(1,234 domains)" in s["message"]
    s = bl.summarize_update([ok, bad], 7)
    assert s["ok"] is False
    assert s["message"].startswith("Updated 1 of 2 blocklists.")
    assert s["domain_count"] == 7
    assert s["sources"][0] == {
        "url": "https://a.example.com",
        "ok": True,
        "domain_count": 5,
        "error_friendly": None,
        "error_detail": None,
    }
    assert s["sources"][1] == {
        "url": "https://b.example.com",
        "ok": False,
        "domain_count": 0,
        "error_friendly": "friendly",
        "error_detail": "boom",
    }


class _FakeResp:
    def __init__(self, body: str):
        self._b = body.encode()
        self.read_size = None

    def read(self, n=-1):
        # like a real response: hand the body out in chunks, then b"" at EOF
        if self.read_size is None:
            self.read_size = n
        chunk, self._b = (self._b, b"") if n is None or n < 0 else (self._b[:n], self._b[n:])
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _patch_urlopen(monkeypatch, mapping, calls=None):
    # bl._open_once is the single place a download touches the network
    def fake(request, timeout=None, context=None):
        if calls is not None:
            calls.append((request, timeout, context))
        v = mapping[request.full_url]
        if isinstance(v, Exception):
            raise v
        return _FakeResp(v)

    monkeypatch.setattr(bl, "_open_once", fake)


def test_update_request_is_https_with_user_agent_timeout_and_tls_context(monkeypatch, tmp_path):
    calls = []
    _patch_urlopen(monkeypatch, {"https://a.example.com/l": "x.example.com\n"}, calls)
    m = bl.BlocklistManager(tmp_path / "l.txt")
    results = m.update(["https://a.example.com/l"], timeout=7)
    assert results == [bl.UpdateResult("https://a.example.com/l", 1, "ok")]
    request, timeout, context = calls[0]
    assert timeout == 7
    assert request.get_header("User-agent") == "HomeRadar/0.3 blocklist updater"
    assert context is not None  # TLS verification context is always passed


def test_update_default_uses_configured_urls(monkeypatch, tmp_path):
    monkeypatch.setattr(bl.config, "BLOCKLIST_URLS", ["https://cfg.example.com/l"])
    _patch_urlopen(monkeypatch, {"https://cfg.example.com/l": "cfg.example.com\n"})
    m = bl.BlocklistManager(tmp_path / "l.txt")
    assert [r.source for r in m.update()] == ["https://cfg.example.com/l"]
    assert m.is_blocked("cfg.example.com")


def test_failed_source_keeps_previous_domains_but_total_failure_changes_nothing(monkeypatch, tmp_path):
    p = tmp_path / "l.txt"
    p.write_text("old.example.com\n")
    m = bl.BlocklistManager(p)
    _patch_urlopen(
        monkeypatch,
        {
            "https://good.example.com/l": "new.example.com\n",
            "https://bad.example.com/l": urllib.error.URLError("down"),
        },
    )
    results = m.update(["https://good.example.com/l", "https://bad.example.com/l"])
    assert [r.status for r in results] == ["ok", "error"]
    assert results[1].friendly_error and results[1].error
    assert m.is_blocked("old.example.com") and m.is_blocked("new.example.com")
    assert bl.BlocklistManager(p).is_blocked("old.example.com")  # persisted too

    # everything failing must not wipe the list
    results = m.update(["https://bad.example.com/l"])
    assert results[0].status == "error"
    assert m.is_blocked("old.example.com") and m.is_blocked("new.example.com")


def test_fully_successful_update_drops_stale_domains(monkeypatch, tmp_path):
    p = tmp_path / "l.txt"
    p.write_text("old.example.com\n")
    m = bl.BlocklistManager(p)
    _patch_urlopen(monkeypatch, {"https://good.example.com/l": "new.example.com\n"})
    m.update(["https://good.example.com/l"])
    assert not m.is_blocked("old.example.com") and m.is_blocked("new.example.com")


def test_update_error_detail_is_truncated(monkeypatch, tmp_path):
    _patch_urlopen(monkeypatch, {"https://bad.example.com/l": OSError("e" * 900)})
    r = bl.BlocklistManager(tmp_path / "l.txt").update(["https://bad.example.com/l"])[0]
    assert len(r.error) == 500


def test_non_https_source_reported_without_network(monkeypatch, tmp_path):
    called = []
    monkeypatch.setattr(bl, "_open_once", lambda *a, **k: called.append(1))
    r = bl.BlocklistManager(tmp_path / "l.txt").update(["http://insecure.example.com/l"])[0]
    assert r.status == "error" and not called
    assert r.friendly_error == "This blocklist address isn't a valid HTTPS link."


def test_response_read_is_chunked_and_size_capped_without_truncating(monkeypatch, tmp_path):
    import inspect

    holder = {}

    def fake(request, timeout=None, context=None):
        holder["r"] = _FakeResp(holder["body"])
        return holder["r"]

    monkeypatch.setattr(bl, "_open_once", fake)
    holder["body"] = "a.example.com\n"
    bl.BlocklistManager(tmp_path / "l.txt").update(["https://a.example.com/l"])
    assert holder["r"].read_size == 65_536  # never an unbounded read()

    # the default cap is 50 MB ...
    assert bl.MAX_DOWNLOAD_BYTES == 50_000_000
    assert inspect.signature(bl.fetch_list_text).parameters["max_bytes"].default == 50_000_000
    # ... a body of exactly the cap is accepted, one byte more refuses the whole
    # source instead of silently truncating it into a partial list
    holder["body"] = "a.example.com\nb.example.com\n"
    size = len(holder["body"])
    assert bl.fetch_list_text("https://a.example.com/l", max_bytes=size) == holder["body"]
    with pytest.raises(bl.UnsafeListError) as exc:
        bl.fetch_list_text("https://a.example.com/l", max_bytes=size - 1)
    assert exc.value.friendly == "That blocklist is bigger than the safety limit, so it was ignored."

    m = bl.BlocklistManager(tmp_path / "big.txt")
    monkeypatch.setattr(bl, "MAX_DOWNLOAD_BYTES", 5)  # message only; the cap is the default arg
    monkeypatch.setattr(bl.fetch_list_text, "__defaults__", (30, 5, bl.DOWNLOAD_DEADLINE_SECONDS))
    r = m.update(["https://a.example.com/l"])[0]
    assert r.status == "error" and r.domain_count == 0 and m.count == 0


def test_update_error_messages_and_zero_count_on_failure(monkeypatch, tmp_path, caplog):
    import logging

    _patch_urlopen(monkeypatch, {"https://bad.example.com/l": OSError("disk on fire")})
    m = bl.BlocklistManager(tmp_path / "l.txt")
    with caplog.at_level(logging.WARNING, logger="homeradar.blocklists"):
        rs = m.update(
            [
                "https://bad.example.com/l",
                "http://insecure.example.com/l",
                "https://user:pw@creds.example.com/l",
            ]
        )
    assert [r.domain_count for r in rs] == [0, 0, 0]
    assert rs[0].error == "disk on fire"
    assert rs[1].error == "blocklist sources must use an absolute HTTPS URL"
    assert rs[2].error == "blocklist source URLs must not contain credentials"
    assert "Blocklist update failed for https://bad.example.com/l: disk on fire" in caplog.text


def test_default_timeout_is_30_seconds(monkeypatch, tmp_path):
    calls = []
    _patch_urlopen(monkeypatch, {"https://a.example.com/l": "x.example.com\n"}, calls)
    bl.BlocklistManager(tmp_path / "l.txt").update(["https://a.example.com/l"])
    assert calls[0][1] == 30


def test_invalid_utf8_in_download_does_not_fail_the_source(monkeypatch, tmp_path):
    class Raw(_FakeResp):
        def __init__(self):
            self._b = b"good.example.com\n\xff\xfe bad bytes\nalso.example.com\n"
            self.read_size = None

    monkeypatch.setattr(bl, "_open_once", lambda *a, **k: Raw())
    m = bl.BlocklistManager(tmp_path / "l.txt")
    r = m.update(["https://a.example.com/l"])[0]
    assert r.status == "ok"
    assert m.is_blocked("good.example.com") and m.is_blocked("also.example.com")


def test_replace_uses_hidden_temp_file_in_target_directory(monkeypatch, tmp_path):
    import tempfile as tf

    seen = {}
    real = tf.mkstemp

    def spy(*a, **k):
        seen.update(k)
        return real(*a, **k)

    monkeypatch.setattr(bl.tempfile, "mkstemp", spy)
    bl.BlocklistManager(tmp_path / "l.txt").replace({"a.example.com"})
    assert seen["prefix"] == ".blocklist-"
    assert Path(seen["dir"]) == tmp_path
    assert seen["text"] is True


def test_record_update_results_timestamp_is_utc_iso(db_path):
    from backend.db import models

    with models.get_conn(db_path) as conn:
        bl.record_update_results(conn, [bl.UpdateResult("https://a.example.com", 3, "ok")])
        row = conn.execute("SELECT * FROM blocklist_metadata").fetchone()
    assert row["updated_at"].endswith("+00:00")
    assert datetime.fromisoformat(row["updated_at"]).utcoffset() == timedelta(0)
    assert (row["domain_count"], row["status"], row["error"]) == (3, "ok", None)


# ======================================================================
# Bugs found while writing the tests above
# ======================================================================

# Found while writing the tests above and since fixed: _parse_time used to accept
# offset times such as '21:00+02:00' (is_valid_clock -> True) and in_window() then
# compared them with the naive current time, raising TypeError on every DNS query
# for that device.
@pytest.mark.parametrize("clock", ["21:00+02:00", "21:00Z", "21:00:00-05:00"])
def test_offset_clock_values_do_not_crash_policy_evaluation(clock):
    p = {"block_start": clock, "block_end": "07:00"}
    # new input with an offset is rejected up front ...
    assert not pol.is_valid_clock(clock)
    # ... and a value that is already stored evaluates without raising and still
    # enforces the window as household wall-clock time (fail closed)
    assert pol.schedule_window(p) == (time(21, 0), time(7, 0))
    assert pol.evaluate_policy(p, "a.example.com", datetime(2026, 1, 1, 22, 0)).blocked
    assert not pol.evaluate_policy(p, "a.example.com", datetime(2026, 1, 1, 20, 59)).blocked
    assert not pol.evaluate_policy(p, "a.example.com", datetime(2026, 1, 1, 7, 0)).blocked
