"""B1: household and per-device allowlists that actually unblock things."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from dnslib import DNSRecord, RCODE

from backend import services
from backend.db import models
from backend.dns import allowlist, categories
from backend.dns.blocklists import BlocklistManager
from backend.dns.cache import DNSCache, cache_key
from backend.dns.decision import QueryContext, decide
from backend.dns.proxy import DNSProxy
from tests.test_dns_decision import FakeSource, _traffic, policy
from tests.test_dns_proxy import _insert_device, _valid_answer

ADS = categories.ADS_TRACKERS
THREAT = categories.THREAT


def ctx(domain, device=None, pol=None, sources=()):
    return QueryContext(
        domain=domain, device=device, policy=pol,
        now=datetime(2026, 1, 1, 12, 0), block_sources=list(sources),
    )


def _ads(*rules):
    return FakeSource(ADS, rules, "ad list")


def _threat(*rules):
    return FakeSource(THREAT, rules, "malware list")


@pytest.fixture
def proxy(patched_db, tmp_path, monkeypatch):
    path = tmp_path / "blocklist.txt"
    path.write_text("tracker.example\n")
    p = DNSProxy(BlocklistManager(path), dynamic_upstream=False)
    monkeypatch.setattr(p, "_resolve", lambda payload: _valid_answer(payload))
    monkeypatch.setattr(services, "dns_proxy", p)
    monkeypatch.setattr(services, "blocklists", p.blocklists)
    return p


# ---- matching, scope, expiry ------------------------------------------------

def test_parent_domain_matches_subdomains(patched_db):
    allowlist.add("example.com", "household")
    d = decide(ctx("cdn.deep.example.com", sources=[_ads("example.com")]))
    assert not d.blocked and d.source == "household allowlist" and d.matched_rule == "example.com"
    assert decide(ctx("notexample.com", sources=[_ads("notexample.com")])).blocked


def test_household_allow_beats_ads_but_not_unconfirmed_threat(patched_db):
    allowlist.add("x.example", "household")
    assert not decide(ctx("x.example", sources=[_ads("x.example")])).blocked
    assert decide(ctx("x.example", sources=[_threat("x.example")])).is_threat


def test_confirmed_threat_entry_overrides_threat(patched_db):
    allowlist.add("x.example", "household", threat_confirmed=True)
    assert not decide(ctx("x.example", sources=[_threat("x.example")])).blocked


def test_device_scope_only_applies_to_that_device(patched_db, db_path):
    a = _insert_device(db_path, "AA:00:00:00:00:01", "10.0.0.1")
    b = _insert_device(db_path, "AA:00:00:00:00:02", "10.0.0.2")
    allowlist.add("x.example", "device", device_id=a)
    src = [_ads("x.example")]
    assert not decide(ctx("x.example", device={"id": a}, sources=src)).blocked
    assert decide(ctx("x.example", device={"id": b}, sources=src)).blocked
    assert decide(ctx("x.example", sources=src)).blocked
    allowlist.add("y.example", "household")
    assert not decide(ctx("y.example", device={"id": b}, sources=[_ads("y.example")])).blocked


def test_device_policy_allowed_domains_override_blocklist_hit(patched_db):
    pol = policy(allowed_domains=["x.example"])
    d = decide(ctx("x.example", pol=pol, sources=[_ads("x.example")]))
    assert not d.blocked and d.source == "device allowlist"
    assert decide(ctx("x.example", pol=pol, sources=[_threat("x.example")])).is_threat


def test_expiry_is_honoured(patched_db, monkeypatch):
    allowlist.add("x.example", "household", minutes=10)
    src = [_ads("x.example")]
    assert not decide(ctx("x.example", sources=src)).blocked
    later = datetime.now(timezone.utc) + timedelta(minutes=11)
    monkeypatch.setattr(allowlist, "_utcnow", lambda: later)
    assert decide(ctx("x.example", sources=src)).blocked
    assert allowlist.list_entries()["household"] == []
    assert len(allowlist.list_entries(include_expired=True)["household"]) == 1
    assert allowlist.purge_expired() == 1


def test_remaining_seconds_in_listing(patched_db):
    entry = allowlist.add("x.example", "household", minutes=5)
    assert 290 <= entry["remaining_seconds"] <= 300
    assert allowlist.add("y.example", "household")["remaining_seconds"] is None


def test_cache_is_invalidated_on_every_write(patched_db):
    src = [_ads("x.example")]
    assert decide(ctx("x.example", sources=src)).blocked  # loads (empty) cache
    allowlist.add("x.example", "household")
    assert not decide(ctx("x.example", sources=src)).blocked
    assert allowlist.remove("x.example", "household")
    assert decide(ctx("x.example", sources=src)).blocked
    assert not allowlist.remove("x.example", "household")


def test_add_twice_updates_instead_of_duplicating(patched_db):
    allowlist.add("x.example", "household", minutes=5)
    allowlist.add("x.example", "household")
    entries = allowlist.list_entries()["household"]
    assert len(entries) == 1 and entries[0]["expires_at"] is None


# ---- pause / quarantine are never bypassed -----------------------------------

def test_pause_and_quarantine_not_bypassed(patched_db, db_path):
    allowlist.add("x.example", "household", threat_confirmed=True)
    paused = policy(internet_enabled=False, allowed_domains=["x.example"])
    assert decide(ctx("x.example", pol=paused)).blocked
    assert decide(ctx("x.example", device={"is_authorized": 2})).blocked
    assert decide(ctx("x.example", device={"id": 1, "is_authorized": 2},
                      sources=[_ads("x.example")])).category == categories.POLICY


# ---- DNS cache eviction -------------------------------------------------------

def test_evict_domain_drops_name_and_subdomains_only():
    cache = DNSCache()
    keys = {}
    for name in ("x.example", "www.x.example", "other.example", "notx.example"):
        payload = DNSRecord.question(name, "A").pack()
        keys[name] = cache_key(payload)
        assert cache.put(keys[name], _valid_answer(payload))
    assert cache.evict_domain("X.Example.") == 2
    assert keys["x.example"] not in cache._entries
    assert keys["www.x.example"] not in cache._entries
    assert keys["other.example"] in cache._entries and keys["notx.example"] in cache._entries


# ---- end to end through the proxy --------------------------------------------

def _lookup(proxy, name, ip="10.0.0.9"):
    return DNSRecord.parse(proxy._process(DNSRecord.question(name, "A").pack(), ip))


def test_endpoint_unblocks_blocked_site_end_to_end(client, auth_headers, proxy, db_path):
    assert _lookup(proxy, "cdn.tracker.example").header.rcode == RCODE.NXDOMAIN
    check = client.get("/dns/check", params={"domain": "cdn.tracker.example"}).json()
    assert check["blocked"] and check["category"] == ADS and check["overridable"]
    assert not check["needs_confirm"] and check["matched_rule"] == "tracker.example"

    r = client.post("/dns/allow", json={"domain": "tracker.example"}, headers=auth_headers)
    assert r.status_code == 201 and r.json()["scope"] == "household"

    assert _lookup(proxy, "cdn.tracker.example").header.rcode == RCODE.NOERROR
    traffic, alerts = _traffic(db_path)
    assert traffic[0]["was_blocked"] == 0 and traffic[0]["block_category"] is None
    assert alerts == []
    after = client.get("/dns/check", params={"domain": "tracker.example"}).json()
    assert not after["blocked"] and after["allowed_by"] == "household allowlist"

    assert client.delete("/dns/allow/tracker.example", headers=auth_headers).status_code == 200
    assert _lookup(proxy, "tracker.example").header.rcode == RCODE.NXDOMAIN


def test_allow_and_remove_evict_dns_cache(client, auth_headers, proxy):
    payload = DNSRecord.question("www.tracker.example", "A").pack()
    key = cache_key(payload)
    proxy.cache.put(key, _valid_answer(payload))
    client.post("/dns/allow", json={"domain": "tracker.example"}, headers=auth_headers)
    assert proxy.cache.get(key, 1) is None
    proxy.cache.put(key, _valid_answer(payload))
    client.delete("/dns/allow/tracker.example", headers=auth_headers)
    assert proxy.cache.get(key, 1) is None


def test_blocked_answers_are_not_cached(proxy):
    _lookup(proxy, "tracker.example")
    assert proxy.cache.stats()["entries"] == 0


def test_device_scope_endpoint_only_helps_that_device(client, auth_headers, proxy, db_path):
    a = _insert_device(db_path, "AA:00:00:00:00:01", "10.0.0.1")
    _insert_device(db_path, "AA:00:00:00:00:02", "10.0.0.2")
    r = client.post("/dns/allow", json={"domain": "tracker.example", "scope": "device",
                                        "device_id": a, "minutes": 30}, headers=auth_headers)
    assert r.status_code == 201 and r.json()["remaining_seconds"] > 0
    assert _lookup(proxy, "tracker.example", "10.0.0.1").header.rcode == RCODE.NOERROR
    assert _lookup(proxy, "tracker.example", "10.0.0.2").header.rcode == RCODE.NXDOMAIN
    listing = client.get("/dns/allow").json()
    assert listing["household"] == [] and listing["devices"][0]["device_id"] == a
    assert client.delete(f"/dns/allow/tracker.example?scope=device&device_id={a}",
                         headers=auth_headers).status_code == 200


# ---- endpoint rules -----------------------------------------------------------

def test_threat_needs_explicit_confirmation(client, auth_headers, proxy):
    proxy.block_sources = lambda: [_threat("evil.example")]
    check = client.get("/dns/check", params={"domain": "evil.example"}).json()
    assert check["blocked"] and check["needs_confirm"] and check["category"] == THREAT
    r = client.post("/dns/allow", json={"domain": "evil.example"}, headers=auth_headers)
    assert r.status_code == 409 and "malware" in r.json()["detail"]
    assert _lookup(proxy, "evil.example").header.rcode == RCODE.NXDOMAIN
    r = client.post("/dns/allow", json={"domain": "evil.example", "confirm_threat": True},
                    headers=auth_headers)
    assert r.status_code == 201 and r.json()["threat_confirmed"] is True
    assert _lookup(proxy, "evil.example").header.rcode == RCODE.NOERROR


def test_allowing_while_paused_or_quarantined_is_refused(client, auth_headers, proxy, db_path):
    dev = _insert_device(db_path, "AA:00:00:00:00:03", "10.0.0.3")
    with models.get_conn(db_path) as conn:
        models.set_device_policy(conn, dev, internet_enabled=False)
    r = client.post("/dns/allow", json={"domain": "tracker.example", "scope": "device",
                                        "device_id": dev}, headers=auth_headers)
    assert r.status_code == 409 and "paused" in r.json()["detail"]
    check = client.get("/dns/check", params={"domain": "tracker.example", "device_id": dev}).json()
    assert check["blocked"] and not check["overridable"] and "paused" in check["explanation"]
    assert _lookup(proxy, "tracker.example", "10.0.0.3").header.rcode == RCODE.NXDOMAIN

    quarantined = _insert_device(db_path, "AA:00:00:00:00:04", "10.0.0.4", is_authorized=2)
    r = client.post("/dns/allow", json={"domain": "tracker.example", "scope": "device",
                                        "device_id": quarantined}, headers=auth_headers)
    assert r.status_code == 409
    check = client.get("/dns/check", params={"domain": "x.example", "device_id": quarantined}).json()
    assert check["blocked"] and not check["overridable"]


@pytest.mark.parametrize("body,status", [
    ({"domain": "not a domain"}, 400),
    ({"domain": "localhost"}, 400),
    ({"domain": "x.example", "scope": "device"}, 400),
    ({"domain": "x.example", "scope": "galaxy"}, 400),
    ({"domain": "x.example", "minutes": 0}, 400),
    ({"domain": "x.example", "minutes": 525601}, 400),
    ({"domain": "x.example", "scope": "device", "device_id": 9999}, 404),
])
def test_allow_validation(client, auth_headers, patched_db, body, status):
    r = client.post("/dns/allow", json=body, headers=auth_headers)
    assert r.status_code == status and isinstance(r.json()["detail"], str)


def test_delete_missing_is_404_and_check_validates(client, auth_headers, patched_db):
    assert client.delete("/dns/allow/nothing.example", headers=auth_headers).status_code == 404
    assert client.get("/dns/check", params={"domain": "???"}).status_code == 400
    assert client.get("/dns/check", params={"domain": "a.example", "device_id": 999}).status_code == 404


def test_mutations_require_auth(client, patched_db):
    assert client.post("/dns/allow", json={"domain": "x.example"}).status_code == 401
    assert client.delete("/dns/allow/x.example").status_code == 401
    assert client.get("/dns/allow").status_code == 200


def test_check_reports_clean_domain(client, patched_db):
    data = client.get("/dns/check", params={"domain": "fine.example"}).json()
    assert data["blocked"] is False and data["overridable"] is False and data["category"] is None
