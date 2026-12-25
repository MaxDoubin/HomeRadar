"""B2: category blocking (malware always on, ads default on, the rest opt-in)."""
from __future__ import annotations

import pytest
from dnslib import DNSRecord, RCODE

from backend import services
from backend.db import models
from backend.dns import categories as cat
from backend.dns import category_lists as lists
from backend.dns.blocklists import BlocklistManager, parse_blocklist
from backend.dns.category_lists import CategoryManager
from backend.dns.proxy import DNSProxy
from tests.test_dns_proxy import _insert_device, _valid_answer

HOSTS = "# c\n127.0.0.1 localhost\n0.0.0.0 bad.example\n0.0.0.0 worse.example # note\n"
ADBLOCK = "! title\n||ads.example^\n||tracker.example^$third-party\n"
PLAIN = "plain.example\n*.wild.example\n\n# x\n"


@pytest.fixture
def manager(tmp_path):
    return CategoryManager(tmp_path / "cats")


@pytest.fixture
def wired(patched_db, manager, tmp_path, monkeypatch):
    monkeypatch.setattr(services, "categories", manager)
    proxy = DNSProxy(BlocklistManager(tmp_path / "bl.txt"), dynamic_upstream=False,
                     categories=manager)
    monkeypatch.setattr(proxy, "_resolve", lambda p: _valid_answer(p))
    return proxy


def _ask(proxy, domain, ip="10.0.0.9"):
    return DNSRecord.parse(proxy._process(DNSRecord.question(domain, "A").pack(), ip))


def _logged(db_path):
    with models.get_conn(db_path) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT domain, was_blocked, block_category FROM traffic_logs ORDER BY id")]


def _enable(db_path, category, on=True):
    with models.get_conn(db_path) as conn:
        lists.save_household_choice(conn, category, on)


# --- parsing and downloads -------------------------------------------------------------

def test_parse_hosts_adblock_and_domain_list():
    assert parse_blocklist(HOSTS) == {"bad.example", "worse.example"}
    # $third-party limits a rule to some requests; DNS cannot honour that, so it is skipped
    assert parse_blocklist(ADBLOCK) == {"ads.example"}
    assert parse_blocklist(PLAIN) == {"plain.example", "wild.example"}


def test_builtin_sets_work_before_any_download(manager):
    assert manager.matched_rule(cat.SOCIAL, "cdn.instagram.com") == "instagram.com"
    assert manager.matched_rule(cat.STREAMING, "www.netflix.com") == "netflix.com"
    assert manager.matched_rule(cat.GAMING, "store.steampowered.com") == "steampowered.com"
    assert manager.matched_rule(cat.ADS_TRACKERS, "x.doubleclick.net") == "doubleclick.net"
    assert manager.matched_rule(cat.SOCIAL, "example.org") is None


def test_every_source_is_https_with_a_stated_licence():
    for category, sources in lists.SOURCES.items():
        assert category in lists.INFO
        for source in sources:
            assert source.url.startswith("https://") and source.licence


def test_no_source_uses_an_address_that_upstream_retired():
    """Checked against the live servers on 2026-12-08: HaGeZi removed the ``domains/``
    folder (404), StevenBlack moved the gambling extension (404), and abuse.ch exports
    answer 410 Gone without a personal Auth-Key. With those addresses the always-on
    Malware & phishing category downloaded nothing and blocked nothing."""
    urls = [source.url for sources in lists.SOURCES.values() for source in sources]
    for url in urls:
        assert "/dns-blocklists/main/domains/" not in url
        assert "abuse.ch" not in url
        assert not url.endswith("/extensions/gambling/hosts")
    assert lists.SOURCES[cat.THREAT], "Malware & phishing needs a list it can download"
    for url in urls:
        if "hagezi/dns-blocklists" in url:
            assert "/main/wildcard/" in url and url.endswith("-onlydomains.txt")


def test_hagezi_onlydomains_format_is_parsed_and_matches_subdomains(manager, monkeypatch):
    text = (
        "# Title: HaGeZi's Threat Intelligence Feeds\n"
        "# Syntax: Domains (without subdomains)\n"
        "# Number of entries: 2\n"
        "#\n"
        "malware-site.example\n"
        "phish.example.net\n"
    )
    monkeypatch.setattr(lists, "_download", lambda url, **kw: text)
    results = manager.update([cat.THREAT])
    assert [(r.status, r.domain_count) for r in results] == [("ok", 2)]
    assert manager.matched_rule(cat.THREAT, "cdn.malware-site.example") == "malware-site.example"
    assert manager.matched_rule(cat.THREAT, "phish.example.net") == "phish.example.net"
    assert manager.matched_rule(cat.THREAT, "example.net") is None


def test_update_swaps_in_download_and_persists(manager, monkeypatch, tmp_path):
    monkeypatch.setattr(lists, "_download", lambda url, **kw: HOSTS)
    results = manager.update([cat.ADULT])
    assert all(r.status == "ok" for r in results)
    assert manager.matched_rule(cat.ADULT, "a.bad.example") == "bad.example"
    assert (tmp_path / "cats" / "adult.txt").read_text().splitlines() == [
        "bad.example", "worse.example"]
    assert CategoryManager(tmp_path / "cats").matched_rule(cat.ADULT, "bad.example")
    assert not list((tmp_path / "cats").glob(".category-*"))


def test_failed_download_keeps_old_list(manager, monkeypatch):
    monkeypatch.setattr(lists, "_download", lambda url, **kw: HOSTS)
    manager.update([cat.GAMBLING])

    def boom(url, **kw):
        raise OSError("offline")

    monkeypatch.setattr(lists, "_download", boom)
    results = manager.update([cat.GAMBLING])
    assert all(r.status == "error" and r.friendly_error for r in results)
    assert manager.matched_rule(cat.GAMBLING, "bad.example")


def test_empty_download_never_replaces_good_list(manager, monkeypatch):
    monkeypatch.setattr(lists, "_download", lambda url, **kw: HOSTS)
    manager.update([cat.THREAT])
    monkeypatch.setattr(lists, "_download", lambda url, **kw: "# nothing here\n")
    results = manager.update([cat.THREAT])
    assert all(r.status == "error" for r in results)
    assert manager.matched_rule(cat.THREAT, "bad.example")


def test_partial_failure_keeps_previous_domains(manager, monkeypatch):
    # Two sources, so one can fail while the other succeeds. The real threat table has
    # a single source since the URLhaus host file started needing an Auth-Key.
    first = "https://lists.example.test/one.txt"
    monkeypatch.setitem(lists.SOURCES, cat.THREAT, [
        lists.Source(first, "test"),
        lists.Source("https://lists.example.test/two.txt", "test"),
    ])
    monkeypatch.setattr(lists, "_download", lambda url, **kw: HOSTS)
    manager.update([cat.THREAT])

    def partial(url, **kw):
        if url == first:
            return "0.0.0.0 new.example\n"
        raise OSError("down")

    monkeypatch.setattr(lists, "_download", partial)
    manager.update([cat.THREAT])
    assert manager.matched_rule(cat.THREAT, "new.example")
    assert manager.matched_rule(cat.THREAT, "bad.example")


def test_download_rejects_http_and_oversize(monkeypatch):
    with pytest.raises(ValueError):
        lists._download("http://insecure.example/list")

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            return b"a" * n

    monkeypatch.setattr("backend.dns.blocklists._open_once", lambda *a, **k: Response())
    with pytest.raises(ValueError, match="safety limit"):
        lists._download("https://example.org/list", max_bytes=100)


# --- switches and the resolver -----------------------------------------------------------

def test_default_behaviour_ads_on_everything_else_off(wired, patched_db):
    assert _ask(wired, "x.doubleclick.net").header.rcode == RCODE.NXDOMAIN
    for domain in ("www.netflix.com", "instagram.com", "pornhub.com", "bet365.com",
                   "roblox.com"):
        assert _ask(wired, domain).header.rcode == RCODE.NOERROR
    rows = _logged(patched_db)
    assert rows[0]["block_category"] == cat.ADS_TRACKERS
    assert all(r["block_category"] is None for r in rows[1:])


def test_household_toggle_blocks_and_logs_category(wired, patched_db):
    for category, domain in [(cat.SOCIAL, "m.instagram.com"), (cat.GAMING, "roblox.com"),
                             (cat.STREAMING, "netflix.com"), (cat.ADULT, "pornhub.com"),
                             (cat.GAMBLING, "bet365.com")]:
        _enable(patched_db, category)
        assert _ask(wired, domain).header.rcode == RCODE.NXDOMAIN
    assert [r["block_category"] for r in _logged(patched_db)] == [
        cat.SOCIAL, cat.GAMING, cat.STREAMING, cat.ADULT, cat.GAMBLING]
    with models.get_conn(patched_db) as conn:
        assert not models.list_alerts(conn)  # household choices are never threats


def test_turning_ads_off_also_stops_community_list(wired, patched_db, tmp_path):
    (tmp_path / "bl.txt").write_text("adserver.example\n")
    wired.blocklists.load()
    assert _ask(wired, "adserver.example").header.rcode == RCODE.NXDOMAIN
    _enable(patched_db, cat.ADS_TRACKERS, False)
    assert _ask(wired, "adserver.example").header.rcode == RCODE.NOERROR


def test_device_override_on_and_off(wired, patched_db):
    laptop = _insert_device(patched_db, "AA:BB:CC:DD:EE:01", "10.0.0.5")
    kid = _insert_device(patched_db, "AA:BB:CC:DD:EE:02", "10.0.0.6")
    with models.get_conn(patched_db) as conn:
        lists.set_device_mode(conn, kid, cat.SOCIAL, "on")
    assert _ask(wired, "tiktok.com", "10.0.0.6").header.rcode == RCODE.NXDOMAIN
    assert _ask(wired, "tiktok.com", "10.0.0.5").header.rcode == RCODE.NOERROR
    # household on, one device opts out
    _enable(patched_db, cat.SOCIAL)
    with models.get_conn(patched_db) as conn:
        lists.set_device_mode(conn, laptop, cat.SOCIAL, "off")
    assert _ask(wired, "tiktok.com", "10.0.0.5").header.rcode == RCODE.NOERROR
    assert _ask(wired, "tiktok.com", "10.0.0.7").header.rcode == RCODE.NXDOMAIN
    with models.get_conn(patched_db) as conn:
        lists.set_device_mode(conn, laptop, cat.SOCIAL, None)
    assert _ask(wired, "tiktok.com", "10.0.0.5").header.rcode == RCODE.NXDOMAIN


def test_threat_blocks_alert_and_cannot_be_overridden_off(wired, patched_db, manager):
    manager.replace(cat.THREAT, {"phish.example"})
    device = _insert_device(patched_db, "AA:BB:CC:DD:EE:03", "10.0.0.8")
    with models.get_conn(patched_db) as conn:
        # a stray 'off' row for malware must have no effect
        conn.execute("INSERT INTO device_category_overrides VALUES (?, 'threat', 'off')",
                     (device,))
    assert _ask(wired, "login.phish.example", "10.0.0.8").header.rcode == RCODE.NXDOMAIN
    assert _logged(patched_db)[0]["block_category"] == cat.THREAT
    with models.get_conn(patched_db) as conn:
        assert len(models.list_alerts(conn)) == 1


def test_only_malware_raises_alert_when_ads_blocked(wired, patched_db):
    _ask(wired, "x.doubleclick.net")
    with models.get_conn(patched_db) as conn:
        assert not models.list_alerts(conn)


def test_without_category_manager_proxy_is_unchanged(patched_db, tmp_path):
    proxy = DNSProxy(BlocklistManager(tmp_path / "bl.txt"), dynamic_upstream=False)
    assert proxy.block_sources() == [proxy.blocklists]


def test_block_sources_order_threat_first_community_last(wired):
    sources = wired.block_sources()
    assert sources[0].category == cat.THREAT
    assert getattr(sources[-1], "community", None) is wired.blocklists


# --- endpoints -----------------------------------------------------------------------------

def test_list_categories(client, wired, patched_db):
    _ask(wired, "x.doubleclick.net")
    body = client.get("/dns/categories").json()
    by_id = {c["id"]: c for c in body["categories"]}
    assert list(by_id) == list(lists.ORDER)
    assert by_id["threat"]["always_on"] and by_id["threat"]["enabled"]
    assert by_id["ads_trackers"]["enabled"] and by_id["ads_trackers"]["blocked_24h"] == 1
    assert not by_id["social"]["enabled"] and by_id["social"]["domain_count"] > 0
    assert by_id["adult"]["sources"][0]["licence"] and by_id["adult"]["sources"][0]["url"]
    assert by_id["social"]["device_overrides_count"] == 0


def test_toggle_requires_token_and_persists(client, wired, auth_headers, patched_db):
    assert client.post("/dns/categories/social", json={"enabled": True}).status_code in (401, 403)
    response = client.post("/dns/categories/social", json={"enabled": True},
                           headers=auth_headers)
    assert response.status_code == 200 and response.json() == {"id": "social", "enabled": True}
    by_id = {c["id"]: c for c in client.get("/dns/categories").json()["categories"]}
    assert by_id["social"]["enabled"]
    assert _ask(wired, "tiktok.com").header.rcode == RCODE.NXDOMAIN
    client.post("/dns/categories/social", json={"enabled": False}, headers=auth_headers)
    assert _ask(wired, "tiktok.com").header.rcode == RCODE.NOERROR


def test_malware_cannot_be_disabled(client, wired, auth_headers):
    response = client.post("/dns/categories/threat", json={"enabled": False},
                           headers=auth_headers)
    assert response.status_code == 400
    assert "always on" in response.json()["detail"]
    assert client.post("/dns/categories/threat", json={"enabled": True},
                       headers=auth_headers).status_code == 200
    assert client.post("/dns/categories/nope", json={"enabled": True},
                       headers=auth_headers).status_code == 404


def test_device_override_endpoints(client, wired, auth_headers, patched_db):
    device = _insert_device(patched_db, "AA:BB:CC:DD:EE:09", "10.0.0.20")
    url = f"/devices/{device}/dns/categories"
    assert client.put(f"{url}/gaming", json={"mode": "on"}).status_code in (401, 403)
    assert client.put(f"{url}/gaming", json={"mode": "on"}, headers=auth_headers).status_code == 200
    assert _ask(wired, "roblox.com", "10.0.0.20").header.rcode == RCODE.NXDOMAIN
    body = client.get(url).json()
    gaming = next(c for c in body["categories"] if c["id"] == "gaming")
    assert gaming == {"id": "gaming", "name": "Gaming", "always_on": False,
                      "household_enabled": False, "mode": "on", "effective_enabled": True,
                      "list_state": "built_in"}
    by_id = {c["id"]: c for c in client.get("/dns/categories").json()["categories"]}
    assert by_id["gaming"]["device_overrides_count"] == 1
    assert client.put(f"{url}/gaming", json={"mode": "maybe"},
                      headers=auth_headers).status_code == 400
    assert client.put(f"{url}/threat", json={"mode": "off"},
                      headers=auth_headers).status_code == 400
    assert client.delete(f"{url}/gaming", headers=auth_headers).status_code == 200
    assert _ask(wired, "roblox.com", "10.0.0.20").header.rcode == RCODE.NOERROR
    assert client.put("/devices/9999/dns/categories/gaming", json={"mode": "on"},
                      headers=auth_headers).status_code == 404
    assert client.get("/devices/9999/dns/categories").status_code == 404


def test_update_endpoint_uses_mocked_download(client, wired, auth_headers, monkeypatch):
    monkeypatch.setattr(lists, "_download", lambda url, **kw: "0.0.0.0 evil.example\n")
    assert client.post("/dns/categories/update").status_code in (401, 403)
    body = client.post("/dns/categories/update", headers=auth_headers).json()
    assert body["ok"] and "threat" in body["categories_updated"]
    assert wired.categories.matched_rule(cat.THREAT, "evil.example") == "evil.example"
    by_id = {c["id"]: c for c in client.get("/dns/categories").json()["categories"]}
    assert by_id["threat"]["sources"][0]["ok"] is True
    assert by_id["threat"]["sources"][0]["updated_at"]
