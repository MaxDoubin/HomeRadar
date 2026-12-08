"""Review follow-ups for the intelligence fixes (A5)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.db import models
from backend.monitor import anomaly_detection, threat_intel
from backend.monitor.traffic_analyzer import PassiveTrafficMonitor


def test_retry_after_parsing_never_raises():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    p = threat_intel.parse_retry_after
    assert p("120", now) == 120
    assert p("Thu, 01 Jan 2026 12:10:00 GMT", now) == 600
    assert p("Thu, 01 Jan 2026 11:00:00 GMT", now) == 1  # in the past
    assert p("9" * 6000, now) == threat_intel.MAX_RETRY_AFTER_SECONDS
    for junk in (None, "", "soon", "-5", "1e9", "Mon, 99 Foo 2026", object()):
        assert p(junk, now) >= 1


def test_alert_dedupe_escalates_severity_and_resolved_refires(db_path):
    with models.get_conn(db_path) as conn:
        key = "suspicious-connection:203.0.113.9"
        assert models.create_alert_once(conn, None, "warning", "Suspicious connection: 203.0.113.9", "a", alert_key=key)
        assert models.create_alert_once(conn, None, "critical", "Suspicious connection: 203.0.113.9", "b", alert_key=key) is None
        row = conn.execute("SELECT * FROM alerts").fetchone()
        assert row["severity"] == "critical" and row["occurrence_count"] == 2
        # a different IP is a different alert
        assert models.create_alert_once(conn, None, "warning", "Suspicious connection: 203.0.113.10",
                                        alert_key="suspicious-connection:203.0.113.10")
        models.resolve_alert(conn, row["id"])
        assert models.create_alert_once(conn, None, "warning", "Suspicious connection: 203.0.113.9", "c", alert_key=key)


def test_anomalous_hour_is_marked_sampled(db_path):
    now = datetime(2026, 10, 20, 15, 30, tzinfo=timezone.utc)
    with models.get_conn(db_path) as conn:
        conn.execute("INSERT INTO devices (mac, ip, first_seen, last_seen) VALUES ('aa', '10.0.0.2', 'x', 'x')")
        did = conn.execute("SELECT id FROM devices").fetchone()["id"]
        conn.execute(
            "INSERT INTO behavior_baselines (device_id, metric, mean, variance, samples, updated_at) "
            "VALUES (?, 'queries', 5, 10, 100, ?)",
            (did, (now - timedelta(hours=3)).isoformat()),
        )
        assert anomaly_detection.observe_metric(conn, did, "queries", 500.0, now)
        assert anomaly_detection._sampled_this_hour(conn, did, now.replace(minute=0) - timedelta(hours=1))


def test_flush_makes_no_network_call_when_prefetch_fails(patched_db, monkeypatch):
    db_path = patched_db
    monkeypatch.setattr("backend.config.ABUSEIPDB_API_KEY", "k")

    def boom(*a, **k):
        raise AssertionError("network call inside a DB connection")

    monkeypatch.setattr(threat_intel, "fetch_abuseipdb", boom)
    monkeypatch.setattr("backend.monitor.traffic_analyzer.prefetch",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("prefetch down")))
    monitor = PassiveTrafficMonitor()
    monitor._flows[("192.168.1.5", "8.8.4.4")] = [10, 20]
    monitor._flush()
    with models.get_conn(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0] == 1
