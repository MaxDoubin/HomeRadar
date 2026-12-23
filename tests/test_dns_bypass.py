"""B4: bypass canaries, public encrypted-DNS resolvers and detection."""
from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest
from dnslib import DNSRecord, RCODE

from backend.db import models
from backend.dns import bypass, categories
from backend.dns.decision import BLOCK, Decision, QueryContext, decide
from backend.dns.proxy import DNSProxy
from tests.test_dns_decision import _proxy
from tests.test_dns_proxy import _insert_device, _valid_answer

STOPPED = Decision(BLOCK, categories.BYPASS, code="private_dns")


def ctx(domain, **settings):
    return QueryContext(domain=domain, now=datetime(2026, 1, 1, 12, 0), settings=settings)


# --- matching ---------------------------------------------------------------

@pytest.mark.parametrize("name", [
    "use-application-dns.net", "x.use-application-dns.net", "mask.icloud.com",
    "mask-h2.icloud.com", "MASK.iCloud.com.",
])
def test_canaries_match(name):
    assert bypass.match_canary(name)


@pytest.mark.parametrize("name", [
    "icloud.com", "www.icloud.com", "notmask.icloud.com", "use-application-dns.net.example",
    "xuse-application-dns.net",
])
def test_canaries_no_false_positives(name):
    assert bypass.match_canary(name) is None


@pytest.mark.parametrize("name", [
    "dns.google", "dns64.dns.google", "8888.dns.google", "cloudflare-dns.com",
    "mozilla.cloudflare-dns.com", "one.one.one.one", "abc123.dns.nextdns.io", "dns.quad9.net",
    "doh.opendns.com", "dns.sb", "x.doh.pub",
])
def test_resolvers_match(name):
    assert bypass.match_resolver(name)


@pytest.mark.parametrize("name", [
    "google", "www.google.com", "notdns.google.example", "notdns.google", "xdns.sb",
    "cloudflare.com", "nextdns.io", "one.one.one.two", "dns.google.example.com",
])
def test_resolvers_no_false_positives(name):
    assert bypass.match_resolver(name) is None


def test_resolver_table_has_required_hosts():
    required = {"dns.google", "cloudflare-dns.com", "dns.quad9.net", "doh.opendns.com",
                "dns.nextdns.io", "dns.adguard-dns.com", "doh.cleanbrowsing.org", "doh.pub"}
    assert required <= set(bypass.PUBLIC_RESOLVERS)


# --- stage / toggles --------------------------------------------------------

def test_stage_respects_toggles():
    assert decide(ctx("mask.icloud.com")).action == "allow"
    on = decide(ctx("mask.icloud.com", block_bypass_canaries="true"))
    assert on.blocked and on.category == categories.BYPASS and on.source == "bypass protection"
    assert on.matched_rule == "mask.icloud.com" and on.reason
    # canaries on does not block resolvers
    assert not decide(ctx("dns.google", block_bypass_canaries="true")).blocked
    doh = decide(ctx("a.dns.nextdns.io", block_public_doh="true"))
    assert doh.blocked and doh.category == categories.BYPASS and doh.matched_rule == "dns.nextdns.io"
    assert not decide(ctx("mask.icloud.com", block_public_doh="true")).blocked
    assert not decide(ctx("dns.google", block_public_doh="false")).blocked
    assert not decide(ctx("example.com", block_bypass_canaries="true",
                          block_public_doh="true")).blocked


# --- new install vs upgrade defaults ---------------------------------------

def _setting(path, key):
    with sqlite3.connect(path) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def test_new_install_defaults_canaries_on(tmp_path):
    path = str(tmp_path / "new.db")
    models.init_db(path)
    assert _setting(path, "block_bypass_canaries") == "true"
    assert _setting(path, "block_bypass_canaries_origin") == "new_install"
    assert _setting(path, "block_public_doh") is None


def test_default_never_flips_later(tmp_path):
    path = str(tmp_path / "new.db")
    models.init_db(path)
    with models.get_conn(path) as conn:
        models.upsert_device(conn, mac="AA:00:00:00:00:01", ip="10.0.0.2", hostname=None,
                             vendor=None)
    models.init_db(path)
    assert _setting(path, "block_bypass_canaries") == "true"


@pytest.mark.parametrize("seed", ["device", "traffic", "settings"])
def test_upgrade_with_existing_data_defaults_off(tmp_path, seed):
    path = str(tmp_path / "old.db")
    models.init_db(path)
    with sqlite3.connect(path) as conn:  # simulate a pre-feature database
        conn.execute("DELETE FROM settings")
    with models.get_conn(path) as conn:
        if seed == "device":
            models.upsert_device(conn, mac="AA:00:00:00:00:02", ip="10.0.0.3", hostname=None,
                                 vendor=None)
        elif seed == "traffic":
            models.log_traffic(conn, device_id=None, domain="a.example")
        else:
            models.set_settings(conn, {"household_name": "Smiths"})
    models.init_db(path)
    assert _setting(path, "block_bypass_canaries") == "false"
    assert _setting(path, "block_bypass_canaries_origin") == "upgrade"
    models.init_db(path)
    assert _setting(path, "block_bypass_canaries") == "false"


def test_explicit_choice_is_never_overwritten(tmp_path):
    path = str(tmp_path / "x.db")
    models.init_db(path)
    with models.get_conn(path) as conn:
        models.set_settings(conn, {"block_bypass_canaries": "false"})
    models.init_db(path)
    assert _setting(path, "block_bypass_canaries") == "false"


# --- proxy pipeline ----------------------------------------------------------

def _set(db_path, **values):
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, values)


def test_canary_nxdomain_logged_as_bypass_no_alert(patched_db, db_path, tmp_path):
    _insert_device(db_path, "AA:BB:CC:DD:EE:10", "10.0.0.10")
    proxy = _proxy(tmp_path, [])
    response = proxy._process(DNSRecord.question("use-application-dns.net", "A").pack(),
                              "10.0.0.10")
    assert DNSRecord.parse(response).header.rcode == RCODE.NXDOMAIN
    with models.get_conn(db_path) as conn:
        rows = [dict(r) for r in models.list_traffic(conn)]
        alerts = models.list_alerts(conn)
    assert rows[0]["block_category"] == categories.BYPASS
    assert rows[0]["threat_level"] == "none" and rows[0]["was_blocked"] == 1
    assert alerts == []


def test_resolver_lookup_blocked_when_enabled(patched_db, db_path, tmp_path):
    _set(db_path, block_public_doh="true")
    proxy = _proxy(tmp_path, [])
    response = proxy._process(DNSRecord.question("dns.google", "A").pack(), "10.0.0.11")
    assert DNSRecord.parse(response).header.rcode == RCODE.NXDOMAIN
    with models.get_conn(db_path) as conn:
        assert models.list_traffic(conn)[0]["block_category"] == categories.BYPASS


def test_resolver_lookup_allowed_when_blocking_off(patched_db, db_path, tmp_path, monkeypatch):
    proxy = _proxy(tmp_path, [])
    monkeypatch.setattr(proxy, "_resolve", lambda payload: _valid_answer(payload))
    response = proxy._process(DNSRecord.question("dns.google", "A").pack(), "10.0.0.12")
    assert DNSRecord.parse(response).header.rcode == RCODE.NOERROR


# --- detection ---------------------------------------------------------------

def _alerts(db_path, title=bypass.ALERT_TITLE):
    with models.get_conn(db_path) as conn:
        return [a for a in models.list_alerts(conn) if a["title"] == title]


def test_detection_dedups_per_device(patched_db, db_path, tmp_path, monkeypatch):
    first = _insert_device(db_path, "AA:BB:CC:DD:EE:20", "10.0.0.20")
    second = _insert_device(db_path, "AA:BB:CC:DD:EE:21", "10.0.0.21")
    proxy = _proxy(tmp_path, [])
    monkeypatch.setattr(proxy, "_resolve", lambda payload: _valid_answer(payload))
    for ip in ("10.0.0.20", "10.0.0.20"):
        proxy._process(DNSRecord.question("cloudflare-dns.com", "A").pack(), ip)
    assert len(_alerts(db_path)) == 1
    proxy._process(DNSRecord.question("mozilla.cloudflare-dns.com", "A").pack(), "10.0.0.21")
    alerts = _alerts(db_path)
    assert len(alerts) == 2
    assert {a["device_id"] for a in alerts} == {first, second}
    assert all(a["severity"] == "info" for a in alerts)
    assert "Secure DNS" in alerts[0]["description"]


def _device_row(db_path, mac, ip):
    device_id = _insert_device(db_path, mac, ip)
    return {"id": device_id}


def _backdate(db_path, alert_id, hours):
    from datetime import datetime, timedelta, timezone

    stamp = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    with models.get_conn(db_path) as conn:
        conn.execute("UPDATE alerts SET created_at = ? WHERE id = ?", (stamp, alert_id))


def test_alert_rule_is_one_per_device_per_day(patched_db, db_path):
    device = _device_row(db_path, "AA:BB:CC:DD:EE:30", "10.0.0.30")
    other = _device_row(db_path, "AA:BB:CC:DD:EE:31", "10.0.0.31")

    with models.get_conn(db_path) as conn:
        first = bypass.detect(conn, device, "dns.google")
        assert first is not None
        # Still open: a different resolver name only refreshes the same alert.
        assert bypass.detect(conn, device, "cloudflare-dns.com") is None
        row = conn.execute("SELECT * FROM alerts WHERE id = ?", (first,)).fetchone()
        assert row["alert_key"] == bypass.ALERT_KEY == "encrypted-dns-bypass"
        assert row["occurrence_count"] == 2
        # Another device is flagged on its own.
        assert bypass.detect(conn, other, "dns.google") is not None

        # Handled by the household: no new alert for the rest of the day.
        models.resolve_alert(conn, first)
        assert bypass.detect(conn, device, "dns.google") is None
        assert bypass.detect(conn, device, "dns.quad9.net") is None
    assert len([a for a in _alerts(db_path) if a["device_id"] == device["id"]]) == 1

    # A day after the first alert the device can be flagged again.
    _backdate(db_path, first, hours=25)
    with models.get_conn(db_path) as conn:
        second = bypass.detect(conn, device, "dns.google")
        assert second is not None and second != first
        assert bypass.detect(conn, device, "dns.google") is None
    assert len([a for a in _alerts(db_path) if a["device_id"] == device["id"]]) == 2


def test_open_alert_never_duplicates_however_old(patched_db, db_path):
    device = _device_row(db_path, "AA:BB:CC:DD:EE:32", "10.0.0.32")
    with models.get_conn(db_path) as conn:
        first = bypass.detect(conn, device, "dns.google")
    _backdate(db_path, first, hours=24 * 9)
    with models.get_conn(db_path) as conn:
        assert bypass.detect(conn, device, "dns.google") is None
    assert len(_alerts(db_path)) == 1


def test_alert_raised_before_the_explicit_key_is_adopted(patched_db, db_path):
    """An open alert stored under the old title-derived key must not get a twin."""
    device = _device_row(db_path, "AA:BB:CC:DD:EE:33", "10.0.0.33")
    with models.get_conn(db_path) as conn:
        old = models.create_alert(conn, device["id"], "info", bypass.ALERT_TITLE, "old text")
        assert conn.execute("SELECT alert_key FROM alerts WHERE id = ?", (old,)).fetchone()[0] \
            == models.derive_alert_key(bypass.ALERT_TITLE) != bypass.ALERT_KEY
        assert bypass.detect(conn, device, "dns.google") is None
        row = conn.execute("SELECT * FROM alerts WHERE id = ?", (old,)).fetchone()
        assert row["alert_key"] == bypass.ALERT_KEY and row["occurrence_count"] == 2
    assert len(_alerts(db_path)) == 1


def test_detection_works_when_blocking_is_on(patched_db, db_path, tmp_path):
    _insert_device(db_path, "AA:BB:CC:DD:EE:22", "10.0.0.22")
    _set(db_path, block_public_doh="true")
    proxy = _proxy(tmp_path, [])
    proxy._process(DNSRecord.question("dns.quad9.net", "A").pack(), "10.0.0.22")
    proxy._process(DNSRecord.question("dns.quad9.net", "A").pack(), "10.0.0.22")
    # It was stopped, so the household is told about an attempt and not about a success.
    assert _alerts(db_path) == []
    tried, = _alerts(db_path, bypass.TRIED_TITLE)
    assert "did not let it through" in tried["description"]
    assert tried["alert_key"] == bypass.ALERT_KEY and tried["occurrence_count"] == 2


def test_an_attempt_that_later_gets_through_is_told_as_such(patched_db, db_path):
    device = _device_row(db_path, "AA:BB:CC:DD:EE:24", "10.0.0.24")
    with models.get_conn(db_path) as conn:
        first = bypass.detect(conn, device, "dns.google", STOPPED)
        assert first is not None and bypass.detect(conn, device, "dns.google", Decision()) is None
    now_open, = _alerts(db_path)
    assert now_open["id"] == first and "may be using" in now_open["description"]
    with models.get_conn(db_path) as conn:
        assert bypass.detect(conn, device, "dns.google", STOPPED) is None
    assert len(_alerts(db_path)) == 1, "an attempt that was stopped does not take back the warning"


def _put_away(conn):
    conn.execute("UPDATE alerts SET is_resolved = 1")


def test_a_success_is_told_although_the_attempt_was_put_away(patched_db, db_path):
    """"Nothing you need to do" was read and put away. An hour later it gets through."""
    device = _device_row(db_path, "AA:BB:CC:DD:EE:25", "10.0.0.25")
    with models.get_conn(db_path) as conn:
        assert bypass.detect(conn, device, "dns.google", STOPPED) is not None
        _put_away(conn)
        assert bypass.detect(conn, device, "dns.google", STOPPED) is None, "one attempt a day is enough"
        assert bypass.detect(conn, device, "dns.google", Decision()) is not None
    using, = _alerts(db_path)
    assert using["is_resolved"] == 0 and "may be using" in using["description"]
    with models.get_conn(db_path) as conn:
        _put_away(conn)
        for said in (Decision(), STOPPED):
            assert bypass.detect(conn, device, "dns.google", said) is None, "and that one is news once a day"


def test_a_pause_or_a_bedtime_is_no_protection_against_it(patched_db, db_path, tmp_path):
    """While the device is paused nothing gets through, but "nothing you need to do" would be
    wrong: once the pause is over, this does."""
    device = _insert_device(db_path, "AA:BB:CC:DD:EE:26", "10.0.0.26")
    proxy = _proxy(tmp_path, [])
    query = DNSRecord.question("dns.google", "A").pack()
    with models.get_conn(db_path) as conn:
        models.set_device_policy(conn, device, internet_enabled=False)
    proxy._process(query, "10.0.0.26")
    assert _alerts(db_path) == _alerts(db_path, bypass.TRIED_TITLE) == []
    with models.get_conn(db_path) as conn:
        models.set_device_policy(conn, device, internet_enabled=True)
    proxy.invalidate_snapshot()
    proxy._process(query, "10.0.0.26")
    assert len(_alerts(db_path)) == 1 and _alerts(db_path, bypass.TRIED_TITLE) == []


@pytest.mark.parametrize("code, title", [
    ("private_dns", bypass.TRIED_TITLE), ("list", bypass.TRIED_TITLE), ("own_block", bypass.TRIED_TITLE),
    ("paused", None), ("bedtime", None), ("waiting", None), ("blocked", None), ("dinner", None),
])
def test_only_a_rule_about_the_website_counts_as_stopped(patched_db, db_path, code, title):
    device = _device_row(db_path, "AA:BB:CC:DD:EE:27", "10.0.0.27")
    with models.get_conn(db_path) as conn:
        bypass.detect(conn, device, "dns.google", Decision(BLOCK, code=code))
        assert [row[0] for row in conn.execute("SELECT title FROM alerts")] == ([title] if title else [])


def test_detection_can_be_turned_off(patched_db, db_path, tmp_path, monkeypatch):
    _insert_device(db_path, "AA:BB:CC:DD:EE:23", "10.0.0.23")
    _set(db_path, detect_encrypted_dns="false")
    proxy = _proxy(tmp_path, [])
    monkeypatch.setattr(proxy, "_resolve", lambda payload: _valid_answer(payload))
    proxy._process(DNSRecord.question("dns.google", "A").pack(), "10.0.0.23")
    assert _alerts(db_path) == []


def test_canary_alone_never_alerts_and_unknown_device_skipped(patched_db, db_path, tmp_path,
                                                              monkeypatch):
    _insert_device(db_path, "AA:BB:CC:DD:EE:24", "10.0.0.24")
    proxy = _proxy(tmp_path, [])
    monkeypatch.setattr(proxy, "_resolve", lambda payload: _valid_answer(payload))
    proxy._process(DNSRecord.question("mask.icloud.com", "A").pack(), "10.0.0.24")
    proxy._process(DNSRecord.question("dns.google", "A").pack(), "10.0.0.99")  # no such device
    assert _alerts(db_path) == []


# --- own upstream forwarding is unaffected ---------------------------------

def test_hostname_rules_cannot_affect_forwarding(patched_db, db_path, tmp_path, monkeypatch):
    _set(db_path, block_public_doh="true", block_bypass_canaries="true",
         dns_upstream="1.1.1.1,dns.google")
    proxy = DNSProxy(_proxy(tmp_path, []).blocklists, dynamic_upstream=True)
    # A host name configured as an upstream is ignored, never resolved or blocked by name.
    assert all(host.replace(".", "").isdigit() for host, _ in proxy._upstreams())

    sent = []

    class Sock:
        def __init__(self, *a, **k): ...
        def settimeout(self, v): ...
        def connect(self, address): self.peer = address
        def send(self, data):
            sent.append(self.peer)
            self.last = data
        def recv(self, n): return self.last[:2] + _valid_answer(DNSRecord.question("x.example").pack())[2:]
        def __enter__(self): return self
        def __exit__(self, *e): return False

    monkeypatch.setattr("backend.dns.proxy.socket.socket", Sock)
    payload = DNSRecord.question("x.example", "A").pack()
    assert DNSRecord.parse(proxy._forward(payload)).header.rcode == RCODE.NOERROR
    assert sent and sent[0][0] == "1.1.1.1"
    # blocking is a decision-stage concern only; _forward never calls decide()
    monkeypatch.setattr("backend.dns.context.decide", lambda c: pytest.fail("decide in forward"))
    proxy._forward(payload)


# --- API ----------------------------------------------------------------------

def test_get_bypass(client, db_path):
    body = client.get("/dns/bypass").json()
    assert body["block_canaries"] is True  # fresh test db is a new install
    assert body["block_public_doh"] is False and body["detect_encrypted_dns"] is True
    assert "new install" in body["canary_default_reason"]
    assert set(body["canaries"]) >= {"use-application-dns.net", "mask.icloud.com"}
    assert body["resolvers"]["count"] == len(body["resolvers"]["list"]) >= 25
    assert body["devices_detected"] == []


def test_put_bypass_requires_token_and_validates(client, auth_headers):
    assert client.put("/dns/bypass", json={"block_public_doh": True}).status_code in (401, 403)
    bad = client.put("/dns/bypass", json={"block_public_doh": "yes"}, headers=auth_headers)
    assert bad.status_code == 400
    assert client.put("/dns/bypass", json={"nope": True}, headers=auth_headers).status_code == 400


def test_put_bypass_updates_and_marks_choice(client, auth_headers):
    resp = client.put("/dns/bypass", json={"block_canaries": False, "block_public_doh": True},
                      headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["block_canaries"] is False and body["block_public_doh"] is True
    assert body["canary_default_reason"] == bypass.DEFAULT_REASONS["chosen"]
    assert client.get("/dns/bypass").json()["block_public_doh"] is True


def test_put_clears_cache_for_affected_names(client, auth_headers, monkeypatch):
    from backend import services
    from backend.dns.blocklists import BlocklistManager

    proxy = DNSProxy(BlocklistManager("/nonexistent/none.txt"), dynamic_upstream=False)
    payload = DNSRecord.question("dns.google", "A").pack()
    other = DNSRecord.question("example.com", "A").pack()
    from backend.dns.cache import cache_key
    proxy.cache.put(cache_key(payload), _valid_answer(payload))
    proxy.cache.put(cache_key(other), _valid_answer(other))
    monkeypatch.setattr(services, "dns_proxy", proxy)
    client.put("/dns/bypass", json={"block_public_doh": True}, headers=auth_headers)
    assert proxy.cache.get(cache_key(payload), 1) is None
    assert proxy.cache.get(cache_key(other), 1) is not None


def test_devices_detected_lists_recent_lookups(client, db_path):
    dev = _insert_device(db_path, "AA:BB:CC:DD:EE:30", "10.0.0.30")
    with models.get_conn(db_path) as conn:
        models.log_traffic(conn, device_id=dev, domain="dns.google")
        models.log_traffic(conn, device_id=dev, domain="x.dns.nextdns.io")
        models.log_traffic(conn, device_id=dev, domain="example.com")
    found = client.get("/dns/bypass").json()["devices_detected"]
    assert len(found) == 1 and found[0]["device_id"] == dev
    assert found[0]["domain"] in ("dns.google", "x.dns.nextdns.io") and found[0]["last_seen"]
