"""B3: SafeSearch and YouTube Restricted Mode (decision stage, proxy answers, API)."""
from __future__ import annotations

from datetime import datetime

import pytest
from dnslib import A, AAAA, DNSRecord, QTYPE, RCODE, RR

from backend.db import models
from backend.dns import categories, safesearch
from backend.dns.blocklists import BlocklistManager
from backend.dns.context import lookup_context
from backend.dns.decision import BlockMatch, QueryContext, decide
from backend.dns.proxy import DNSProxy
from backend.dns.snapshot import read_snapshot
from tests.test_dns_proxy import _insert_device

MAPPING = [
    ("www.google.com", "forcesafesearch.google.com"),
    ("google.com", "forcesafesearch.google.com"),
    ("www.google.co.uk", "forcesafesearch.google.com"),
    ("www.google.de", "forcesafesearch.google.com"),
    ("www.bing.com", "strict.bing.com"),
    ("duckduckgo.com", "safe.duckduckgo.com"),
    ("www.duckduckgo.com", "safe.duckduckgo.com"),
]
YOUTUBE = ["www.youtube.com", "m.youtube.com", "youtubei.googleapis.com",
           "youtube.googleapis.com", "www.youtube-nocookie.com"]


def ctx(domain, settings=None, **kw):
    return QueryContext(domain=domain, now=datetime(2026, 1, 1, 12, 0),
                        settings=settings or {}, **kw)


ON = {"safesearch_enabled": "1", "youtube_restricted": "strict"}


@pytest.mark.parametrize("host,target", MAPPING)
def test_search_hosts_map_to_safe_targets(host, target):
    d = decide(ctx(host, ON))
    assert d.action == "rewrite" and d.rewrite["cname"] == target
    assert d.reason == "SafeSearch" and d.source == "safesearch"
    assert d.matched_rule == host and d.category is None and not d.blocked


@pytest.mark.parametrize("host", YOUTUBE)
def test_youtube_levels(host):
    assert decide(ctx(host, {"youtube_restricted": "strict"})).rewrite["cname"] == "restrict.youtube.com"
    assert decide(ctx(host, {"youtube_restricted": "moderate"})).rewrite["cname"] == "restrictmoderate.youtube.com"
    assert decide(ctx(host, {"youtube_restricted": "off"})).action == "allow"


def test_default_off_and_unrelated_domains_unchanged():
    for host, _ in MAPPING:
        assert decide(ctx(host)).action == "allow"
    for host in YOUTUBE:
        assert decide(ctx(host)).action == "allow"
    assert decide(ctx("maps.google.com", ON)).action == "allow"
    assert decide(ctx("example.com", ON)).action == "allow"
    # safesearch toggle does not affect youtube and vice versa
    assert decide(ctx("www.youtube.com", {"safesearch_enabled": "1"})).action == "allow"
    assert decide(ctx("www.google.com", {"youtube_restricted": "strict"})).action == "allow"


def test_block_list_and_policy_come_before_rewrite():
    class Src:
        def match(self, domain):
            return BlockMatch(categories.ADULT, "list", domain)

    assert decide(ctx("www.bing.com", ON, block_sources=[Src()])).blocked
    paused = {"internet_enabled": False}
    assert decide(ctx("www.bing.com", ON, policy=paused)).blocked


def _override(db_path, device_id, safe, yt):
    with models.get_conn(db_path) as conn:
        conn.execute("INSERT OR REPLACE INTO device_safesearch_overrides VALUES (?, ?, ?)",
                     (device_id, safe, yt))


def test_device_override_beats_household(db_path):
    dev = _insert_device(db_path, "AA:BB:CC:00:00:01", "10.0.0.21")

    def ask(domain, settings):
        own = safesearch.device_overrides(conn)[dev]  # what the household snapshot keeps
        return decide(ctx(domain, settings, device={"id": dev}, safesearch=own))

    with models.get_conn(db_path) as conn:
        # household on, device off
        _override(db_path, dev, 0, "off")
        assert ask("www.google.com", ON).action == "allow"
        assert ask("www.youtube.com", ON).action == "allow"
        # household off, device on / moderate
        _override(db_path, dev, 1, "moderate")
        assert ask("www.google.com", {}).action == "rewrite"
        yt = ask("www.youtube.com", {})
        assert yt.rewrite["cname"] == "restrictmoderate.youtube.com"
        # NULL inherits
        _override(db_path, dev, None, None)
        assert ask("www.google.com", ON).action == "rewrite"
        assert ask("www.google.com", {}).action == "allow"
        # partial inherit: safesearch own, youtube household
        _override(db_path, dev, 0, None)
        assert ask("www.google.com", ON).action == "allow"
        assert ask("www.youtube.com", ON).rewrite["cname"] == "restrict.youtube.com"


def test_the_devices_own_choice_is_in_the_snapshot(patched_db, db_path):
    dev = _insert_device(db_path, "AA:BB:CC:00:00:02", "10.0.0.22")
    _override(db_path, dev, 1, None)
    with models.get_conn(db_path) as conn:
        snapshot = read_snapshot(conn)
    found = lookup_context(snapshot, snapshot.devices_by_ip["10.0.0.22"], "www.bing.com", "A", [])
    assert decide(found).action == "rewrite"


# ------------------------------------------------------------------ proxy

def _proxy(tmp_path):
    path = tmp_path / "blocklist.txt"
    path.write_text("")
    return DNSProxy(BlocklistManager(path), dynamic_upstream=False)


def _fake_upstream(proxy, calls, fail=False, ttl=120, v6=True):
    def resolve(payload):
        req = DNSRecord.parse(payload)
        calls.append((str(req.q.qname).rstrip("."), QTYPE[req.q.qtype]))
        if fail:
            raise OSError("upstream down")
        reply = req.reply()
        name = req.q.qname
        if req.q.qtype == QTYPE.A:
            reply.add_answer(RR(name, QTYPE.A, rdata=A("216.239.38.120"), ttl=ttl))
            reply.add_answer(RR(name, QTYPE.A, rdata=A("216.239.38.121"), ttl=ttl + 100))
        elif req.q.qtype == QTYPE.AAAA and v6:
            reply.add_answer(RR(name, QTYPE.AAAA, rdata=AAAA("2001:4860:4802:32::78"), ttl=ttl))
        return reply.pack()
    proxy._resolve = resolve


def _turn_on(db_path, **settings):
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, settings)


def _ask(proxy, name, qtype="A"):
    payload = DNSRecord.question(name, qtype)
    return proxy._process(payload.pack(), "10.0.0.9"), payload.header.id


def test_a_and_aaaa_answers_are_cname_plus_target_addresses(patched_db, db_path, tmp_path):
    _turn_on(db_path, safesearch_enabled="1")
    proxy, calls = _proxy(tmp_path), []
    _fake_upstream(proxy, calls)
    raw, qid = _ask(proxy, "www.google.com", "A")
    r = DNSRecord.parse(raw)
    assert r.header.id == qid and r.header.rcode == RCODE.NOERROR
    assert str(r.q.qname) == "www.google.com."
    assert r.rr[0].rtype == QTYPE.CNAME and str(r.rr[0].rdata.label) == "forcesafesearch.google.com."
    assert str(r.rr[0].rname) == "www.google.com."
    assert {str(x.rdata) for x in r.rr if x.rtype == QTYPE.A} == {"216.239.38.120", "216.239.38.121"}
    assert all(x.ttl == 120 for x in r.rr)  # min of record TTLs
    assert calls == [("forcesafesearch.google.com", "A")]

    raw6, _ = _ask(proxy, "www.google.com", "AAAA")
    r6 = DNSRecord.parse(raw6)
    assert [x.rtype for x in r6.rr] == [QTYPE.CNAME, QTYPE.AAAA]


def test_ttl_is_capped_at_300(patched_db, db_path, tmp_path):
    _turn_on(db_path, safesearch_enabled="1")
    proxy = _proxy(tmp_path)
    _fake_upstream(proxy, [], ttl=3600)
    r = DNSRecord.parse(_ask(proxy, "www.bing.com")[0])
    assert max(x.ttl for x in r.rr) == 300


def test_no_aaaa_at_target_is_cname_only_not_original(patched_db, db_path, tmp_path):
    _turn_on(db_path, safesearch_enabled="1")
    proxy = _proxy(tmp_path)
    _fake_upstream(proxy, [], v6=False)
    r = DNSRecord.parse(_ask(proxy, "www.google.com", "AAAA")[0])
    assert r.header.rcode == RCODE.NOERROR and [x.rtype for x in r.rr] == [QTYPE.CNAME]


@pytest.mark.parametrize("qtype", ["HTTPS", "SVCB"])
def test_https_and_svcb_are_nodata(patched_db, db_path, tmp_path, qtype):
    _turn_on(db_path, safesearch_enabled="1")
    proxy, calls = _proxy(tmp_path), []
    _fake_upstream(proxy, calls)
    raw, qid = _ask(proxy, "www.google.com", qtype)
    r = DNSRecord.parse(raw)
    assert r.header.id == qid and r.header.rcode == RCODE.NOERROR and r.rr == []
    assert calls == []


def test_other_types_resolve_original_name(patched_db, db_path, tmp_path):
    _turn_on(db_path, safesearch_enabled="1")
    proxy, seen = _proxy(tmp_path), []

    def resolve(payload):
        req = DNSRecord.parse(payload)
        seen.append(str(req.q.qname).rstrip("."))
        return req.reply().pack()
    proxy._resolve = resolve
    _ask(proxy, "www.google.com", "TXT")
    assert seen == ["www.google.com"]


def test_servfail_not_leak_when_target_unresolvable(patched_db, db_path, tmp_path):
    _turn_on(db_path, safesearch_enabled="1")
    proxy = _proxy(tmp_path)
    _fake_upstream(proxy, [], fail=True)
    raw, qid = _ask(proxy, "www.google.com", "A")
    r = DNSRecord.parse(raw)
    assert r.header.id == qid and r.header.rcode == RCODE.SERVFAIL and r.rr == []

    def nx(payload):
        reply = DNSRecord.parse(payload).reply()
        reply.header.rcode = RCODE.NXDOMAIN
        return reply.pack()
    proxy._resolve = nx
    assert DNSRecord.parse(_ask(proxy, "www.bing.com")[0]).header.rcode == RCODE.SERVFAIL


def test_cache_and_toggle_take_effect_immediately(patched_db, db_path, tmp_path):
    _turn_on(db_path, safesearch_enabled="1")
    proxy, calls = _proxy(tmp_path), []
    _fake_upstream(proxy, calls)
    _ask(proxy, "www.google.com")
    _ask(proxy, "www.google.com")
    assert len(calls) == 1  # second answer from the cache

    # Real resolution for the original name returns an unrestricted address.
    def plain(payload):
        req = DNSRecord.parse(payload)
        reply = req.reply()
        reply.add_answer(RR(req.q.qname, QTYPE.A, rdata=A("142.250.1.1"), ttl=60))
        return reply.pack()
    proxy._resolve = plain
    _turn_on(db_path, safesearch_enabled="0")  # no cache clear on purpose
    r = DNSRecord.parse(_ask(proxy, "www.google.com")[0])
    assert [x.rtype for x in r.rr] == [QTYPE.A] and str(r.rr[0].rdata) == "142.250.1.1"


def test_youtube_level_change_uses_new_target(patched_db, db_path, tmp_path):
    _turn_on(db_path, youtube_restricted="strict")
    proxy, calls = _proxy(tmp_path), []
    _fake_upstream(proxy, calls)
    _ask(proxy, "www.youtube.com")
    _turn_on(db_path, youtube_restricted="moderate")
    r = DNSRecord.parse(_ask(proxy, "www.youtube.com")[0])
    assert str(r.rr[0].rdata.label) == "restrictmoderate.youtube.com."
    assert [c[0] for c in calls] == ["restrict.youtube.com", "restrictmoderate.youtube.com"]


def test_rewrite_is_logged_as_allowed(patched_db, db_path, tmp_path):
    _turn_on(db_path, safesearch_enabled="1")
    proxy = _proxy(tmp_path)
    _fake_upstream(proxy, [])
    _ask(proxy, "www.google.com")
    with models.get_conn(db_path) as conn:
        rows = [dict(r) for r in models.list_traffic(conn)]
        alerts = models.list_alerts(conn)
    assert rows[0]["domain"] == "www.google.com"
    assert not rows[0]["was_blocked"] and rows[0]["block_category"] is None
    assert alerts == []


def test_default_off_resolves_normally(patched_db, db_path, tmp_path):
    proxy, calls = _proxy(tmp_path), []
    _fake_upstream(proxy, calls)
    _ask(proxy, "www.google.com")
    assert calls == [("www.google.com", "A")]


def test_blocked_domain_never_rewritten(patched_db, db_path, tmp_path):
    _turn_on(db_path, safesearch_enabled="1")
    path = tmp_path / "bl.txt"
    path.write_text("bing.com\n")
    proxy = DNSProxy(BlocklistManager(path), dynamic_upstream=False)
    _fake_upstream(proxy, [])
    r = DNSRecord.parse(_ask(proxy, "www.bing.com")[0])
    assert r.header.rcode == RCODE.NXDOMAIN


def test_per_device_override_in_proxy(patched_db, db_path, tmp_path):
    dev = _insert_device(db_path, "AA:BB:CC:00:00:03", "10.0.0.9")
    _override(db_path, dev, 1, None)
    proxy, calls = _proxy(tmp_path), []
    _fake_upstream(proxy, calls)
    r = DNSRecord.parse(_ask(proxy, "www.bing.com")[0])
    assert r.rr[0].rtype == QTYPE.CNAME


# -------------------------------------------------------------------- API

def test_household_endpoint_validation_and_auth(client, auth_headers):
    assert client.get("/dns/safesearch").json() == {
        "enabled": False, "youtube_restricted": "off", "devices": []}
    assert client.put("/dns/safesearch", json={"enabled": True}).status_code in (401, 403)
    bad = client.put("/dns/safesearch", json={"youtube_restricted": "bogus"}, headers=auth_headers)
    assert bad.status_code in (400, 422)
    ok = client.put("/dns/safesearch", json={"enabled": True, "youtube_restricted": "moderate"},
                    headers=auth_headers)
    assert ok.status_code == 200
    assert ok.json() == {"enabled": True, "youtube_restricted": "moderate", "devices": []}
    only = client.put("/dns/safesearch", json={"enabled": False}, headers=auth_headers).json()
    assert only["enabled"] is False and only["youtube_restricted"] == "moderate"


def test_device_endpoints(client, auth_headers, db_path):
    dev = _insert_device(db_path, "AA:BB:CC:00:00:04", "10.0.0.31")
    url = f"/devices/{dev}/dns/safesearch"
    body = {"safesearch": True, "youtube_restricted": "strict"}
    assert client.put(url, json=body).status_code in (401, 403)
    assert client.delete(url).status_code in (401, 403)
    assert client.put("/devices/9999/dns/safesearch", json=body, headers=auth_headers).status_code == 404
    assert client.delete("/devices/9999/dns/safesearch", headers=auth_headers).status_code == 404
    assert client.put(url, json={"safesearch": "maybe"}, headers=auth_headers).status_code in (400, 422)
    assert client.put(url, json={"youtube_restricted": "x"}, headers=auth_headers).status_code in (400, 422)

    r = client.put(url, json=body, headers=auth_headers)
    assert r.json() == {"device_id": dev, "safesearch": True, "youtube_restricted": "strict"}
    # explicit null = inherit that field; omitted = keep
    r = client.put(url, json={"safesearch": None}, headers=auth_headers)
    assert r.json() == {"device_id": dev, "safesearch": None, "youtube_restricted": "strict"}
    r = client.put(url, json={"safesearch": False}, headers=auth_headers)
    assert r.json()["safesearch"] is False
    assert client.get("/dns/safesearch").json()["devices"] == [
        {"device_id": dev, "safesearch": False, "youtube_restricted": "strict"}]
    d = client.delete(url, headers=auth_headers)
    assert d.json() == {"device_id": dev, "safesearch": None, "youtube_restricted": None}
    assert client.get("/dns/safesearch").json()["devices"] == []


def test_api_change_clears_running_proxy_cache(client, auth_headers, monkeypatch, tmp_path):
    from backend import services

    proxy = _proxy(tmp_path)
    proxy.cache._entries[("k",)] = (1e18, 60, b"x")
    monkeypatch.setattr(services, "dns_proxy", proxy)
    client.put("/dns/safesearch", json={"enabled": True}, headers=auth_headers)
    assert proxy.cache.stats()["entries"] == 0


def test_hostname_helpers():
    assert safesearch.is_rewritten_host("www.google.fr.")
    assert not safesearch.is_rewritten_host("mail.google.com")
