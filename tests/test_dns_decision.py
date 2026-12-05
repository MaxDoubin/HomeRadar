"""B0: one ordered decision pipeline and honest logging."""
from __future__ import annotations

from datetime import datetime

from dnslib import DNSRecord, RCODE

from backend.db import models
from backend.dns import categories
from backend.dns.blocklists import BlocklistManager
from backend.dns.decision import BLOCK, BlockMatch, QueryContext, decide
from backend.dns.proxy import DNSProxy
from tests.test_dns_proxy import _insert_device, _valid_answer


class FakeSource:
    def __init__(self, category, rules, source="fake list"):
        self.category, self.rules, self.source = category, set(rules), source

    def match(self, domain):
        labels = domain.split(".")
        for i in range(len(labels) - 1):
            parent = ".".join(labels[i:])
            if parent in self.rules:
                return BlockMatch(self.category, self.source, parent)
        return None


def ctx(domain, **kw):
    return QueryContext(domain=domain, now=datetime(2026, 1, 1, 12, 0), **kw)


def policy(**kw):
    base = {"internet_enabled": True, "block_start": None, "block_end": None,
            "blocked_domains": [], "allowed_domains": []}
    base.update(kw)
    return base


def test_clean_domain_is_allowed():
    d = decide(ctx("clean.example"))
    assert d.action == "allow" and d.category is None and not d.blocked


def test_blocklist_hit_reports_category_source_and_rule():
    d = decide(ctx("a.ads.example", block_sources=[FakeSource(categories.ADS_TRACKERS, ["ads.example"])]))
    assert d.blocked and d.category == categories.ADS_TRACKERS
    assert d.source == "fake list" and d.matched_rule == "ads.example"
    assert d.as_dict()["action"] == "block"


def test_threat_list_wins_over_later_lists():
    sources = [FakeSource(categories.THREAT, ["x.example"]), FakeSource(categories.ADS_TRACKERS, ["x.example"])]
    assert decide(ctx("x.example", block_sources=sources)).category == categories.THREAT


def test_policy_blocks_are_policy_category():
    quarantine = decide(ctx("a.example", device={"is_authorized": 2}))
    assert quarantine.category == categories.POLICY
    paused = decide(ctx("a.example", policy=policy(internet_enabled=False)))
    assert paused.blocked and paused.category == categories.POLICY
    custom = decide(ctx("a.example", policy=policy(blocked_domains=["a.example"])))
    assert custom.blocked and custom.matched_rule == "a.example"
    bedtime = decide(ctx("a.example", policy=policy(block_start="09:00", block_end="17:00")))
    assert bedtime.blocked and bedtime.category == categories.POLICY


def test_device_allowlist_overrides_ads_but_not_unconfirmed_threat_or_pause():
    ads = FakeSource(categories.ADS_TRACKERS, ["ok.example"])
    threat = FakeSource(categories.THREAT, ["bad.example"])
    p = policy(allowed_domains=["ok.example", "bad.example"])
    assert decide(ctx("ok.example", policy=p, block_sources=[ads])).action == "allow"
    assert decide(ctx("bad.example", policy=p, block_sources=[threat])).blocked
    paused = policy(allowed_domains=["ok.example"], internet_enabled=False)
    assert decide(ctx("ok.example", policy=paused, block_sources=[ads])).blocked


def _proxy(tmp_path, domains):
    path = tmp_path / "blocklist.txt"
    path.write_text("\n".join(domains) + "\n")
    return DNSProxy(BlocklistManager(path), dynamic_upstream=False)


def _traffic(db_path):
    with models.get_conn(db_path) as conn:
        return [dict(r) for r in models.list_traffic(conn)], models.list_alerts(conn)


def test_tracker_block_is_logged_as_ads_trackers_without_alert(patched_db, db_path, tmp_path):
    proxy = _proxy(tmp_path, ["tracker.example"])
    response = proxy._process(DNSRecord.question("tracker.example", "A").pack(), "10.0.0.9")
    assert DNSRecord.parse(response).header.rcode == RCODE.NXDOMAIN
    traffic, alerts = _traffic(db_path)
    assert traffic[0]["was_blocked"] == 1
    assert traffic[0]["block_category"] == categories.ADS_TRACKERS
    assert traffic[0]["threat_level"] == "none"
    assert alerts == []


def test_policy_block_is_silent_and_categorised(patched_db, db_path, tmp_path):
    _insert_device(db_path, "AA:BB:CC:DD:EE:02", "10.0.0.6", is_authorized=2)
    proxy = _proxy(tmp_path, [])
    proxy._process(DNSRecord.question("clean.example", "A").pack(), "10.0.0.6")
    traffic, alerts = _traffic(db_path)
    assert traffic[0]["block_category"] == categories.POLICY
    assert traffic[0]["threat_level"] == "none" and alerts == []


def test_threat_block_alerts_once_per_device_and_domain(patched_db, db_path, tmp_path):
    proxy = _proxy(tmp_path, [])
    proxy.block_sources = lambda: [FakeSource(categories.THREAT, ["evil.example"], "malware list")]
    payload = DNSRecord.question("evil.example", "A").pack()
    for _ in range(3):
        proxy._process(payload, "10.0.0.9")
    proxy._process(DNSRecord.question("other-evil.example", "A").pack(), "10.0.0.9")
    traffic, alerts = _traffic(db_path)
    assert len(traffic) == 4
    assert [a["title"] for a in alerts].count("Blocked a dangerous website: evil.example") == 1
    assert "known" in alerts[0]["description"] and "nothing" in alerts[0]["description"]
    with models.get_conn(db_path) as conn:
        row = conn.execute("SELECT threat_level, block_category FROM traffic_logs "
                           "WHERE domain='evil.example' LIMIT 1").fetchone()
    assert (row["threat_level"], row["block_category"]) == ("warning", categories.THREAT)


def test_allowed_lookup_has_no_category(monkeypatch, patched_db, db_path, tmp_path):
    proxy = _proxy(tmp_path, [])
    payload = DNSRecord.question("clean.example", "A").pack()
    monkeypatch.setattr(proxy, "_resolve", lambda p: _valid_answer(p))
    proxy._process(payload, "10.0.0.7")
    traffic, _ = _traffic(db_path)
    assert traffic[0]["block_category"] is None


def test_decision_bug_fails_open_not_closed(monkeypatch, patched_db, tmp_path):
    from backend.dns import proxy as proxy_mod

    proxy = _proxy(tmp_path, [])
    monkeypatch.setattr(proxy_mod, "decide", lambda ctx: (_ for _ in ()).throw(RuntimeError("bug")))
    payload = DNSRecord.question("clean.example", "A").pack()
    monkeypatch.setattr(proxy, "_resolve", lambda p: _valid_answer(p))
    assert DNSRecord.parse(proxy._process(payload, "10.0.0.7")).header.rcode == RCODE.NOERROR
