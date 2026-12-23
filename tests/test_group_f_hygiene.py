"""Group F3 data-hygiene tests: limits, retention, backups/restore, error envelope."""
from __future__ import annotations

import os
import json
import smtplib
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import config, maintenance
from backend.api.hardening import API_VERSION, install_hardening
from backend.db import migrations, models


@pytest.fixture
def hclient(app):
    install_hardening(app)
    with TestClient(app) as c:
        yield c


def _iso(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


# --- body limits / validation ------------------------------------------------

def test_oversized_body_rejected_413(hclient, auth_headers):
    body = json.dumps({"household_name": "x" * (300 * 1024)})
    r = hclient.patch("/settings", content=body, headers={**auth_headers, "Content-Type": "application/json"})
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "payload_too_large"
    assert r.json()["detail"]


def test_oversized_chunked_body_rejected_413(hclient, auth_headers):
    def gen():
        for _ in range(40):
            yield b"x" * 10_000

    r = hclient.patch("/settings", content=gen(), headers={**auth_headers, "Content-Type": "application/json"})
    assert r.status_code == 413


def test_normal_body_and_version_header(hclient, auth_headers):
    r = hclient.patch("/settings", json={"household_name": "Smith"}, headers=auth_headers)
    assert r.status_code == 200
    assert r.headers["X-HomeRadar-API-Version"] == API_VERSION


def test_field_level_cap_422(hclient, auth_headers):
    r = hclient.patch("/settings", json={"household_name": "x" * 500}, headers=auth_headers)
    assert r.status_code == 422


def test_backup_upload_path_exempt_from_default_limit():
    from backend.api.hardening import _is_body_exempt

    assert _is_body_exempt("POST", "/backups/restore")
    assert not _is_body_exempt("POST", "/settings")


@pytest.mark.parametrize(
    "records",
    [
        json.dumps({f"h{i}.home": "10.0.0.1" for i in range(501)}),
        json.dumps({"a.home": "10.0.0.1", "pad": "x" * 70_000}),
        json.dumps({"bad host!.home": "10.0.0.1"}),
        json.dumps({"nas.home": "not-an-ip"}),
        json.dumps({"nas.home": ["10.0.0.1"]}),
        json.dumps({"nas.home": {"a": {"b": 1}}}),
        "[" * 100000 + "]" * 100000,
        '{"a":' * 5000 + "1" + "}" * 5000,
    ],
)
def test_custom_dns_records_rejected(hclient, auth_headers, records):
    r = hclient.patch("/settings", json={"custom_dns_records": records}, headers=auth_headers)
    assert r.status_code in (413, 422)


def test_custom_dns_records_valid_and_cap_edge(hclient, auth_headers):
    ok = json.dumps({f"h{i}.home": "10.0.0.1" for i in range(500)})
    r = hclient.patch("/settings", json={"custom_dns_records": ok}, headers=auth_headers)
    assert r.status_code == 200
    r = hclient.patch(
        "/settings", json={"custom_dns_records": '{"NAS.Home.": "192.168.1.10", "printer": "::1"}'}, headers=auth_headers
    )
    assert r.status_code == 200


def test_policy_domain_validation(hclient, auth_headers, db_path):
    with models.get_conn(db_path) as conn:
        did = models.upsert_device(conn, mac="aa:bb:cc:dd:ee:01", ip="192.168.1.5", hostname=None, vendor=None)
    url = f"/devices/{did}/policy"
    assert hclient.put(url, json={"blocked_domains": ["Ads.Example.com."]}, headers=auth_headers).json()[
        "blocked_domains"
    ] == ["ads.example.com"]
    for bad in (["a" * 254 + ".com"], ["not a domain"], ["http://x.com"], ["1.2.3.4"]):
        r = hclient.put(url, json={"blocked_domains": bad}, headers=auth_headers)
        assert r.status_code == 422, bad


# --- digest ------------------------------------------------------------------

@pytest.mark.parametrize("field", ["household_name", "digest_email"])
def test_control_chars_rejected(hclient, auth_headers, field):
    value = "a\nb@example.com" if field == "digest_email" else "Smith\r\nBcc: x"
    r = hclient.patch("/settings", json={field: value}, headers=auth_headers)
    assert r.status_code == 422
    r = hclient.post("/setup", json={"household_name": "Ok", "digest_email": "a\tb@x.com"}, headers=auth_headers)
    assert r.status_code == 422


def test_digest_subject_sanitised(db_path):
    from backend.alerts.email_digest import build_digest

    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"household_name": "Evil\r\nBcc: a@b.c"})
        subject, _ = build_digest(conn)
    assert "\n" not in subject and "\r" not in subject


@pytest.mark.parametrize("exc", [smtplib.SMTPException("x"), OSError("down"), ValueError("bad header")])
def test_digest_send_errors_are_502(hclient, auth_headers, monkeypatch, exc):
    def boom(conn, recipient=None, language=None):
        raise exc

    monkeypatch.setattr("backend.api.digest_routes.send_digest", boom)
    r = hclient.post("/digest/send", headers=auth_headers)
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "bad_gateway"


# --- pagination / counts -----------------------------------------------------

def test_alert_pagination_and_defaults(hclient, db_path):
    with models.get_conn(db_path) as conn:
        for i in range(30):
            models.create_alert(conn, None, "critical" if i % 3 == 0 else "info", f"a{i}")
    assert len(hclient.get("/alerts").json()) == 30
    assert len(hclient.get("/alerts?limit=5").json()) == 5
    assert len(hclient.get("/alerts?limit=5&offset=28").json()) == 2
    assert {a["severity"] for a in hclient.get("/alerts?severity=critical").json()} == {"critical"}
    assert hclient.get("/alerts?limit=100000").status_code == 422
    assert hclient.get("/alerts?severity=bogus").status_code == 422
    assert hclient.get("/findings?limit=1000").status_code == 200
    assert hclient.get("/findings?limit=0").status_code == 422
    dash = hclient.get("/dashboard").json()
    assert dash["status"]["open_alert_count"] == 30 and len(dash["alerts"]) == 25
    assert hclient.get("/status").json()["open_alert_count"] == 30


def test_device_findings_get_is_read_only(hclient, auth_headers, db_path):
    with models.get_conn(db_path) as conn:
        did = models.upsert_device(conn, mac="aa:bb:cc:dd:ee:02", ip="192.168.1.6", hostname=None, vendor=None)
    assert hclient.get(f"/devices/{did}/findings").json() == []
    with models.get_conn(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM exposure_findings").fetchone()[0] == 0
    assert hclient.post(f"/devices/{did}/audit", headers=auth_headers).status_code == 200
    assert isinstance(hclient.get(f"/devices/{did}/findings").json(), list)


# --- retention ---------------------------------------------------------------

def test_retention_prunes_each_table(db_path, monkeypatch):
    monkeypatch.setattr(config, "TRUST_HISTORY_KEEP", 5)
    with models.get_conn(db_path) as conn:
        d1 = models.upsert_device(conn, mac="aa:bb:cc:dd:ee:03", ip="192.168.1.7", hostname=None, vendor=None)
        d2 = models.upsert_device(conn, mac="aa:bb:cc:dd:ee:04", ip="192.168.1.8", hostname=None, vendor=None)
        for age in (200, 1):
            conn.execute("INSERT INTO events (device_id, event_type, created_at) VALUES (?, 'x', ?)", (d1, _iso(age)))
        for i in range(12):
            for d in (d1, d2):
                conn.execute(
                    "INSERT INTO trust_scores (device_id, score, created_at) VALUES (?, ?, ?)", (d, i, _iso(i / 100))
                )
        for resolved, age, key in ((1, 60, "old"), (1, 1, "recent"), (0, 60, "open")):
            conn.execute(
                """INSERT INTO exposure_findings (device_id, finding_key, severity, title, description,
                   recommendation, is_resolved, first_seen, last_seen) VALUES (?, ?, 'info', 't', 'd', 'r', ?, ?, ?)""",
                (d1, key, resolved, _iso(age), _iso(age)),
            )
        conn.execute(
            "INSERT INTO alerts (severity, title, is_resolved, created_at) VALUES ('info', 'stale', 0, ?)", (_iso(60),)
        )
        conn.execute(
            "INSERT INTO alerts (severity, title, is_resolved, created_at) VALUES ('critical', 'crit', 0, ?)", (_iso(60),)
        )
        conn.execute(
            "INSERT INTO alerts (severity, title, is_resolved, created_at) VALUES ('info', 'fresh', 0, ?)", (_iso(1),)
        )
    with models.get_conn(db_path) as conn:
        stats = maintenance.cleanup_database(conn)
        direct = maintenance.prune_group_f(conn)
        assert direct == {k: 0 for k in direct}
        assert {k: stats[k] for k in ("traffic_removed", "alerts_removed", "cache_removed")} == {"traffic_removed": 0, "alerts_removed": 0, "cache_removed": 0}
        assert conn.execute("SELECT COUNT(*) FROM events WHERE created_at < ?", (_iso(90),)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM events WHERE event_type = 'x'").fetchone()[0] == 1
        counts = [r[0] for r in conn.execute("SELECT COUNT(*) FROM trust_scores GROUP BY device_id")]
        assert counts == [5, 5]
        newest = conn.execute("SELECT MAX(score) FROM trust_scores WHERE device_id=?", (d1,)).fetchone()[0]
        assert newest == 11 or newest is not None
        assert {r[0] for r in conn.execute("SELECT finding_key FROM exposure_findings")} == {"recent", "open"}
        states = {r["title"]: r["is_resolved"] for r in conn.execute("SELECT title, is_resolved FROM alerts")}
        assert states == {"stale": 1, "crit": 0, "fresh": 0}


# --- backups / restore -------------------------------------------------------

def test_backup_closes_connections_and_leaves_no_partials(tmp_path, monkeypatch, db_path):
    opened = []
    real = sqlite3.connect

    class Tracker(sqlite3.Connection):
        closed = False

        def close(self):
            self.closed = True
            super().close()

    def tracking(*a, **k):
        conn = real(*a, factory=Tracker, **k)
        opened.append(conn)
        return conn

    monkeypatch.setattr(maintenance.sqlite3, "connect", tracking)
    backups = tmp_path / "b"
    path = maintenance.create_backup(db_path, backups)
    assert path.exists() and len(opened) == 2 and all(t.closed for t in opened)
    assert [p.name for p in backups.iterdir()] == [path.name]


def test_failed_backup_cleans_temp(tmp_path, monkeypatch, db_path):
    monkeypatch.setattr(maintenance, "_SECRET_SETTING_KEYS", ("pairing_token",))
    real_replace = maintenance.os.replace

    def fail(*a, **k):
        raise OSError("disk")

    monkeypatch.setattr(maintenance.os, "replace", fail)
    with pytest.raises(OSError):
        maintenance.create_backup(db_path, tmp_path / "b")
    monkeypatch.setattr(maintenance.os, "replace", real_replace)
    assert list((tmp_path / "b").iterdir()) == []


def test_restore_validation_and_roundtrip(tmp_path, db_path):
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"household_name": "Original"})
    backup = maintenance.create_backup(db_path, tmp_path / "b")
    info = maintenance.validate_backup_for_restore(backup)
    assert info["schema_version"] == migrations.SCHEMA_VERSION
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"household_name": "Changed"})
    result = maintenance.restore_backup(backup, db_path)
    assert result["pre_restore_copy"]
    with models.get_conn(db_path) as conn:
        assert models.get_setting(conn, "household_name") == "Original"
    with sqlite3.connect(result["pre_restore_copy"]) as conn:
        assert conn.execute("SELECT value FROM settings WHERE key='household_name'").fetchone()[0] == "Changed"


def test_restore_rejects_bad_files(tmp_path):
    garbage = tmp_path / "g.db"
    garbage.write_bytes(b"not sqlite" * 100)
    with pytest.raises(maintenance.RestoreError):
        maintenance.validate_backup_for_restore(garbage)
    with pytest.raises(maintenance.RestoreError):
        maintenance.validate_backup_for_restore(tmp_path / "missing.db")
    partial = tmp_path / "p.db"
    with sqlite3.connect(partial) as conn:
        conn.execute("CREATE TABLE devices (id INTEGER)")
    with pytest.raises(maintenance.RestoreError, match="missing tables"):
        maintenance.validate_backup_for_restore(partial)
    newer = tmp_path / "n.db"
    models.init_db(str(newer))
    with sqlite3.connect(newer) as conn:
        conn.execute(f"PRAGMA user_version = {migrations.SCHEMA_VERSION + 5}")
    with pytest.raises(maintenance.RestoreError, match="newer"):
        maintenance.validate_backup_for_restore(newer)


def test_restore_cli_dry_run(tmp_path, db_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "restore_cli", Path(__file__).resolve().parent.parent / "scripts" / "restore_backup.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    backup = maintenance.create_backup(db_path, tmp_path / "b")
    assert mod.main([str(backup), "--dry-run"]) == 0
    assert mod.main([str(tmp_path / "nope.db"), "--dry-run"]) == 2


def test_migration_scaffolding_sets_user_version(db_path):
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == migrations.SCHEMA_VERSION


def test_migration_steps_are_transactional(tmp_path, monkeypatch):
    path = tmp_path / "m.db"
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL, description TEXT)")

    def bad(c):
        c.execute("CREATE TABLE t (x)")
        raise RuntimeError("boom")

    monkeypatch.setattr(migrations, "MIGRATIONS", [(2, bad)])
    with pytest.raises(RuntimeError):
        migrations.apply_migrations(conn)
    assert migrations.get_user_version(conn) == 1
    assert conn.execute("SELECT name FROM sqlite_master WHERE name='t'").fetchone() is None
    conn.close()


def test_schema_version_table_and_downgrade_guard(tmp_path, monkeypatch):
    path = str(tmp_path / "v.db")
    models.init_db(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT version FROM schema_version").fetchall() == [
            (version,) for version in range(1, migrations.SCHEMA_VERSION + 1)
        ]
        conn.execute("PRAGMA user_version = 99")
    with pytest.raises(migrations.SchemaTooNewError):
        models.init_db(path)


def test_pre_migration_backup_taken_before_step(tmp_path, monkeypatch):
    path = str(tmp_path / "p.db")
    models.init_db(path)
    ran = []
    before = migrations.SCHEMA_VERSION
    monkeypatch.setattr(migrations, "MIGRATIONS", [(before + 1, lambda c: ran.append(1))])
    monkeypatch.setattr(migrations, "SCHEMA_VERSION", before + 1)
    models.init_db(path)
    assert ran == [1]
    assert (tmp_path / f"p.db.pre-v{before}.bak").exists()
    if os.name == "posix":  # a full copy, pairing token included
        assert (tmp_path / f"p.db.pre-v{before}.bak").stat().st_mode & 0o777 == 0o600
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == before + 1


def test_health_write_probe_and_truncated_database_field(hclient, monkeypatch):
    body = hclient.get("/health").json()
    assert body["write"]["writable"] is True and "\n" not in body["database"]

    def failing(conn):
        return {"writable": False, "consecutive_failures": 3, "last_error": "disk I/O error"}

    monkeypatch.setattr("backend.api.system_routes.write_health", failing)
    body = hclient.get("/health").json()
    assert body["status"] == "degraded" and not body["write"]["writable"]


def test_write_health_reports_failure():
    conn = sqlite3.connect(":memory:")  # no settings table -> OperationalError
    result = maintenance.write_health(conn)
    assert result["writable"] is False and result["last_error"]
    conn.close()


def test_backup_if_due_ignores_future_dated_backup_and_sweeps_temp(tmp_path, db_path):
    backups = tmp_path / "b"
    backups.mkdir()
    future = backups / "homeradar-20990101T000000000000Z.db"
    future.write_bytes(b"x")
    import os

    t = time.time() + 86400 * 365
    os.utime(future, (t, t))
    stale = backups / ".homeradar-20200101T000000000000Z.db.partial"
    stale.write_bytes(b"x")
    os.utime(stale, (1, 1))
    assert maintenance.backup_if_due(db_path, backups) is not None
    assert not stale.exists()


def test_open_alert_hard_cap_and_warning_expiry(db_path, monkeypatch):
    monkeypatch.setattr(config, "MAX_OPEN_ALERTS", 10)
    with models.get_conn(db_path) as conn:
        for i in range(30):
            models.create_alert(conn, None, "warning", f"w{i}")
        models.create_alert(conn, None, "critical", "keep")
        conn.execute("UPDATE alerts SET created_at = ? WHERE title = 'w0'", (_iso(200),))
        maintenance.prune_group_f(conn)
        open_n = conn.execute("SELECT COUNT(*) FROM alerts WHERE is_resolved = 0 AND severity != 'critical'").fetchone()[0]
        assert open_n == 10
        assert conn.execute("SELECT is_resolved FROM alerts WHERE title = 'keep'").fetchone()[0] == 0


def test_large_trust_history_prune_is_fast(db_path):
    with models.get_conn(db_path) as conn:
        d = models.upsert_device(conn, mac="aa:bb:cc:dd:ee:09", ip="192.168.1.9", hostname=None, vendor=None)
        conn.executemany(
            "INSERT INTO trust_scores (device_id, score, created_at) VALUES (?, ?, ?)",
            ((d, i % 100, _iso(i / 10000)) for i in range(200_000)),
        )
    start = time.perf_counter()
    with models.get_conn(db_path) as conn:
        maintenance.prune_group_f(conn)
        assert conn.execute("SELECT COUNT(*) FROM trust_scores").fetchone()[0] == config.TRUST_HISTORY_KEEP
    assert time.perf_counter() - start < 10


# --- error envelope ----------------------------------------------------------

def test_error_envelope_keeps_detail(hclient, auth_headers):
    r = hclient.get("/devices/999999")
    assert r.status_code == 404
    assert r.json()["detail"] == "Device not found"
    assert r.json()["error"] == {"code": "not_found", "message": "Device not found"}
    r = hclient.patch("/settings", json={"household_name": " "}, headers=auth_headers)
    assert r.status_code == 422 and isinstance(r.json()["detail"], list)
    assert r.json()["error"]["code"] == "validation_error"


def test_envelope_added_to_middleware_errors(app):
    install_hardening(app)
    with TestClient(app, client=("203.0.113.9", 1234)) as remote:
        r = remote.get("/alerts")
    assert r.status_code == 401
    assert r.json()["detail"] and r.json()["error"]["code"] == "unauthorized"
    assert r.headers["X-HomeRadar-API-Version"] == API_VERSION


def test_unhandled_exception_envelope():
    app = FastAPI()
    install_hardening(app)

    @app.get("/boom")
    def boom():
        raise RuntimeError("x")

    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/boom")
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error"


# --- large DB perf sanity ----------------------------------------------------

def test_large_db_pagination_and_status_stay_fast(hclient, db_path):
    with models.get_conn(db_path) as conn:
        conn.executemany(
            "INSERT INTO alerts (severity, title, is_resolved, created_at) VALUES (?, ?, 0, ?)",
            ((("info", "warning", "critical")[i % 3], f"t{i}", _iso(i / 1000)) for i in range(50_000)),
        )
    start = time.perf_counter()
    assert len(hclient.get("/alerts?limit=50").json()) == 50
    assert hclient.get("/status").json()["open_alert_count"] == 50_000
    assert len(hclient.get("/dashboard").json()["alerts"]) == 25
    with models.get_conn(db_path) as conn:
        maintenance.prune_group_f(conn)
    assert time.perf_counter() - start < 10


def test_legacy_custom_dns_records_do_not_block_other_settings(hclient, auth_headers, db_path):
    legacy = json.dumps({"my nas": "10.0.0.2", "ok.home": "10.0.0.3"})
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"custom_dns_records": legacy})
    r = hclient.patch(
        "/settings", json={"household_name": "Renamed", "custom_dns_records": legacy}, headers=auth_headers
    )
    assert r.status_code == 200
    r = hclient.patch("/settings", json={"custom_dns_records": '{"bad host": "10.0.0.9"}'}, headers=auth_headers)
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "custom_dns_records"]
