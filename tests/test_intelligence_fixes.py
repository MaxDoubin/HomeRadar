"""Regression tests for the intelligence audit fixes (INT-06 to INT-14, INT-18)."""
from __future__ import annotations

import json
import random
import sqlite3
import urllib.error
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from backend import config
from backend.db import models
from backend.insights import bedtime, trackers, vulnerabilities
from backend.monitor import anomaly_detection, cisa_kev, habits, threat_intel
from backend.monitor.traffic_analyzer import DEAUTH_FRAME_THRESHOLD, PassiveTrafficMonitor

LA = ZoneInfo("America/Los_Angeles")
NOW = datetime(2026, 10, 20, 15, 30, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


def _device(conn, mac="AA:BB:CC:00:00:01", hostname="Kitchen speaker", vendor="Sonos", **extra):
    return models.upsert_device(conn, mac=mac, ip="192.168.1.40", hostname=hostname, vendor=vendor, **extra)


def _traffic(conn, device_id, moment, domain="api.example", sent=100, received=50, blocked=0, dest_ip=None):
    conn.execute(
        """INSERT INTO traffic_logs (device_id, domain, dest_ip, bytes_sent, bytes_received,
                                     was_blocked, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (device_id, domain, dest_ip, sent, received, blocked, moment.isoformat()),
    )


# --- INT-06: household timezone ---------------------------------------------------


def test_hour_bucket_uses_the_given_zone():
    start = datetime(2026, 10, 20, 10, tzinfo=timezone.utc)  # 03:00 in Los Angeles (PDT)
    assert habits.HourBucket(start, tz=LA).local_hour == 3
    assert habits.HourBucket(start, tz=ZoneInfo("UTC")).local_hour == 10


def test_latest_local_hour_respects_zone():
    moment = habits.latest_local_hour(NOW, 3, LA)
    assert moment.astimezone(LA).hour == 3
    assert moment.astimezone(LA).date() >= date(2026, 10, 19)


def test_profile_and_buckets_follow_household_timezone_setting(db_path):
    with models.get_conn(db_path) as conn:
        device_id = _device(conn)
        models.set_settings(conn, {"household_timezone": "America/Los_Angeles"})
        end = habits.floor_hour(NOW)
        # Busy every day at 20:00 UTC == 13:00 PDT.
        for day in range(1, 4):
            for _ in range(5):
                _traffic(conn, device_id, end.replace(hour=20) - timedelta(days=day))
        buckets = habits.hourly_buckets(conn, device_id, end)
        assert {bucket.local_hour for bucket in buckets if bucket.queries} == {13}
        profile = habits.profile(conn, device_id, now=NOW)
    assert profile["timezone"] == "America/Los_Angeles"
    assert profile["typical_active_hours"].index(max(profile["typical_active_hours"])) == 13


def test_timezone_change_resets_learned_state(db_path):
    with models.get_conn(db_path) as conn:
        device_id, _ = _seeded_camera(conn)
        models.set_settings(conn, {"household_timezone": "America/Los_Angeles"})
        assert habits.analyze_device_habits(conn, device_id, now=NOW) is not None
        assert habits.analyze_device_habits(conn, device_id, now=NOW) is None
        stored = conn.execute("SELECT timezone FROM device_habits").fetchone()["timezone"]
        assert stored == "America/Los_Angeles"
        models.set_settings(conn, {"household_timezone": "Europe/London"})
        # Same completed hour, new zone: the state is dropped and the hour re-scored.
        assert habits.analyze_device_habits(conn, device_id, now=NOW) is not None
        assert conn.execute("SELECT timezone FROM device_habits").fetchone()["timezone"] == "Europe/London"


def test_demo_seeding_uses_household_zone(db_path):
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"household_timezone": "Asia/Tokyo"})
        device, result, _ = habits.simulate_night_upload(conn, "192.168.1.77", now=NOW)
        assert result is not None and result.is_anomaly
        tokyo = ZoneInfo("Asia/Tokyo")
        assert result.bucket_start.astimezone(tokyo).hour == 3
        assert "around 3 AM" in habits.describe(device, result)


# --- INT-14: seen domains, honest bytes, flagged hours ------------------------------


def _seeded_camera(conn, mac="2C:AA:8E:00:00:01"):
    device_id = _device(conn, mac=mac, hostname="Hall camera")
    anomaly = habits.latest_local_hour(NOW, 3)
    habits.seed_demo_history(conn, device_id, anomaly, habits.floor_hour(NOW), random.Random(1))
    return device_id, anomaly


def test_retention_purge_does_not_make_old_domains_new(db_path):
    with models.get_conn(db_path) as conn:
        device_id = _device(conn)
        end = habits.floor_hour(NOW)
        _traffic(conn, device_id, end - timedelta(days=10), domain="old.example")
        _traffic(conn, device_id, end - 2 * HOUR, domain="old.example")
        _traffic(conn, device_id, end - 2 * HOUR, domain="fresh.example")
        before = habits.hourly_buckets(conn, device_id, end)
        assert sum(bucket.new_domains for bucket in before) == 1  # only fresh.example
        conn.execute("DELETE FROM traffic_logs WHERE created_at < ?", ((end - timedelta(days=5)).isoformat(),))
        after = habits.hourly_buckets(conn, device_id, end)
        assert sum(bucket.new_domains for bucket in after) == 1
        assert conn.execute("SELECT COUNT(*) FROM seen_domains").fetchone()[0] == 2


def test_dns_packet_bytes_are_never_called_data_sent(db_path):
    history = [habits.HourBucket(NOW - (72 - i) * HOUR, bytes=3000, queries=2) for i in range(72)]
    target = habits.HourBucket(NOW, bytes=80_000_000, queries=30)  # huge "bytes", all from DNS rows
    assert not any("sent" in reason for reason in habits.explain(target, history))
    target.real_bytes = 80_000_000  # now backed by sniffed flows
    assert any(reason.startswith("sent ") for reason in habits.explain(target, history))
    with models.get_conn(db_path) as conn:
        device_id = _device(conn)
        end = habits.floor_hour(NOW)
        _traffic(conn, device_id, end - HOUR, domain="dns.example", sent=60, received=120)
        _traffic(conn, device_id, end - HOUR, domain=None, sent=2_000_000, received=0, dest_ip="203.0.113.9")
        bucket = habits.hourly_buckets(conn, device_id, end)[-1]
    assert bucket.real_bytes == 2_000_000 and bucket.queries == 1


def test_flagged_hours_are_excluded_from_training(db_path, monkeypatch):
    with models.get_conn(db_path) as conn:
        device_id, anomaly = _seeded_camera(conn)
        result = habits.score_hour(conn, device_id, anomaly)
        habits.record_result(conn, models.get_device(conn, device_id), result)
        assert conn.execute("SELECT COUNT(*) FROM habit_flagged_hours").fetchone()[0] == 1
        seen = {}
        original = habits.IsolationForest.fit

        def spy(self, rows):
            seen["rows"] = len(rows)
            return original(self, rows)

        monkeypatch.setattr(habits.IsolationForest, "fit", spy)
        later = anomaly + 5 * HOUR
        habits.score_hour(conn, device_id, later)
        trained_with_flag = seen["rows"]
        conn.execute("DELETE FROM habit_flagged_hours")
        habits.score_hour(conn, device_id, later)
    assert trained_with_flag == seen["rows"] - 1


# --- INT-07: anomaly detector -------------------------------------------------------


def _baseline(conn, device_id, metric, values):
    for value in values:
        assert anomaly_detection.observe_metric(conn, device_id, metric, value) is None


def test_small_absolute_changes_are_not_anomalies(db_path):
    with models.get_conn(db_path) as conn:
        device_id = _device(conn)
        _baseline(conn, device_id, "queries", [4, 5, 6, 5] * 12)
        assert anomaly_detection.observe_metric(conn, device_id, "queries", 12) is None
        assert anomaly_detection.observe_metric(conn, device_id, "queries", 19) is None


def test_needs_two_days_of_samples(db_path):
    with models.get_conn(db_path) as conn:
        device_id = _device(conn)
        _baseline(conn, device_id, "queries", [5, 6, 5, 6] * 6)  # 24 hourly samples
        assert anomaly_detection.observe_metric(conn, device_id, "queries", 400) is None


def test_flagged_value_is_not_folded_into_baseline(db_path):
    with models.get_conn(db_path) as conn:
        device_id = _device(conn)
        _baseline(conn, device_id, "queries", [5, 6, 5, 6] * 12)
        first = anomaly_detection.observe_metric(conn, device_id, "queries", 400)
        second = anomaly_detection.observe_metric(conn, device_id, "queries", 400)
        row = conn.execute("SELECT mean, samples FROM behavior_baselines").fetchone()
    assert first is not None and second is not None  # still flagged the next hour
    assert row["samples"] == 48 and row["mean"] < 7


def test_analyze_device_alert_text_and_one_sample_per_hour(db_path, monkeypatch):
    called = []
    monkeypatch.setattr(habits, "analyze_device_habits", lambda conn, device_id, now=None: called.append(device_id))
    with models.get_conn(db_path) as conn:
        device_id = _device(conn)
        now = datetime(2026, 10, 20, 12, 5, tzinfo=timezone.utc)
        _baseline(conn, device_id, "queries", [5, 6, 5, 6] * 12)
        _baseline(conn, device_id, "unique_domains", [2, 3] * 24)
        _baseline(conn, device_id, "bytes", [0] * 48)
        # Make the last "completed hour" busy: 120 lookups to 40 distinct domains.
        for index in range(120):
            _traffic(conn, device_id, datetime(2026, 10, 20, 11, index % 60, tzinfo=timezone.utc),
                     domain=f"site{index % 40}.example")
        # Backdate the baselines so this call counts as the next hourly sample.
        conn.execute("UPDATE behavior_baselines SET updated_at = ?", ((now - 2 * HOUR).isoformat(),))
        anomalies = anomaly_detection.analyze_device(conn, device_id, now)
        again = anomaly_detection.analyze_device(conn, device_id, now + timedelta(minutes=5))
        alerts = models.list_alerts(conn)
    assert called == [device_id, device_id]
    assert {item.metric for item in anomalies} == {"queries", "unique_domains"}
    assert again == []  # same clock hour: no overlapping resample
    assert len(alerts) == 2
    assert all("standard deviation" not in alert["description"] for alert in alerts)
    assert all(alert["occurrence_count"] == 1 for alert in alerts)


# --- INT-08: reputation lookups -----------------------------------------------------


class _Response:
    def __init__(self, payload, headers=None):
        self._data = json.dumps(payload).encode()
        self.headers = headers or {}

    def read(self, *args):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _ok(score=5):
    return _Response({"data": {"abuseConfidenceScore": score, "totalReports": 1, "countryCode": "US", "usageType": "ISP"}})


@pytest.fixture
def api_key(monkeypatch):
    monkeypatch.setattr(config, "ABUSEIPDB_API_KEY", "test-key")
    monkeypatch.setattr(config, "ABUSEIPDB_MIN_CONFIDENCE", 70)


def test_429_honours_retry_after_and_stops_lookups(monkeypatch, db_path, api_key):
    calls = []

    def urlopen(request, timeout=10, context=None):
        calls.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {"Retry-After": "600"}, None)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    with models.get_conn(db_path) as conn:
        first = threat_intel.check_ip(conn, "8.8.8.8")
        second = threat_intel.check_ip(conn, "8.8.4.4")
        status = threat_intel.quota_status(conn)
    assert len(calls) == 1  # the second IP never reached the network
    assert first.checked is False and first.state == "unchecked" and "429" in first.detail
    assert second.checked is False and "slow down" in second.detail
    blocked = datetime.fromisoformat(status["blocked_until"])
    assert timedelta(minutes=9) < blocked - datetime.now(timezone.utc) <= timedelta(minutes=10)


def test_timeout_is_negative_cached_for_fifteen_minutes(monkeypatch, db_path, api_key):
    calls = []

    def urlopen(request, timeout=10, context=None):
        calls.append(1)
        raise TimeoutError("timed out")

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    with models.get_conn(db_path) as conn:
        first = threat_intel.check_ip(conn, "5.6.7.8")
        second = threat_intel.check_ip(conn, "5.6.7.8")
        row = conn.execute("SELECT expires_at, updated_at FROM threat_cache").fetchone()
    assert len(calls) == 1
    assert first.checked is False and second.checked is False
    ttl = datetime.fromisoformat(row["expires_at"]) - datetime.fromisoformat(row["updated_at"])
    assert timedelta(minutes=14) <= ttl <= timedelta(minutes=16)


def test_clean_results_cached_24h_and_marked_checked(monkeypatch, db_path, api_key):
    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout=10, context=None: _ok(3))
    with models.get_conn(db_path) as conn:
        result = threat_intel.check_ip(conn, "8.8.8.8")
        row = conn.execute("SELECT expires_at, updated_at FROM threat_cache").fetchone()
    assert result.checked is True and result.state == "checked" and not result.malicious
    ttl = datetime.fromisoformat(row["expires_at"]) - datetime.fromisoformat(row["updated_at"])
    assert timedelta(hours=23, minutes=59) <= ttl <= timedelta(hours=24, minutes=1)


def test_daily_quota_stops_near_900_and_resets_next_day(monkeypatch, db_path, api_key):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("quota is spent"))
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"abuseipdb_quota_day": today, "abuseipdb_quota_used": str(threat_intel.DAILY_LIMIT)})
        spent = threat_intel.check_ip(conn, "8.8.8.8")
        status = threat_intel.quota_status(conn)
        assert spent.checked is False and "budget" in spent.detail
        assert status["remaining"] == 0 and status["limit"] == 1000
        # Yesterday's count no longer applies.
        models.set_settings(conn, {"abuseipdb_quota_day": "2000-01-01"})
        assert threat_intel.quota_status(conn)["used"] == 0


def test_each_lookup_counts_against_the_quota(monkeypatch, db_path, api_key):
    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout=10, context=None: _ok())
    with models.get_conn(db_path) as conn:
        threat_intel.check_ip(conn, "8.8.8.8")
        threat_intel.check_ip(conn, "8.8.4.4")
        threat_intel.check_ip(conn, "8.8.8.8")  # cached
        assert threat_intel.quota_status(conn)["used"] == 2


def test_check_ip_consults_feed_indicators_from_any_source(monkeypatch, db_path):
    monkeypatch.setattr(config, "ABUSEIPDB_API_KEY", "")
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("no network needed"))
    with models.get_conn(db_path) as conn:
        threat_intel.cache_feed_indicators(conn, {"45.33.32.156"}, indicator_type="ip", source="feodo-tracker")
        hit = threat_intel.check_ip(conn, "45.33.32.156")
    assert hit.malicious and hit.source == "feodo-tracker" and hit.checked


def test_prefetch_runs_network_outside_any_db_lock(monkeypatch, patched_db, api_key):
    calls = []

    def urlopen(request, timeout=10, context=None):
        calls.append(request.full_url)
        probe = sqlite3.connect(patched_db, timeout=0.2)
        try:
            probe.execute("BEGIN IMMEDIATE")  # raises if a writer lock is held
            probe.rollback()
        finally:
            probe.close()
        return _ok(1)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monitor = PassiveTrafficMonitor()
    monitor._flows[("192.168.1.5", "8.8.8.8")][0] = 100
    monitor._flows[("192.168.1.5", "8.8.4.4")][0] = 100
    monitor._flush()
    assert len(calls) == 2
    monitor._flows[("192.168.1.5", "8.8.8.8")][0] = 100
    monitor._flush()
    assert len(calls) == 2  # answered from the cache
    with models.get_conn(patched_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0] == 3


def test_prefetch_stops_after_a_429(monkeypatch, patched_db, api_key):
    calls = []

    def urlopen(request, timeout=10, context=None):
        calls.append(1)
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monitor = PassiveTrafficMonitor()
    for ip in ("8.8.8.8", "8.8.4.4", "1.1.1.1"):
        monitor._flows[("192.168.1.5", ip)][0] = 10
    monitor._flush()
    assert len(calls) == 1


# --- INT-09: deauth -------------------------------------------------------------------


def test_deauth_below_sustained_threshold_raises_nothing(patched_db):
    monitor = PassiveTrafficMonitor()
    monitor._deauths["aa:bb:cc:dd:ee:ff"] = DEAUTH_FRAME_THRESHOLD - 1
    monitor._flush()
    with models.get_conn(patched_db) as conn:
        assert models.list_alerts(conn) == []


def test_sustained_deauth_is_a_network_level_warning_with_hedged_text(patched_db):
    with models.get_conn(patched_db) as conn:
        router = models.upsert_device(conn, mac="aa:bb:cc:dd:ee:ff", ip="192.168.1.1", hostname="Router", vendor="X")
    monitor = PassiveTrafficMonitor()
    monitor._deauths["aa:bb:cc:dd:ee:ff"] = 45
    monitor._deauth_victims["aa:bb:cc:dd:ee:ff"] = {"ff:ff:ff:ff:ff:ff"}
    monitor._flush()
    monitor._deauths["aa:bb:cc:dd:ee:ff"] = 45
    monitor._flush()  # a later burst refreshes the same alert
    with models.get_conn(patched_db) as conn:
        alerts = models.list_alerts(conn)
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert["device_id"] is None and alert["device_id"] != router
    assert alert["severity"] == "warning"
    assert "Flipper" not in alert["description"]
    assert "ordinary roaming" in alert["description"] and "many devices" in alert["description"]
    assert alert["occurrence_count"] == 2


# --- INT-10: alert dedupe ---------------------------------------------------------------


def test_alert_dedupe_refreshes_instead_of_restacking_regardless_of_age(db_path):
    with models.get_conn(db_path) as conn:
        device_id = _device(conn)
        first = models.create_alert_once(conn, device_id, "warning", "Blocked DNS request: a.example.com", "x")
        conn.execute("UPDATE alerts SET created_at = '2020-01-01T00:00:00+00:00', last_seen = created_at")
        again = models.create_alert_once(conn, device_id, "warning", "Blocked DNS request: b.example.org", "y")
        other_device = models.create_alert_once(conn, None, "warning", "Blocked DNS request: c.example.org", "z")
        alerts = models.list_alerts(conn)
    assert first is not None and again is None and other_device is not None
    original = next(alert for alert in alerts if alert["device_id"] == device_id)
    assert original["occurrence_count"] == 2
    assert original["last_seen"] > original["created_at"]
    assert original["alert_key"] == "blocked dns request"
    assert len(alerts) == 2


def test_resolved_alerts_do_not_block_new_ones_and_explicit_keys_win(db_path):
    with models.get_conn(db_path) as conn:
        device_id = _device(conn)
        first = models.create_alert_once(conn, device_id, "warning", "Unusual activity", "a", alert_key="k1")
        models.resolve_alert(conn, first)
        second = models.create_alert_once(conn, device_id, "warning", "Unusual activity", "b", alert_key="k1")
        third = models.create_alert_once(conn, device_id, "warning", "Unusual activity", "c", alert_key="k2")
        legacy = models.create_alert_once(conn, device_id, "warning", "Unusual activity", "d", window_minutes=5)
    assert second is not None and third is not None
    assert legacy is not None  # derived key differs from the explicit ones


def test_alerts_endpoint_limit_and_new_fields(client, db_path):
    with models.get_conn(db_path) as conn:
        for index in range(5):
            models.create_alert(conn, None, "info", f"Alert {index}", "")
    body = client.get("/alerts?limit=3").json()
    assert len(body) == 3
    assert {"alert_key", "occurrence_count", "last_seen"} <= set(body[0])
    assert body[0]["occurrence_count"] == 1
    assert len(client.get("/alerts").json()) == 5
    assert client.get("/alerts?limit=0").status_code == 422


def test_old_database_is_migrated_additively(tmp_path):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as conn:
        conn.execute(
            """CREATE TABLE alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, device_id INTEGER,
               severity TEXT NOT NULL DEFAULT 'info', title TEXT NOT NULL, description TEXT,
               is_resolved INTEGER DEFAULT 0, created_at TEXT NOT NULL)"""
        )
        conn.execute("INSERT INTO alerts (title, created_at) VALUES ('Old', '2025-01-01')")
        conn.execute(
            """CREATE TABLE device_habits (device_id INTEGER PRIMARY KEY, last_bucket TEXT,
               last_scored_at TEXT, last_score REAL, last_explanation TEXT)"""
        )
    models.init_db(path)
    with models.get_conn(path) as conn:
        old = models.list_alerts(conn)[0]
        columns = {row[1] for row in conn.execute("PRAGMA table_info(device_habits)")}
    assert old["occurrence_count"] == 1 and old["alert_key"] is None and "timezone" in columns


# --- INT-11: KEV relevance ---------------------------------------------------------------


def _kev(conn, cve, vendor, product, added, ransomware="Unknown", name=None):
    conn.execute(
        """INSERT INTO cisa_kev (cve_id, vendor_project, product, vulnerability_name, date_added,
                                 ransomware_use, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, '2026-11-01T00:00:00+00:00')""",
        (cve, vendor, product, name or f"{vendor} {product} issue", added, ransomware),
    )


def _days_ago(days):
    return (date.today() - timedelta(days=days)).isoformat()


def test_kev_samsung_tv_microsoft_laptop_netgear_router(db_path):
    with models.get_conn(db_path) as conn:
        tv = _device(conn, "AA:00:00:00:00:01", "Living room TV", "Samsung Electronics", device_type="smart_tv")
        laptop = _device(conn, "AA:00:00:00:00:02", "Work laptop", "Microsoft Corporation", device_type="computer")
        router = _device(conn, "AA:00:00:00:00:03", "Router", "NETGEAR", device_type="router")
        unknown = _device(conn, "AA:00:00:00:00:04", "Mystery", "Samsung Electronics", device_type="unknown")
        _kev(conn, "CVE-1", "Samsung", "Mobile Devices", _days_ago(100))  # phone issue: not a TV
        _kev(conn, "CVE-2", "Samsung", "Smart TV Tizen", _days_ago(100))
        _kev(conn, "CVE-3", "Samsung", "Smart TV Tizen", _days_ago(2000))  # old
        _kev(conn, "CVE-4", "Samsung", "Smart TV Tizen", _days_ago(2000), ransomware="Known")  # old but ransomware
        _kev(conn, "CVE-5", "Microsoft", "Windows", _days_ago(30), ransomware="Known")
        _kev(conn, "CVE-6", "NETGEAR", "Multiple Devices", _days_ago(300))
        _kev(conn, "CVE-7", "NETGEAR", "Multiple Devices", _days_ago(2500))
        result = vulnerabilities.check_household(conn)
    by_id = {item["device_id"]: item for item in result["devices"]}
    assert by_id[tv]["kev_count"] == 2 and by_id[tv]["total_brand_entries"] == 4
    assert {item["cve_id"] for item in by_id[tv]["recent"]} == {"CVE-2", "CVE-4"}
    assert by_id[tv]["advice"].startswith("2 recent actively-exploited TV or streaming-device issues from Samsung")
    assert by_id[tv]["action"] == "Check for firmware updates"
    for hidden in (laptop, unknown):
        assert by_id[hidden]["status"] == "nothing_relevant" and by_id[hidden]["kev_count"] == 0
        assert by_id[hidden]["recent"] == [] and by_id[hidden]["action"] is None
        assert "Nothing relevant" in by_id[hidden]["advice"]
    assert by_id[laptop]["total_brand_entries"] == 1
    assert by_id[router]["kev_count"] == 1 and by_id[router]["recent"][0]["cve_id"] == "CVE-6"
    assert "1 recent actively-exploited router issue from NETGEAR" in by_id[router]["advice"]
    assert result["devices_with_matches"] == 2
    assert result["last_updated"] == "2026-11-01T00:00:00+00:00"


def test_sample_flag_is_explicit_not_inferred_from_size(db_path):
    with models.get_conn(db_path) as conn:
        _kev(conn, "CVE-1", "NETGEAR", "Multiple Devices", _days_ago(10))
        assert vulnerabilities.catalog_meta(conn)["catalog_is_sample"] is False
        models.set_settings(conn, {vulnerabilities.SAMPLE_FLAG: "true"})
        assert vulnerabilities.catalog_meta(conn)["catalog_is_sample"] is True


class _CatalogResponse:
    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, amount=-1):
        return json.dumps(self._payload).encode()


def test_refresh_catalog_if_stale(monkeypatch, db_path):
    payload = {"vulnerabilities": [{"cveID": "CVE-2026-1", "vendorProject": "NETGEAR", "product": "Router",
                                    "vulnerabilityName": "x", "dateAdded": _days_ago(5)}]}
    calls = []

    def urlopen(request, timeout=30, context=None):
        calls.append(1)
        return _CatalogResponse(payload)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    now = datetime.now(timezone.utc)
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {vulnerabilities.SAMPLE_FLAG: "true"})
        _kev(conn, "CVE-SAMPLE", "NETGEAR", "Multiple Devices", _days_ago(10))
        assert cisa_kev.refresh_catalog_if_stale(conn, now=now) == 1  # sample => stale
        assert models.get_setting(conn, vulnerabilities.SAMPLE_FLAG) == "false"
        assert cisa_kev.refresh_catalog_if_stale(conn, now=now) is None  # now fresh
        assert len(calls) == 1
        later = now + timedelta(days=8)
        assert cisa_kev.refresh_catalog_if_stale(conn, now=later) == 1  # a week old
        assert len(calls) == 2


def test_refresh_failure_is_logged_not_raised_and_backs_off(monkeypatch, db_path):
    calls = []

    def urlopen(request, timeout=30, context=None):
        calls.append(1)
        raise urllib.error.URLError("offline")

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    now = datetime.now(timezone.utc)
    with models.get_conn(db_path) as conn:
        assert cisa_kev.refresh_catalog_if_stale(conn, now=now) is None
        assert cisa_kev.refresh_catalog_if_stale(conn, now=now + timedelta(hours=1)) is None
        assert len(calls) == 1  # backed off
        assert cisa_kev.refresh_catalog_if_stale(conn, now=now + timedelta(hours=7)) is None
        assert len(calls) == 2


# --- INT-12: trackers --------------------------------------------------------------------


@pytest.mark.parametrize(
    "domain",
    ["www.sentry.io", "sentry.io", "www.adjust.com", "adjust.com", "mixpanel.com", "www.hotjar.com",
     "branch.io", "braze.com", "amplitude.com", "optimizely.com", "www.mixpanel.com"],
)
def test_vendor_public_websites_are_not_trackers(domain):
    assert trackers.match_tracker(domain) is None


@pytest.mark.parametrize(
    "domain,company",
    [("api.mixpanel.com", "Mixpanel"), ("api-js.mixpanel.com", "Mixpanel"), ("o123.ingest.sentry.io", "Sentry"),
     ("app.adjust.com", "Adjust"), ("api2.amplitude.com", "Amplitude"), ("script.hotjar.com", "Hotjar")],
)
def test_exact_collection_hosts_still_match(domain, company):
    assert trackers.match_tracker(domain)[0] == company


def test_functional_app_hosts_are_not_tracking():
    assert trackers.match_tracker("graph.facebook.com") is None
    assert trackers.match_tracker("ichnaea.netflix.com") is None
    assert trackers.match_app_host("graph.facebook.com") == ("Meta", trackers.NEEDED_FOR_APP)
    assert trackers.match_tracker("pixel.facebook.com") is not None


def test_privacy_report_counts_other_blocked_ad_domains(db_path):
    with models.get_conn(db_path) as conn:
        device_id = _device(conn)
        for _ in range(3):
            models.log_traffic(conn, device_id=device_id, domain="ads.unlisted-network.example",
                               was_blocked=True, block_category="ads_trackers")
        models.log_traffic(conn, device_id=device_id, domain="old.unlisted.example", was_blocked=True)  # legacy row
        models.log_traffic(conn, device_id=device_id, domain="bedtime.example", was_blocked=True, block_category="policy")
        for _ in range(2):
            models.log_traffic(conn, device_id=device_id, domain="graph.facebook.com")
        models.log_traffic(conn, device_id=device_id, domain="api.mixpanel.com")
        report = trackers.build_privacy_report(conn, 24)
        single = trackers.build_device_privacy(conn, models.get_device(conn, device_id), 24)
    assert report["totals"]["other_blocked_requests"] == 4
    assert report["totals"]["other_blocked_domains"] == 2
    assert report["totals"]["needed_for_app_requests"] == 2
    assert report["totals"]["tracker_requests"] == 1
    assert single["other_blocked_requests"] == 4 and single["other_blocked_domains"] == 2
    assert {"dns_queries", "tracker_requests", "blocked_requests", "companies"} <= set(single)


# --- INT-18: bedtime across DST ------------------------------------------------------------


def test_next_change_in_spring_forward_gap_moves_forward():
    now = datetime(2026, 3, 7, 23, 0, tzinfo=LA)  # evening before the change; window 02:30-07:00 is closed
    change = bedtime.next_change(time(2, 30), time(7, 0), now)
    assert change.date() == date(2026, 3, 8)
    assert (change.hour, change.minute) == (3, 30)  # 02:30 never happens on 2026-03-08
    assert change.utcoffset() == timedelta(hours=-7)
    assert change.astimezone(timezone.utc).replace(tzinfo=None) == datetime(2026, 3, 8, 10, 30)


def test_next_change_on_dst_days_for_ordinary_times():
    spring = bedtime.next_change(time(21, 0), time(7, 0), datetime(2026, 3, 8, 12, 0, tzinfo=LA))
    assert spring == datetime(2026, 3, 8, 21, 0, tzinfo=LA) and spring.utcoffset() == timedelta(hours=-7)
    # Offline at 22:00 on 2026-03-07 until 07:00: the morning is after the change.
    morning = bedtime.next_change(time(21, 0), time(7, 0), datetime(2026, 3, 7, 23, 0, tzinfo=LA))
    assert morning.date() == date(2026, 3, 8) and morning.hour == 7 and morning.utcoffset() == timedelta(hours=-7)
    fall = bedtime.next_change(time(21, 0), time(7, 0), datetime(2026, 10, 31, 23, 0, tzinfo=LA))
    assert fall.date() == date(2026, 11, 1) and fall.hour == 7 and fall.utcoffset() == timedelta(hours=-8)


def test_next_change_in_fall_back_overlap_uses_first_occurrence():
    now = datetime(2026, 10, 31, 23, 0, tzinfo=LA)
    change = bedtime.next_change(time(1, 30), time(7, 0), now)  # window closed at 23:00; opens at 01:30
    assert change.date() == date(2026, 11, 1) and (change.hour, change.minute) == (1, 30)
    assert change.utcoffset() == timedelta(hours=-7) and change.fold == 0
    # And the same wall time on the next evening is a plain PST time.
    after = bedtime.next_change(time(1, 30), time(7, 0), datetime(2026, 11, 1, 8, 0, tzinfo=LA))
    assert after.date() == date(2026, 11, 2) and after.utcoffset() == timedelta(hours=-8)


def test_device_bedtime_uses_dst_safe_change_time():
    policy = {"internet_enabled": True, "block_start": "02:30", "block_end": "07:00"}
    entry = bedtime.device_bedtime(policy, {"id": 1, "hostname": "tablet"}, datetime(2026, 3, 7, 23, 0, tzinfo=LA))
    assert entry["next_change_at"].startswith("2026-03-08T03:30:00-07:00")


def test_equal_start_and_end_is_reported_not_hidden():
    policy = {"internet_enabled": True, "block_start": "21:00", "block_end": "21:00"}
    entry = bedtime.device_bedtime(policy, {"id": 1, "hostname": "tablet"}, datetime(2026, 1, 1, 12, tzinfo=LA))
    assert entry is not None
    assert entry["schedule_valid"] is False and entry["next_change_at"] is None
    assert entry["block_start"] == "21:00" and entry["block_end"] == "21:00"
    assert "same" in entry["summary"] and "same time" in entry["message"]
    assert bedtime.device_bedtime({"internet_enabled": True}, {"id": 1}, datetime(2026, 1, 1, tzinfo=LA)) is None
