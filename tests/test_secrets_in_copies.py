"""Passwords and tokens stay in the live database: not in backups, exports or old copies."""
from __future__ import annotations

import io
import os
import sqlite3
import stat
import sys
import zipfile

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
    older = tmp_path / "homeradar-20260101T000000Z.db"
    with sqlite3.connect(db_path) as source, sqlite3.connect(older) as copy:
        source.backup(copy)
    assert maintenance.restore_backup(older, db_path)["email_password_needed"] is True
    raw = open(db_path, "rb").read()
    assert PASSWORD.encode() not in raw and token.encode() not in raw


def test_older_backups_are_scrubbed_in_place(mail_home, tmp_path):
    db_path, token = mail_home
    folder = tmp_path / "b"
    folder.mkdir()
    older = folder / "homeradar-20260101T000000Z.db"
    with sqlite3.connect(db_path) as source, sqlite3.connect(older) as copy:
        source.backup(copy)
    os.chmod(older, 0o644)
    os.utime(older, (1_760_000_000, 1_760_000_000))
    (folder / "homeradar-20260102T000000Z.db").write_bytes(b"damaged")
    assert maintenance.scrub_older_backups(folder) == 1
    assert maintenance.scrub_older_backups(folder) == 0
    raw = older.read_bytes()
    assert PASSWORD.encode() not in raw and token.encode() not in raw
    assert os.stat(older).st_mtime == 1_760_000_000  # still as old as it was
    assert maintenance.validate_backup_for_restore(older)
    assert _setting(older, "smtp_password_lost") == "true"
    if sys.platform != "win32":
        assert _mode(older) == 0o600


def test_restore_script_tells_the_owner(mail_home, tmp_path, capsys):
    import importlib.util
    from pathlib import Path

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
