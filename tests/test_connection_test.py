"""A pause or bedtime leaves a phone's own Wi-Fi test alone (backend/dns/connection_test.py)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from dnslib import A, CNAME, QTYPE, RCODE, RR, DNSRecord

from backend.db import get_conn, models
from backend.dns import allowlist, categories, connection_test
from backend.dns.blocklists import BlocklistManager
from backend.dns.category_lists import CategoryManager
from backend.dns.decision import ALLOW, BLOCK, BlockMatch, QueryContext, decide
from backend.dns.policy import PAUSE_FOREVER
from backend.dns.proxy import DNSProxy
from backend.quarantine import QuarantineDecision

NAMES = sorted(connection_test.NAMES)
NOON = datetime(2026, 3, 11, 12, 0, tzinfo=timezone.utc)
LATE = datetime(2026, 3, 11, 22, 0, tzinfo=timezone.utc)
BEDTIME = {"block_start": "21:00", "block_end": "07:00"}
CLOSED = [
    ({"internet_enabled": False}, NOON),
    ({"paused_until": PAUSE_FOREVER}, NOON),
    ({"paused_until": "2026-03-11T12:15:00+00:00"}, NOON),
    (BEDTIME, LATE),
    ({"school_start": "21:00", "school_end": "07:00"}, LATE),
    ({"internet_enabled": False, **BEDTIME}, LATE),
]
CLOSED_IDS = ["switch", "until resumed", "timed", "bedtime", "school night", "both"]
PHONE_IP = "192.168.1.50"


class Listed:
    def __init__(self, category, name):
        self.category, self.name = category, name

    def match(self, domain):
        return BlockMatch(self.category, "a list", self.name) if domain == self.name else None


def ask(domain, policy=None, now=NOON, **more):
    return decide(QueryContext(domain=domain, policy=policy, now=now, **more))


@pytest.fixture(autouse=True)
def no_household_allowlist(monkeypatch):
    monkeypatch.setattr(allowlist, "_cache", [])


def test_the_list_is_short_and_every_name_has_a_source():
    assert 1 <= len(NAMES) <= 4, "only names that do nothing but answer 'it works' belong here"
    for name, source in connection_test.NAMES.items():
        assert name == name.lower().strip(". ") and name.count(".") >= 2
        assert source.startswith("https://")


@pytest.mark.parametrize("policy,now", CLOSED, ids=CLOSED_IDS)
@pytest.mark.parametrize("name", NAMES)
def test_a_pause_or_bedtime_leaves_the_test_open(name, policy, now):
    result = ask(name, policy, now)
    assert (result.action, result.category, result.source) == (
        ALLOW, None, connection_test.SOURCE)


@pytest.mark.parametrize("policy,now", CLOSED, ids=CLOSED_IDS)
@pytest.mark.parametrize("name", [
    "apple.com", "www.apple.com", "gstatic.com", "www.gstatic.com", "www.google.com",
    "play.googleapis.com", "x.captive.apple.com", "captive.apple.com.lan",
    "captive-apple.com", "notcaptive.apple.com", "a.connectivitycheck.gstatic.com",
])
def test_everything_else_stays_closed(name, policy, now):
    assert ask(name, policy, now).blocked


def test_at_any_other_time_it_is_an_ordinary_name():
    for name in NAMES:
        for policy in (None, {}, BEDTIME, {"internet_enabled": True}):
            result = ask(name, policy)
            assert (result.action, result.reason, result.source) == (ALLOW, None, None)


@pytest.mark.parametrize("policy,now", CLOSED, ids=CLOSED_IDS)
def test_only_the_pause_and_the_bedtime_give_way(policy, now):
    name = NAMES[0]
    own = ask(name, {**policy, "blocked_domains": ["apple.com"]}, now)
    assert own.blocked and own.reason == "custom device domain rule"
    danger = ask(name, policy, now, block_sources=[Listed(categories.THREAT, name)])
    assert danger.blocked and danger.is_threat
    stranger = QuarantineDecision(True, "waiting for approval", categories.QUARANTINE)
    assert ask(name, policy, now, quarantine=stranger).blocked
    assert ask(name, policy, now, device={"id": 1, "is_authorized": 2}).blocked


# --- through the real proxy ----------------------------------------------------------

@pytest.fixture
def make_proxy(patched_db, tmp_path, monkeypatch):
    """A proxy whose upstream answers as Apple does: the name points to another name."""
    def build(threats=""):
        blocklists = BlocklistManager(tmp_path / "ads.txt")
        blocklists.replace({"ads.example"})
        lists = CategoryManager(directory=tmp_path / "categories")
        lists.replace(categories.THREAT, set(threats.split()) or {"evil.example"})
        proxy = DNSProxy(blocklists, host="127.0.0.1", port=0, categories=lists)

        def forward(payload):
            request = DNSRecord.parse(payload)
            reply = request.reply()
            reply.add_answer(RR(request.q.qname, QTYPE.CNAME,
                                rdata=CNAME("captive.g.aaplimg.com"), ttl=300))
            reply.add_answer(RR("captive.g.aaplimg.com", QTYPE.A, rdata=A("203.0.113.9"), ttl=300))
            return reply.pack()

        monkeypatch.setattr(proxy, "_forward", forward)
        return proxy
    return build


def add_phone(db_path, **policy):
    with get_conn(db_path) as conn:
        now = models._now()
        device = conn.execute(
            "INSERT INTO devices (mac, ip, hostname, is_authorized, first_seen, last_seen)"
            " VALUES ('aa:bb:cc:00:00:01', ?, 'kids-phone', 1, ?, ?)", (PHONE_IP, now, now),
        ).lastrowid
        keys = ", ".join(policy)
        conn.execute(
            f"INSERT INTO device_policies (device_id, updated_at, {keys})"
            f" VALUES (?, ?, {', '.join('?' for _ in policy)})", (device, now, *policy.values()))
    return device


def lookup(proxy, name):
    reply = proxy._process(DNSRecord.question(name).pack(), PHONE_IP)
    return DNSRecord.parse(reply).header.rcode


@pytest.mark.parametrize("closed", [
    {"internet_enabled": 0}, {"paused_until": PAUSE_FOREVER}, BEDTIME,
], ids=["switch", "until resumed", "bedtime"])
def test_a_resting_phone_still_finds_the_wifi_good(make_proxy, patched_db, monkeypatch, closed):
    monkeypatch.setattr("backend.dns.context.household_now", lambda *_: LATE)
    add_phone(patched_db, **closed)
    proxy = make_proxy()
    for _ in range(2):  # fresh, then from the cache
        assert lookup(proxy, "captive.apple.com") == RCODE.NOERROR
    # The name behind it is opened by the test only, not for whoever asks for it directly.
    assert lookup(proxy, "captive.g.aaplimg.com") == RCODE.NXDOMAIN
    assert lookup(proxy, "games.example") == RCODE.NXDOMAIN


def test_a_test_that_leads_to_a_dangerous_or_blocked_name_is_stopped(make_proxy, patched_db):
    device = add_phone(patched_db, internet_enabled=0)
    dangerous = make_proxy(threats="aaplimg.com")
    for _ in range(2):
        assert lookup(dangerous, "captive.apple.com") == RCODE.NXDOMAIN
    with get_conn(patched_db) as conn:
        conn.execute("UPDATE device_policies SET blocked_domains = '[\"aaplimg.com\"]'"
                     " WHERE device_id = ?", (device,))
    assert lookup(make_proxy(), "captive.apple.com") == RCODE.NXDOMAIN


def test_check_a_website_says_why_it_is_open(client, patched_db, patched_blocklists):
    device = add_phone(patched_db, internet_enabled=0)
    open_ = client.get(f"/dns/check?domain=captive.apple.com&device_id={device}").json()
    assert (open_["blocked"], open_["allowed_by"], open_["exempt"]) == (
        False, "connection test", None)
    assert client.get(f"/dns/check?domain=apple.com&device_id={device}").json()["blocked"]
    assert client.get("/dns/check?domain=captive.apple.com").json()["allowed_by"] is None
