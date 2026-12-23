"""Passwords and tokens stay in the live database: not in backups, exports or old copies."""
from __future__ import annotations

import io
import os
import shlex
import shutil
import sqlite3
import stat
import subprocess
import sys
import zipfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from backend import config, maintenance, pairing, privacy
from backend.alerts import digest_scheduler, smtp_settings
from backend.db import models

PASSWORD = "correct-horse-battery"
OLD_PASSWORD = "first-try-hunter2"
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="file modes are a POSIX idea")


def _mode(path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


@pytest.fixture()
def mail_home(db_path):
    """A home with email set up, whose owner changed the password once and is paired."""
    with models.get_conn(db_path) as conn:
        for password in (OLD_PASSWORD, PASSWORD):
            smtp_settings.save(conn, {
                "host": "mail.example", "username": "ana", "from_addr": "a@example.org", "to": "b@example.org",
            }, password=password)
            conn.commit()
        models.set_settings(conn, {"digest_enabled": "true"})
        token = pairing.get_or_create_token(conn)
        privacy.issue_delete_token(conn, ["alerts"])
    return db_path, token


@pytest.fixture()
def used_home(mail_home):
    """The same home after months of use: the settings table outgrew its first page (router
    checks, home DNS names), so SQLite moved rows and left copies of the secrets behind."""
    db_path, token = mail_home
    with sqlite3.connect(db_path) as conn:  # an ordinary connection, like most of the app's
        # Debian and Ubuntu build SQLite so that it wipes what it frees; many other builds do
        # not. Leftovers are the harder case, so ask for them on every machine.
        conn.execute("PRAGMA secure_delete = OFF").fetchall()
        for n in range(1, 41):
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES (?, ?, '2026-01-04')",
                (f"{chr(97 + n % 26)}_check_{n % 13}", "router port 40001 open " * (n % 9 * 12)),
            )
            conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    raw = open(db_path, "rb").read()
    # The premise. Deleting the rows would leave the second copy where it is.
    assert raw.count(PASSWORD.encode()) > 1 and raw.count(token.encode()) > 1
    return db_path, token


def _plain_copy(db_path, target):
    """What a version before 2.0, or `cp`, makes: every byte."""
    with closing(sqlite3.connect(db_path)) as source, closing(sqlite3.connect(target)) as copy:
        source.backup(copy)
    return target


def _setting(path, key):
    with models.get_conn(str(path)) as conn:
        return models.get_setting(conn, key)


def test_backup_has_no_secret_not_even_in_its_unused_bytes(mail_home, tmp_path):
    db_path, token = mail_home
    backup = maintenance.create_backup(db_path, tmp_path / "b")
    raw = backup.read_bytes()
    for secret in (PASSWORD, OLD_PASSWORD, token):
        assert secret.encode() not in raw
    with models.get_conn(str(backup)) as conn:
        left = models.get_settings(conn)
    assert not set(left) & set(maintenance._SECRET_SETTING_KEYS)
    assert privacy.TOKEN_SETTING in maintenance._SECRET_SETTING_KEYS
    assert left["smtp_host"] == "mail.example" and left["smtp_username"] == "ana"
    # The live home keeps working.
    assert _setting(db_path, "smtp_password") == PASSWORD and _setting(db_path, "smtp_password_lost") == "false"


def test_backup_of_a_well_used_home_has_no_leftover_secret(used_home, tmp_path):
    db_path, token = used_home
    with sqlite3.connect(db_path) as conn:
        wanted = [conn.execute(f"PRAGMA {p}").fetchone() for p in ("user_version", "auto_vacuum")]
        devices = conn.execute("SELECT COUNT(*) FROM settings").fetchone()[0]
        schema = conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name").fetchall()
    backup = maintenance.create_backup(db_path, tmp_path / "b")
    raw = backup.read_bytes()
    for secret in (PASSWORD, OLD_PASSWORD, token):
        assert secret.encode() not in raw
    assert [p.name for p in backup.parent.iterdir()] == [backup.name]  # no side file either
    # Everything else is there.
    with sqlite3.connect(backup) as conn:
        assert [conn.execute(f"PRAGMA {p}").fetchone() for p in ("user_version", "auto_vacuum")] == wanted
        assert conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name").fetchall() == schema
        assert conn.execute("SELECT COUNT(*) FROM settings").fetchone()[0] > devices - 7

    # Nor does it come back with a restore, of this backup or of an older one.
    older = _plain_copy(db_path, tmp_path / "homeradar-20260101T000000Z.db")
    for source in (backup, older):
        assert maintenance.restore_backup(source, db_path)["email_password_needed"] is True
        raw = open(db_path, "rb").read()
        assert PASSWORD.encode() not in raw and token.encode() not in raw


def test_a_replaced_password_leaves_the_live_file(db_path):
    with models.get_conn(db_path) as conn:
        smtp_settings.save(conn, {"host": "mail.example"}, password=OLD_PASSWORD)
        conn.commit()
        smtp_settings.save(conn, {}, password=PASSWORD + "-and-a-longer-one")
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    raw = open(db_path, "rb").read()
    assert PASSWORD.encode() in raw and OLD_PASSWORD.encode() not in raw


def test_exports_have_no_secret(mail_home):
    db_path, token = mail_home
    with models.get_conn(db_path) as conn:
        as_json = str(privacy.export_data(conn))
        archive = zipfile.ZipFile(io.BytesIO(privacy.export_csv_zip(conn)))
    as_csv = "".join(archive.read(name).decode() for name in archive.namelist())
    for text in (as_json, as_csv):
        assert "mail.example" in text
        assert PASSWORD not in text and token not in text


@posix_only
def test_every_copy_is_private_to_its_owner(mail_home, tmp_path):
    db_path, _ = mail_home
    old = os.umask(0)
    try:
        os.chmod(db_path, 0o644)
        models.init_db(db_path)  # the next start repairs a loose mode
        assert _mode(db_path) == 0o600
        backup = maintenance.create_backup(db_path, tmp_path / "b")
        assert _mode(backup) == 0o600 and _mode(backup.parent) == 0o700
        result = maintenance.restore_backup(backup, db_path)
        assert _mode(db_path) == 0o600
        assert _mode(result["pre_restore_copy"]) == 0o600
    finally:
        os.umask(old)


def test_restored_home_asks_for_the_password_once_and_then_works(mail_home, tmp_path, client, auth_headers):
    db_path, _ = mail_home
    backup = maintenance.create_backup(db_path, tmp_path / "b")
    assert client.get("/settings/email").json()["password_needed"] is False
    result = maintenance.restore_backup(backup, db_path)
    assert result["email_password_needed"] is True

    def open_alerts():
        return [a["title"] for a in client.get("/alerts?unresolved_only=true").json()]

    for expected in (True, False):  # the second start doesn't ask again
        with models.get_conn(db_path) as conn:
            assert smtp_settings.remind_after_restore(conn) is expected
        assert open_alerts() == [smtp_settings.PASSWORD_ALERT_TITLE]
    view = client.get("/settings/email").json()
    assert view["password_needed"] is True and view["password_set"] is False and view["configured"] is False
    with models.get_conn(db_path) as conn:  # nothing is sent, and nothing fails, meanwhile
        sent = []
        assert digest_scheduler.tick(conn, send_fn=sent.append)["action"] == "skipped" and not sent
        token = pairing.get_or_create_token(conn)
    saved = client.put("/settings/email", json={"password": "new one"}, headers={"X-HomeRadar-Token": token}).json()
    assert saved["password_needed"] is False and saved["configured"] is True
    assert open_alerts() == []


@pytest.mark.parametrize("weekly", [True, False])
def test_the_app_asks_when_it_starts_and_says_only_what_is_true(mail_home, tmp_path, patched_db, monkeypatch, weekly):
    from fastapi.testclient import TestClient

    from backend import main

    db_path, _ = mail_home
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"digest_enabled": "true" if weekly else "false"})
    maintenance.restore_backup(maintenance.create_backup(db_path, tmp_path / "b"), db_path)

    async def idle():
        return

    for name in ("discovery", "trust", "blocklist", "maintenance", "kev", "digest", "health"):
        monkeypatch.setattr(main, f"_{name}_loop", idle)
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    monkeypatch.setattr(config, "TRAFFIC_MONITOR_ENABLED", False)
    for _ in range(2):  # and a restart doesn't ask twice
        with TestClient(main.app):
            pass
    with models.get_conn(db_path) as conn:
        (alert,) = models.list_alerts(conn, unresolved_only=True)
    assert alert["title"] == smtp_settings.PASSWORD_ALERT_TITLE
    assert ("weekly email is paused" in alert["description"]) is weekly


def test_no_question_when_nothing_was_lost(db_path, tmp_path, monkeypatch):
    backup = maintenance.create_backup(db_path, tmp_path / "b")
    assert maintenance.restore_backup(backup, db_path)["email_password_needed"] is False
    with models.get_conn(db_path) as conn:
        assert smtp_settings.remind_after_restore(conn) is False
        # Lost from the database, but the service gets one from its environment.
        models.set_settings(conn, {"smtp_username": "ana", smtp_settings.PASSWORD_LOST_KEY: "true"})
        monkeypatch.setattr(config, "SMTP_PASSWORD", "from-env")
        assert smtp_settings.remind_after_restore(conn) is False
        assert smtp_settings.public_view(conn)["password_needed"] is False


def test_restoring_an_older_backup_drops_the_secrets_it_still_has(mail_home, tmp_path):
    db_path, token = mail_home
    older = _plain_copy(db_path, tmp_path / "homeradar-20260101T000000Z.db")
    assert maintenance.restore_backup(older, db_path)["email_password_needed"] is True
    raw = open(db_path, "rb").read()
    assert PASSWORD.encode() not in raw and token.encode() not in raw


def test_older_backups_are_scrubbed_in_place(used_home, tmp_path, monkeypatch):
    db_path, token = used_home
    folder = tmp_path / "b"
    folder.mkdir()
    older = _plain_copy(db_path, folder / "homeradar-20260101T000000Z.db")
    os.chmod(older, 0o644)
    # Its rows were deleted before, but by a version that left the bytes in the file.
    half_clean = _plain_copy(db_path, folder / "homeradar-20260103T000000Z.db")
    with closing(sqlite3.connect(half_clean)) as conn, conn:
        conn.executemany("DELETE FROM settings WHERE key = ?", ((k,) for k in maintenance._SECRET_SETTING_KEYS))
    assert PASSWORD.encode() in half_clean.read_bytes()
    os.utime(older, (1_760_000_000, 1_760_000_000))
    (folder / "homeradar-20260102T000000Z.db").write_bytes(b"damaged")
    fresh = maintenance.create_backup(db_path, folder)

    assert maintenance.scrub_older_backups(folder) == 2  # not the fresh one
    for path in (older, half_clean, fresh):
        raw = path.read_bytes()
        assert PASSWORD.encode() not in raw and token.encode() not in raw
        assert maintenance.validate_backup_for_restore(path)
    assert os.stat(older).st_mtime == 1_760_000_000  # still as old as it was
    assert _setting(older, "smtp_password_lost") == "true"
    if sys.platform != "win32":
        assert _mode(older) == 0o600
    # The next run of the program sees that the work is done.
    assert maintenance.scrub_older_backups(folder) == 0
    monkeypatch.setattr(maintenance, "_scrubbed_backups", set())
    assert maintenance.scrub_older_backups(folder) == 0
    assert (folder / "homeradar-20260102T000000Z.db").read_bytes() == b"damaged"
    assert not list(folder.glob("*.partial")) and not list(folder.glob(".*"))


def test_a_backup_in_use_is_left_alone_and_tried_again(used_home, tmp_path):
    db_path, _ = used_home
    folder = tmp_path / "b"
    folder.mkdir()
    older = _plain_copy(db_path, folder / "homeradar-20260101T000000Z.db")
    with closing(sqlite3.connect(older)) as reader:
        reader.execute("PRAGMA journal_mode = WAL").fetchone()
        reader.execute("INSERT INTO settings (key, value, updated_at) VALUES ('note', 'being written', '')")
        reader.commit()
        before = older.read_bytes()
        assert maintenance.scrub_older_backups(folder) == 0
        assert older.read_bytes()[:16] == before[:16] and not list(folder.glob("*.partial"))
    assert maintenance.scrub_older_backups(folder) == 1
    assert _setting(older, "note") == "being written" and PASSWORD.encode() not in older.read_bytes()


def test_full_disk_postpones_the_scrubbing(used_home, tmp_path, monkeypatch):
    db_path, _ = used_home
    folder = tmp_path / "b"
    folder.mkdir()
    older = _plain_copy(db_path, folder / "homeradar-20260101T000000Z.db")
    roomy = maintenance.shutil.disk_usage(folder)
    monkeypatch.setattr(maintenance.shutil, "disk_usage", lambda _: roomy._replace(free=10))
    assert maintenance.scrub_older_backups(folder) == 0
    assert PASSWORD.encode() in older.read_bytes()
    monkeypatch.setattr(maintenance.shutil, "disk_usage", lambda _: roomy)
    assert maintenance.scrub_older_backups(folder) == 1  # tried again, not forgotten


def _setup_sh_copy(tmp_path, db_path, name):
    """Run setup.sh's own lines that copy the database, on this home."""
    script = Path(__file__).resolve().parent.parent.joinpath("scripts", "setup.sh").read_text(encoding="utf-8")
    start = script.index('if [[ -f "${data_root}/homeradar.db" ]]; then')
    part = script[start:script.index("\nfi\n", start) + 4]
    data = tmp_path / "data"
    data.mkdir()
    shutil.copy(db_path, data / "homeradar.db")
    os.chmod(data / "homeradar.db", 0o644)
    (data / "homeradar.db-wal").touch(0o644)
    quoted = {k: shlex.quote(v) for k, v in {"root": str(data), "name": name}.items()}
    prelude = (
        f"set -euo pipefail; data_root={quoted['root']}; service_user=$(id -un); service_group=$(id -gn); "
        f"date() {{ echo {quoted['name']}; }}; as_service() {{ \"$@\"; }}\n"
    )
    subprocess.run(["bash", "-c", prelude + part], check=True, capture_output=True, timeout=60)
    return data / "backups"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="setup.sh is for Linux")
def test_the_copy_before_an_upgrade_is_private_and_loses_its_secrets_after_a_day(used_home, tmp_path):
    db_path, token = used_home
    yesterday = datetime.now() - timedelta(hours=25)
    folder = _setup_sh_copy(tmp_path, db_path, yesterday.strftime("%Y%m%d-%H%M%S"))
    old, = folder.glob("pre-upgrade-*.db")
    assert _mode(folder) == 0o700
    assert [_mode(p) for p in folder.iterdir()] == [0o600, 0o600]  # the database and its log
    young = folder / f"pre-upgrade-{datetime.now() - timedelta(hours=1):%Y%m%d-%H%M%S}.db"
    shutil.copy(old, young)
    os.chmod(young, 0o644)
    os.utime(young, (1_760_000_000, 1_760_000_000))  # `cp` keeps the date of the database

    assert maintenance.scrub_older_backups(folder) == 1
    assert PASSWORD.encode() not in old.read_bytes() and token.encode() not in old.read_bytes()
    assert maintenance.validate_backup_for_restore(old)
    # A failed upgrade can still be undone completely, and only by the owner.
    assert PASSWORD.encode() in young.read_bytes() and _mode(young) == 0o600
    os.rename(young, young.with_name(f"pre-upgrade-{yesterday:%Y%m%d}-000000.db"))
    assert maintenance.scrub_older_backups(folder) == 1


def test_scrubbing_keeps_what_was_still_in_the_log_file(used_home, tmp_path):
    """`cp` of a running database takes its write-ahead log along: newer rows live there."""
    db_path, _ = used_home
    folder = tmp_path / "b"
    folder.mkdir()
    copy = folder / "pre-upgrade-20260101-120000.db"
    with models.get_conn(db_path) as conn:
        conn.execute("PRAGMA journal_mode = WAL").fetchone()
        conn.execute("PRAGMA wal_autocheckpoint = 0").fetchone()
        models.set_settings(conn, {"household_name": "Written last"})
        conn.commit()
        for suffix in ("", "-wal", "-shm"):
            shutil.copy(db_path + suffix, str(copy) + suffix)
    assert maintenance.scrub_older_backups(folder) == 1
    assert [p.name for p in folder.iterdir()] == [copy.name]
    assert _setting(copy, "household_name") == "Written last"
    assert PASSWORD.encode() not in copy.read_bytes()


def test_restore_script_tells_the_owner(mail_home, tmp_path, capsys):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "restore_cli", Path(__file__).resolve().parent.parent / "scripts" / "restore_backup.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    db_path, _ = mail_home
    backup = maintenance.create_backup(db_path, tmp_path / "b")
    assert script.main([str(backup), "--db", db_path, "--yes"]) == 0
    assert "Type it again in the dashboard" in capsys.readouterr().out


def test_connections_page_knows_email_set_up_in_settings(mail_home):
    """It only looked at the environment, and told a home that sends email that it does not."""
    with models.get_conn(mail_home[0]) as conn:
        models.set_settings(conn, {"digest_last_sent_at": "2026-01-04T18:00:00+00:00"})
        mail = next(c for c in privacy.build_connections(conn)["connections"] if c["id"] == "smtp-digest")
    assert mail["enabled"] is True and mail["destination"] == "mail.example:587"
    assert mail["last_used_at"] == "2026-01-04T18:00:00+00:00"
    assert PASSWORD not in str(mail) and "ana" not in str(mail)
