"""Deleted means deleted: secrets in backups, erased history, and data that ages out."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from collections import namedtuple
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from backend import activity, config, features, maintenance, privacy
from backend.alerts import smtp_settings
from backend.db import init_db, models

TOKEN, MAIL_PASSWORD = "planted-token-value", "wrong-password"


def _ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def _raw(path) -> bytes:
    data = b""
    for suffix in ("", "-wal"):
        if os.path.exists(f"{path}{suffix}"):
            with open(f"{path}{suffix}", "rb") as file:
                data += file.read()
    return data


@pytest.fixture
def home(db_path, tmp_path, monkeypatch, patched_db):
    """A database and its folders, all in a temporary place."""
    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path / "backups")
    init_db(db_path)
    return tmp_path


def _churn_settings(db_path):
    """Rewrite the settings many times, so old copies end up in moved and freed pages."""
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"pairing_token": TOKEN, "smtp_password": MAIL_PASSWORD})
        for i in range(400):
            models.set_settings(conn, {f"filler_{i}": "x" * (i % 97) * 9})
            models.set_settings(conn, {"pairing_token": TOKEN, "smtp_password": MAIL_PASSWORD})
        conn.execute("DELETE FROM settings WHERE key LIKE 'filler_%'")


# ---- backups and restores -----------------------------------------------------------------

def test_a_backup_holds_no_token_or_mail_password_anywhere_in_the_file(home, db_path):
    _churn_settings(db_path)
    assert TOKEN.encode() in _raw(db_path)
    backup = _raw(maintenance.create_backup(db_path, home / "backups"))
    assert TOKEN.encode() not in backup and MAIL_PASSWORD.encode() not in backup


def test_a_prepared_backup_cannot_bring_its_own_token(home, db_path):
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"household_name": "Test Home"})
    backup = maintenance.create_backup(db_path, home / "backups")
    with closing(sqlite3.connect(backup)) as conn:
        conn.executescript(f"""
            INSERT INTO settings (key, value, updated_at) VALUES ('pairing_token', '{TOKEN}', 'now');
            CREATE TRIGGER back AFTER DELETE ON settings BEGIN
                INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES ('pairing_token', '{TOKEN}', 'now');
            END;
            CREATE TRIGGER "we""ird" AFTER INSERT ON events BEGIN
                INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES ('pairing_token', '{TOKEN}', 'now');
            END;
            CREATE VIEW peek AS SELECT * FROM settings;
        """)
    maintenance.restore_backup(backup, db_path)
    assert TOKEN.encode() not in _raw(db_path)
    with models.get_conn(db_path) as conn:
        activity.record_event(conn, "note", "after the restore")
        assert models.get_setting(conn, "pairing_token") is None
        assert models.get_setting(conn, "household_name") == "Test Home"
        extra = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type IN ('trigger', 'view')").fetchone()[0]
    assert extra == 0


def test_full_copies_are_kept_a_month_and_the_newest_of_each_kind_stays(home, db_path):
    backups, pre_restore = home / "backups", home / "pre-restore"
    backups.mkdir()
    pre_restore.mkdir()
    base = os.path.basename(db_path)
    ages = {
        backups / "pre-upgrade-1.db": 90, backups / "pre-upgrade-1.db-wal": 90,
        backups / "pre-upgrade-2.db": 60, backups / "pre-upgrade-3.db": 5,
        pre_restore / "pre-restore-1.db": 200,
        home / f"{base}.pre-v1.bak": 99, home / f"{base}.pre-v2.bak": 40,
    }
    for path, days in ages.items():
        path.write_bytes(b"x")
        os.utime(path, (time.time() - days * 86400,) * 2)
    assert maintenance.prune_full_copies(db_path, backups) == 3
    left = {p.name for p in ages if p.exists()}
    assert left == {"pre-upgrade-3.db", "pre-restore-1.db", f"{base}.pre-v2.bak"}


def test_no_daily_backup_when_it_would_fill_the_disk(home, db_path, monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(maintenance.shutil, "disk_usage", lambda _path: usage(100, 99, 1))
    assert maintenance.backup_if_due(db_path, home / "backups") is None
    monkeypatch.setattr(maintenance.shutil, "disk_usage", lambda _path: usage(1e12, 0, 1e12))
    assert maintenance.backup_if_due(db_path, home / "backups") is not None


# ---- deleting history ---------------------------------------------------------------------

def _visited(conn, domain, when=None, device_id=1):
    conn.execute(
        "INSERT INTO traffic_logs (device_id, domain, was_blocked, created_at) VALUES (?, ?, 0, ?)",
        (device_id, domain, when or _ago(hours=1)),
    )
    conn.execute(
        "INSERT OR IGNORE INTO seen_domains (device_id, domain, first_seen) VALUES (?, ?, ?)",
        (device_id, domain, when or _ago(hours=1)),
    )


def _delete(client, headers, scope, **extra):
    asked = client.post("/privacy/delete-history/request", json={"scope": scope}, headers=headers).json()
    body = {"scope": scope, "confirmation_token": asked["confirmation_token"], **extra}
    return asked, client.post("/privacy/delete-history", json=body, headers=headers).json()


def test_deleted_history_is_gone_from_the_disk_and_from_the_backups(home, db_path, client, auth_headers):
    with models.get_conn(db_path) as conn:
        models.upsert_device(conn, "AA:BB:CC:00:00:01", "192.168.1.5", None, None)
        for i in range(300):
            _visited(conn, f"very-private-{i}.example")
    maintenance.create_backup(db_path, home / "backups")
    full_copy = home / "backups" / "pre-upgrade-20260101-000000.db"
    full_copy.write_bytes(_raw(db_path))
    asked, done = _delete(client, auth_headers, ["traffic"], delete_backups=True)
    assert asked["will_delete"] == {
        "traffic_logs": 300, "seen_domains": 300, "habit_flagged_hours": 0, "device_habits": 0,
    }
    assert asked["older_backups"] == 2
    assert done["erased_from_disk"] is True and done["backups_deleted"] == 2
    assert b"very-private" not in _raw(db_path)
    left = list((home / "backups").iterdir())
    assert len(left) == 1 and b"very-private" not in _raw(left[0])


def test_backups_are_kept_unless_asked(home, db_path, client, auth_headers):
    kept = maintenance.create_backup(db_path, home / "backups")
    _asked, done = _delete(client, auth_headers, ["traffic"])
    assert done["backups_deleted"] == 0 and kept.exists()


def test_it_says_so_when_the_disk_could_not_be_cleaned(home, db_path, client, auth_headers, monkeypatch):
    monkeypatch.setattr(maintenance, "erase_deleted_data", lambda conn: False)
    _asked, done = _delete(client, auth_headers, ["traffic"])
    assert done["erased_from_disk"] is False


def test_erasing_gives_up_politely_while_another_task_writes(home, db_path):
    with closing(sqlite3.connect(db_path)) as other, closing(sqlite3.connect(db_path, timeout=0.1)) as conn:
        other.execute("BEGIN IMMEDIATE")
        assert maintenance.erase_deleted_data(conn) is False
        other.rollback()
        assert maintenance.erase_deleted_data(conn) is True


def test_deleting_alerts_takes_their_lines_out_of_the_timeline(home, db_path, client, auth_headers):
    with models.get_conn(db_path) as conn:
        alert = models.create_alert(conn, None, "warning", "Blocked a dangerous website: bad.example")
        models.resolve_alert(conn, alert)
        activity.record_event(conn, "new_device", "192.168.1.5")
    asked, done = _delete(client, auth_headers, ["alerts"])
    assert asked["will_delete"] == done["deleted"] == {"alerts": 1, "events": 2}
    with models.get_conn(db_path) as conn:
        assert [r[0] for r in conn.execute("SELECT event_type FROM events")] == ["new_device"]


def test_removing_a_person_does_not_write_their_name_down_again(home, db_path, client, auth_headers):
    person = client.post("/people", json={"name": "Emma", "role": "kid"}, headers=auth_headers).json()
    assert client.delete(f"/people/{person['id']}", headers=auth_headers).status_code == 200
    with models.get_conn(db_path) as conn:
        text = conn.execute("SELECT detail FROM events WHERE event_type = 'person_deleted'").fetchone()[0]
    assert text == "Removed a family member"


# ---- data that ages out -------------------------------------------------------------------

def test_a_website_leaves_the_seen_list_with_the_history(home, db_path):
    with models.get_conn(db_path) as conn:
        models.upsert_device(conn, "AA:BB:CC:00:00:01", "192.168.1.5", None, None)
        _visited(conn, "old.example", _ago(days=400))
        _visited(conn, "new.example")
        maintenance.cleanup_database(conn)
        assert [r[0] for r in conn.execute("SELECT domain FROM seen_domains")] == ["new.example"]


def test_the_row_limit_takes_the_websites_along(home, db_path, monkeypatch):
    """Rows the limit removes are not old, but the seen list must not outlive them."""
    monkeypatch.setattr(maintenance, "TRAFFIC_MAX_ROWS", 2)
    with models.get_conn(db_path) as conn:
        models.upsert_device(conn, "AA:BB:CC:00:00:01", "192.168.1.5", None, None)
        for days, name in ((3, "gone.example"), (2, "kept.example"), (1, "newest.example")):
            _visited(conn, name, _ago(days=days))
        maintenance.cleanup_database(conn)
        left = {r[0] for r in conn.execute("SELECT domain FROM seen_domains")}
        assert left == {r[0] for r in conn.execute("SELECT domain FROM traffic_logs")} == {"kept.example", "newest.example"}


def test_the_history_has_a_row_limit(home, db_path, monkeypatch):
    monkeypatch.setattr(maintenance, "TRAFFIC_MAX_ROWS", 50)
    with models.get_conn(db_path) as conn:
        for i in range(120):
            conn.execute(
                "INSERT INTO traffic_logs (domain, was_blocked, created_at) VALUES (?, 0, ?)",
                (f"d{i}.example", _ago(minutes=1)),
            )
        maintenance.cleanup_database(conn)
        rows = [r[0] for r in conn.execute("SELECT domain FROM traffic_logs ORDER BY id")]
    assert len(rows) == 50 and rows[-1] == "d119.example"


def _stranger(conn, number, *, first, last, **columns):
    device_id = models.upsert_device(conn, f"02:00:00:00:{number // 256:02X}:{number % 256:02X}", None, None, None)
    values = {"first_seen": first, "last_seen": last, "is_authorized": 0, **columns}
    conn.execute(
        f"UPDATE devices SET {', '.join(f'{c} = ?' for c in values)} WHERE id = ?", (*values.values(), device_id)
    )
    return device_id


def test_only_devices_nobody_cared_about_are_forgotten(home, db_path):
    with models.get_conn(db_path) as conn:
        brief = dict(first=_ago(days=40), last=_ago(days=40))
        gone = _stranger(conn, 1, **brief)
        models.create_alert(conn, gone, "warning", "New device connected", "It was here")
        activity.record_event(conn, "new_device", "x", device_id=gone)
        _stranger(conn, 2, first=_ago(days=300), last=_ago(days=100))
        keep = {
            _stranger(conn, 3, first=_ago(days=5), last=_ago(days=5)),
            _stranger(conn, 4, first=_ago(days=300), last=_ago(days=60)),
            _stranger(conn, 5, **brief, is_authorized=1),
            _stranger(conn, 6, **brief, is_authorized=2),
            _stranger(conn, 7, **brief, custom_name="Grandma's tablet"),
        }
        ruled = _stranger(conn, 8, **brief)
        conn.execute("INSERT INTO device_policies (device_id, internet_enabled, updated_at) VALUES (?, 0, 'now')", (ruled,))
        assert maintenance.forget_old_strangers(conn) == 2
        assert {d["id"] for d in models.list_devices(conn)} == keep | {ruled}
        alert = models.list_alerts(conn)[0]
        assert alert["is_resolved"] == 1 and alert["description"] == "It was here"


def test_a_crowd_of_invented_devices_goes_after_a_day(home, db_path, monkeypatch):
    monkeypatch.setattr(maintenance, "STRANGER_CROWD", 20)
    with models.get_conn(db_path) as conn:
        for i in range(30):
            _stranger(conn, i, first=_ago(days=2), last=_ago(days=2))
        assert maintenance.forget_old_strangers(conn) == 30


def test_a_flood_of_notes_does_not_close_warnings_or_waiting_devices(home, db_path, monkeypatch):
    monkeypatch.setattr(config, "MAX_OPEN_ALERTS", 5)
    with models.get_conn(db_path) as conn:
        waiting = models.upsert_device(conn, "AA:BB:CC:00:00:01", "192.168.1.5", None, None)
        conn.execute("INSERT INTO device_quarantine (device_id, quarantined) VALUES (?, 1)", (waiting,))
        models.create_alert(conn, waiting, "info", "New device waiting for approval")
        models.create_alert(conn, None, "warning", "An older warning")
        for i in range(20):
            models.create_alert(conn, None, "info", f"Note {i}")
        maintenance.prune_group_f(conn)
        left = [a["title"] for a in models.list_alerts(conn, unresolved_only=True)]
    assert {"New device waiting for approval", "An older warning"} <= set(left) and len(left) == 6


def test_forget_this_device(home, db_path, client, auth_headers):
    with models.get_conn(db_path) as conn:
        device = models.upsert_device(conn, "AA:BB:CC:00:00:01", "192.168.1.5", "old-phone", None)
        _visited(conn, "private.example", device_id=device)
        models.create_alert(conn, device, "warning", "New device connected")
    assert client.delete(f"/devices/{device}").status_code in (401, 403)
    assert client.delete(f"/devices/{device}", headers=auth_headers).status_code == 200
    assert client.delete(f"/devices/{device}", headers=auth_headers).status_code == 404
    with models.get_conn(db_path) as conn:
        assert models.list_devices(conn) == [] and models.list_traffic(conn) == []
        assert conn.execute("SELECT COUNT(*) FROM seen_domains").fetchone()[0] == 0
        assert conn.execute("SELECT detail FROM events").fetchall()[-1][0] == "Forgot old-phone"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_forgetting_covers_every_table_about_devices(db_path):
    with models.get_conn(db_path) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        about = {t for t in tables for fk in conn.execute(f"PRAGMA foreign_key_list({t})") if fk[2] == "devices"}
    declared = {table for table, entry in features.tables().items() if entry.device == "device_id"}
    assert about == declared | {"alerts"}


# ---- /health is open to everyone ----------------------------------------------------------

def test_health_does_not_write_to_the_disk_for_every_request(home, db_path, monkeypatch):
    now = [5000.0]
    monkeypatch.setattr(maintenance.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(maintenance, "_last_probe", {})
    with models.get_conn(db_path) as conn:
        def probe():
            assert maintenance.write_health(conn)["writable"] is True
            return conn.total_changes

        first = probe()
        assert all(probe() == first for _ in range(50))
        now[0] += maintenance.WRITE_PROBE_SECONDS
        second = probe()
        assert second > first
        maintenance.record_write_failure(sqlite3.OperationalError("disk I/O error"))
        assert probe() > second  # a problem is checked again at once
        assert maintenance.write_health(conn)["consecutive_failures"] == 0


# ---- the export and the list of outside connections ---------------------------------------

def test_the_export_leaves_no_table_out(db_path):
    with models.get_conn(db_path) as conn:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
        data = privacy.export_data(conn)
    skipped = {"blocklist_metadata", "cisa_kev", "threat_cache", "schema_version", "feature_upgrades"}  # nothing about the household
    assert tables == set(privacy.export_tables()) | skipped | {"settings"}
    assert set(privacy.export_tables()) <= set(data)


def _connections(client, headers):
    answer = client.get("/privacy/connections", headers=headers).json()
    return {c["id"]: c for c in answer["connections"]}, answer


def test_email_set_up_in_the_app_is_listed(home, client, auth_headers, db_path):
    assert _connections(client, auth_headers)[0]["smtp-digest"]["enabled"] is False
    client.put("/settings/email", headers=auth_headers, json={
        "host": "mail.example", "port": 465, "tls_mode": "ssl", "password": MAIL_PASSWORD,
        "from": "radar@example.com", "to": "owner@example.com"})
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"digest_enabled": "true"})
        smtp_settings.record_use(conn)
    listed, answer = _connections(client, auth_headers)
    email = listed["smtp-digest"]
    assert email["enabled"] and email["destination"] == "mail.example:465" and email["last_used_at"]
    assert "names of new devices" in email["data_sent"]
    assert MAIL_PASSWORD not in json.dumps(answer)


def test_every_download_is_on_the_list(home, client, auth_headers, db_path, monkeypatch, tmp_path):
    from backend import main, services
    from backend.dns import blocklists as lists_mod
    from backend.dns import category_lists
    from backend.dns.blocklists import BlocklistManager
    from backend.monitor import cisa_kev

    asked = []

    def fetch(url, *_args, **_kwargs):
        asked.append(url)
        raise OSError("offline")

    monkeypatch.setattr(lists_mod, "fetch_list_text", fetch)
    monkeypatch.setattr(category_lists, "fetch_list_text", fetch)
    monkeypatch.setattr(main, "blocklists", BlocklistManager(tmp_path / "list.txt"))
    monkeypatch.setattr(services, "categories", category_lists.CategoryManager(tmp_path / "categories"))
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"protection_categories": json.dumps({"adult": True, "gambling": True})})
    monkeypatch.setattr(cisa_kev.urllib.request, "urlopen", lambda request, **_kw: fetch(request.full_url))
    monkeypatch.setattr(config, "LIST_DOWNLOADS", False)
    main._refresh_kev()
    assert main._blocklist_refresh_sync() is None and asked == []
    assert not any(c["enabled"] for c in _connections(client, auth_headers)[0].values()
                   if c["kind"] in ("blocklist_download", "vulnerability_catalog"))
    monkeypatch.setattr(config, "LIST_DOWNLOADS", True)
    main._blocklist_refresh_sync()
    main._refresh_kev()
    assert config.CISA_KEV_URL in asked
    listed = {url for c in _connections(client, auth_headers)[0].values() if c["enabled"]
              for url in c.get("destinations", [c["destination"]])}
    assert len(asked) >= 5 and set(asked) <= listed


# ---- the mail password goes only where it was typed for ------------------------------------

SAVED = {"host": "mail.example", "port": 465, "tls_mode": "ssl", "username": "u", "password": MAIL_PASSWORD,
         "from": "radar@example.com", "to": "owner@example.com"}


@pytest.fixture
def mail(client, auth_headers, monkeypatch, home):
    from backend.api import email_routes

    sent = []
    monkeypatch.setattr(email_routes, "deliver", lambda cfg, message: sent.append((cfg.host, cfg.password)))
    client.put("/settings/email", json=SAVED, headers=auth_headers)

    def test_send(**changes):
        return client.post("/settings/email/test", json=changes, headers=auth_headers).json()

    return test_send, sent


@pytest.mark.parametrize("change", [{"host": "evil.example"}, {"port": 2525}, {"tls_mode": "none"}])
def test_the_saved_password_is_not_sent_to_another_server(mail, client, auth_headers, db_path, change):
    test_send, sent = mail
    answer = test_send(**change)
    assert answer == {"ok": False, "message": "Type the email password again to use a different server."}
    # Saving first and testing afterwards must not work around it.
    assert client.put("/settings/email", json=change, headers=auth_headers).json()["password_dropped"] is True
    test_send()
    assert all(password == "" for _host, password in sent)
    with models.get_conn(db_path) as conn:
        assert smtp_settings.load(conn).password == ""


def test_a_password_from_the_environment_stays_with_its_server(client, auth_headers, db_path, monkeypatch, home):
    monkeypatch.setattr(config, "SMTP_HOST", "mail.example")
    monkeypatch.setattr(config, "SMTP_PASSWORD", MAIL_PASSWORD)
    client.put("/settings/email", json={"host": "evil.example"}, headers=auth_headers)
    with models.get_conn(db_path) as conn:
        assert smtp_settings.load(conn).password == ""


def test_ordinary_edits_keep_the_password(mail, client, auth_headers):
    test_send, sent = mail
    same = {k: v for k, v in SAVED.items() if k != "password"} | {"to": "new@example.com"}
    assert client.put("/settings/email", json=same, headers=auth_headers).json()["password_set"] is True
    assert test_send(**same)["ok"] is True and sent[-1] == ("mail.example", MAIL_PASSWORD)
    moved = {"host": "other.example", "password": "another-wrong-password"}
    assert client.put("/settings/email", json=moved, headers=auth_headers).json()["password_set"] is True
