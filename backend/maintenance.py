"""Database retention, verified backups, and appliance health diagnostics."""
from __future__ import annotations

import logging
import os
import re
import shutil
import sys
import time
import sqlite3
import contextlib
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend import config, features
from backend.alerts import smtp_settings
from backend.db import lifetime
from backend.db.timeutil import cutoff_iso

logger = logging.getLogger("homeradar.maintenance")

# setup.sh copies the whole database here before an upgrade. For its first day that copy
# stays complete, so that an upgrade that went wrong can be undone without pairing again.
_UPGRADE_COPIES = "pre-upgrade-*.db"
_UPGRADE_COPY_STAYS_COMPLETE = timedelta(days=1)
_SIDE_FILES = ("-wal", "-shm", "-journal")
_BACKUP_NAME = re.compile(r"^homeradar-\d{8}T\d{6}(?:\d{6})?Z\.db$")
# Written into the header of a copy made by _copy_without_secrets ("HRbk"), so that it is
# recognised later and not rewritten at every start.
_CLEAN_COPY_MARK = 0x4852626B
_SECRET_SETTING_KEYS = (
    "pairing_token",
    "pairing_code",
    "pairing_code_expires_at",
    "pairing_fail_count",
    "pairing_locked_until",
    "smtp_password",
    "history_delete_token",
)


def _drop_triggers_and_views(conn) -> None:
    """Drop what a genuine Home Radar database never holds. A prepared backup could bring a
    trigger that puts an access token its author knows back in after it was removed."""
    conn.execute("PRAGMA secure_delete = ON").fetchone()
    extras = conn.execute(
        "SELECT type, name FROM sqlite_master WHERE type IN ('trigger', 'view')"
    ).fetchall()
    for kind, name in extras:
        conn.execute('DROP {} "{}"'.format(kind.upper(), name.replace('"', '""')))
    conn.commit()


def _strip_secrets(conn) -> None:
    """Remove passwords and tokens from a copy of the database, down to the bytes.

    A mail password that was there leaves a note behind, so that a home restored from
    this copy asks for it again instead of failing to send email without a word.
    """
    conn.execute("PRAGMA journal_mode = MEMORY").fetchone()  # no side file with the old page
    conn.execute("PRAGMA secure_delete = ON").fetchone()  # zero the bytes, don't just unlink them
    conn.execute("PRAGMA foreign_keys = OFF").fetchone()
    for table, entry in features.tables().items():
        if entry.kind == "keys":
            conn.execute(f'DROP TABLE IF EXISTS "{table}"')
    conn.commit()
    if not _table_exists(conn, "settings"):
        return
    had_mail_password = conn.execute(
        "SELECT 1 FROM settings WHERE key = 'smtp_password' AND value != ''"
    ).fetchone()
    conn.executemany("DELETE FROM settings WHERE key = ?", ((key,) for key in _SECRET_SETTING_KEYS))
    if had_mail_password:
        conn.execute(
            """INSERT INTO settings (key, value, updated_at) VALUES (?, 'true', ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
            (smtp_settings.PASSWORD_LOST_KEY, datetime.now(timezone.utc).isoformat()),
        )
    conn.commit()


def _copy_without_secrets(source: sqlite3.Connection, target: Path) -> None:
    """Write a complete copy of ``source`` to ``target``, minus its passwords and tokens.

    Deleting the rows from a page-by-page copy is not enough: whenever a table grows,
    SQLite moves rows to new pages and leaves their bytes behind in the old ones, where
    any tool can read them. VACUUM INTO writes only what is in the tables today, so the
    leftovers of the live database never reach the copy.
    """
    _new_private_file(target)
    source.execute("PRAGMA secure_delete = ON").fetchone()  # the new file inherits it
    source.execute("VACUUM INTO ?", (str(target),))
    with closing(sqlite3.connect(target, timeout=30)) as copy:
        _drop_triggers_and_views(copy)  # first: a trigger could undo the next line
        _strip_secrets(copy)
        copy.execute(f"PRAGMA application_id = {_CLEAN_COPY_MARK}")
        check = copy.execute("PRAGMA quick_check").fetchone()[0]
    if check != "ok":
        raise RuntimeError(f"backup integrity check failed: {check}")


def _new_private_file(path: Path) -> None:
    """Create ``path`` empty and owner-only, before anything secret is written to it."""
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))


def create_backup(
    source_path: str = config.DB_PATH,
    backup_dir: Path = config.BACKUP_DIR,
) -> Path:
    backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = backup_dir / f"homeradar-{timestamp}.db"
    # Build the copy under a name list_backups() never matches, then publish it
    # atomically only once it has passed the integrity check.
    temp = backup_dir / f".homeradar-{timestamp}.db.partial"
    try:
        with closing(sqlite3.connect(source_path, timeout=30)) as source:
            _copy_without_secrets(source, temp)
        os.replace(temp, target)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return target


def list_backups(backup_dir: Path = config.BACKUP_DIR) -> list[dict]:
    if not backup_dir.exists():
        return []
    return [
        {
            "name": path.name,
            "size_bytes": path.stat().st_size,
            "created_at": datetime.fromtimestamp(
                path.stat().st_mtime, timezone.utc
            ).isoformat(),
        }
        for path in sorted(backup_dir.glob("homeradar-*.db"), reverse=True)
        if path.is_file() and _BACKUP_NAME.fullmatch(path.name)
    ]


def backup_path(name: str, backup_dir: Path = config.BACKUP_DIR) -> Path | None:
    """The backup with this name, or None.

    The name is only ever compared with the files that are really in the backup
    folder; it is never used to build a path, so it cannot point anywhere else.
    """
    try:
        for path in backup_dir.glob("homeradar-*.db"):
            if path.name == name and _BACKUP_NAME.fullmatch(path.name):
                # A link would hand out a file from outside the folder.
                return path if path.is_file() and not path.is_symlink() else None
    except OSError:
        return None
    return None


def _full_copies(source_path: str, backup_dir: Path) -> list[list[Path]]:
    """Copies of the whole database made before an upgrade, a restore or a schema change,
    one newest-first list for each kind. Unlike backups, these can hold everything."""
    data = Path(source_path)
    groups = (
        backup_dir.glob(_UPGRADE_COPIES),
        (data.parent / "pre-restore").glob("pre-restore-*.db"),
        data.parent.glob(f"{data.name}.pre-v*.bak"),
    )
    return [
        sorted((p for p in group if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
        for group in groups
    ]


def _remove_copy(path: Path) -> None:
    for suffix in ("", *_SIDE_FILES):
        path.with_name(path.name + suffix).unlink(missing_ok=True)


FULL_COPY_KEEP_DAYS = 30


def prune_full_copies(source_path: str = config.DB_PATH, backup_dir: Path = config.BACKUP_DIR) -> int:
    """Delete those full copies after a month, keeping the newest of each kind."""
    cutoff = time.time() - FULL_COPY_KEEP_DAYS * 86400
    old = [p for group in _full_copies(source_path, backup_dir) for p in group[1:] if p.stat().st_mtime < cutoff]
    for path in old:
        _remove_copy(path)
    return len(old)


def copies_with_history(source_path: str = config.DB_PATH, backup_dir: Path = config.BACKUP_DIR) -> list[Path]:
    """Every file next to the database that still holds the household's history."""
    return [
        *(backup_dir / item["name"] for item in list_backups(backup_dir)),
        *(p for group in _full_copies(source_path, backup_dir) for p in group),
    ]


def replace_copies(source_path: str = config.DB_PATH, backup_dir: Path = config.BACKUP_DIR) -> int:
    """Swap every older copy for one fresh backup, so deleted history is gone from all of
    them. The new backup is made first: the household is never left without one."""
    old = copies_with_history(source_path, backup_dir)
    create_backup(source_path, backup_dir)
    for path in old:
        _remove_copy(path)
    return len(old)


def prune_backups(
    backup_dir: Path = config.BACKUP_DIR,
    keep: int = config.BACKUP_RETENTION_COUNT,
) -> int:
    backups = (
        sorted(
            (
                path
                for path in backup_dir.glob("homeradar-*.db")
                if path.is_file() and _BACKUP_NAME.fullmatch(path.name)
            ),
            reverse=True,
        )
        if backup_dir.exists()
        else []
    )
    removed = 0
    for path in backups[max(1, keep):]:
        path.unlink()
        # 1.x left SQLite side files next to its backups; they go with the backup.
        for suffix in _SIDE_FILES:
            Path(f"{path}{suffix}").unlink(missing_ok=True)
        removed += 1
    return removed


RETENTION_BOUNDS = {
    "traffic_days": (1, 365),
    "alert_days": (7, 730),
    "health_days": (1, 90),
}
_RETENTION_KEYS = {
    "traffic_days": "retention_traffic_days",
    "alert_days": "retention_alert_days",
    "health_days": "retention_health_days",
}


def retention_defaults() -> dict:
    return {
        "traffic_days": config.TRAFFIC_RETENTION_DAYS,
        "alert_days": config.ALERT_RETENTION_DAYS,
        "health_days": config.HEALTH_RETENTION_DAYS,
    }


def get_retention(conn) -> dict:
    """Effective retention in days: saved settings first, then config defaults."""
    result = {}
    for name, default in retention_defaults().items():
        low, high = RETENTION_BOUNDS[name]
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (_RETENTION_KEYS[name],)
        ).fetchone()
        try:
            value = int(row[0]) if row and row[0] is not None else int(default)
        except (TypeError, ValueError):
            value = int(default)
        result[name] = max(low, min(high, value)) if row else max(1, value)
    return result


def _table_exists(conn, name: str) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        ).fetchone()
    )


def _iso_ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def prune_group_f(conn) -> dict:
    """Retention for tables that otherwise grow for the life of the appliance.

    * events older than ``EVENT_RETENTION_DAYS`` are deleted;
    * each device keeps only its newest ``TRUST_HISTORY_KEEP`` trust_scores rows;
    * resolved exposure_findings unseen for ``FINDING_RETENTION_DAYS`` are deleted;
    * unresolved ``info`` alerts older than ``INFO_ALERT_EXPIRE_DAYS`` are
      auto-resolved (the existing alert retention then deletes them later).
    """
    events = conn.execute(
        "DELETE FROM events WHERE created_at < ?",
        (_iso_ago(days=max(1, config.EVENT_RETENTION_DAYS)),),
    ).rowcount
    trust = conn.execute(
        """DELETE FROM trust_scores WHERE id IN (
               SELECT id FROM (
                   SELECT id, ROW_NUMBER() OVER (
                       PARTITION BY device_id ORDER BY created_at DESC, id DESC
                   ) AS rn FROM trust_scores
               ) WHERE rn > ?
           )""",
        (max(1, config.TRUST_HISTORY_KEEP),),
    ).rowcount
    findings = conn.execute(
        "DELETE FROM exposure_findings WHERE is_resolved = 1 AND last_seen < ?",
        (_iso_ago(days=max(1, config.FINDING_RETENTION_DAYS)),),
    ).rowcount
    expired = conn.execute(
        """UPDATE alerts SET is_resolved = 1
           WHERE is_resolved = 0 AND severity = 'info' AND created_at < ?""",
        (_iso_ago(days=max(1, config.INFO_ALERT_EXPIRE_DAYS)),),
    ).rowcount
    expired += conn.execute(
        """UPDATE alerts SET is_resolved = 1
           WHERE is_resolved = 0 AND severity = 'warning' AND created_at < ?""",
        (_iso_ago(days=max(1, config.WARNING_ALERT_EXPIRE_DAYS)),),
    ).rowcount
    # Hard cap: if unresolved non-critical alerts still exceed the cap (e.g. a
    # DGA-style flood), auto-resolve the oldest ones, notes before warnings. Critical
    # alerts are kept, and so are those about a device that still waits for approval.
    expired += conn.execute(
        """UPDATE alerts SET is_resolved = 1 WHERE id IN (
               SELECT id FROM alerts
               WHERE is_resolved = 0 AND severity != 'critical' AND NOT EXISTS (
                   SELECT 1 FROM device_quarantine q
                   WHERE q.device_id = alerts.device_id AND q.quarantined = 1)
               ORDER BY severity = 'warning' DESC, created_at DESC, id DESC LIMIT -1 OFFSET ?
           )""",
        (max(1, config.MAX_OPEN_ALERTS),),
    ).rowcount
    stats = {
        "events_removed": events,
        "trust_scores_removed": trust,
        "findings_removed": findings,
        "info_alerts_expired": expired,
    }
    if any(stats.values()):
        logger.info("Retention pass: %s", stats)
    return stats


# Retention deletes run in short transactions so DNS workers logging traffic
# (default 5 s busy timeout) are never stuck behind one huge write lock.
DELETE_BATCH_ROWS = 5000
DELETE_BATCH_PAUSE_SECONDS = 0.01
_VACUUM_PAGES_PER_STEP = 2000


def _delete_in_batches(conn, table: str, where: str, params: tuple) -> int:
    """Delete rows matching ``where`` ``DELETE_BATCH_ROWS`` at a time, committing
    after each batch. ``table``/``where`` are trusted constants, never user input."""
    total = 0
    while True:
        removed = conn.execute(
            f"DELETE FROM {table} WHERE id IN "  # noqa: S608 # nosec B608
            f"(SELECT id FROM {table} WHERE {where} LIMIT {DELETE_BATCH_ROWS})",
            params,
        ).rowcount
        conn.commit()
        total += removed
        if removed < DELETE_BATCH_ROWS:
            return total
        time.sleep(DELETE_BATCH_PAUSE_SECONDS)


def erase_deleted_data(conn) -> bool:
    """Rewrite the database file so deleted rows are really gone from the disk.

    False when it could not be done now (another task is using the database, or there is
    no room for the copy); the rows are deleted either way."""
    conn.commit()
    try:
        conn.execute("VACUUM")
        busy = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
    except sqlite3.OperationalError as exc:
        logger.warning("Deleted history could not be erased from the disk yet: %s", exc)
        return False
    return not busy


# About a month of a busy home. Without a limit, a device that asks for new names all day
# could fill the disk long before the rows are old enough to delete.
TRAFFIC_MAX_ROWS = 2_000_000


# Phones that came by once and devices that never came back. Anything the family approved,
# blocked, named or gave rules is kept for ever.
STRANGER_VISIT_DAYS = 30
STRANGER_KEEP_DAYS = 90
STRANGER_CROWD = 500


def forget_old_strangers(conn) -> int:
    """Forget devices nobody reviewed and that have been away for a long time."""
    strangers = """d.is_authorized = 0 AND d.custom_name IS NULL AND d.person_id IS NULL
        AND NOT EXISTS (SELECT 1 FROM device_policies p WHERE p.device_id = d.id)
        AND NOT EXISTS (SELECT 1 FROM device_category_overrides c WHERE c.device_id = d.id)
        AND NOT EXISTS (SELECT 1 FROM device_safesearch_overrides s WHERE s.device_id = d.id)
        AND NOT EXISTS (SELECT 1 FROM dns_allowlist w WHERE w.device_id = d.id)"""
    count = conn.execute(f"SELECT COUNT(*) FROM devices d WHERE {strangers}").fetchone()[0]  # nosec B608
    # A crowd of strangers is somebody inventing devices, so short visits go sooner.
    visit_days = 1 if count > STRANGER_CROWD else STRANGER_VISIT_DAYS
    ids = [row[0] for row in conn.execute(
        f"""SELECT d.id FROM devices d WHERE {strangers} AND (d.last_seen < ?
               OR (d.last_seen < ? AND julianday(d.last_seen) - julianday(d.first_seen) < 1.0 / 24))""",  # nosec B608
        (_iso_ago(days=STRANGER_KEEP_DAYS), _iso_ago(days=visit_days)),
    )]
    from backend.db import models

    for device_id in ids:
        models.forget_device(conn, device_id)
        conn.commit()
    return len(ids)


def _reclaim_space(conn) -> None:
    """Truncate the WAL and, only for databases created with
    auto_vacuum=INCREMENTAL, hand freed pages back to the filesystem. It never
    VACUUMs: only ``erase_deleted_data`` does, after the family deleted something."""
    conn.commit()
    if conn.execute("PRAGMA auto_vacuum").fetchone()[0] == 2:
        free = conn.execute("PRAGMA freelist_count").fetchone()[0]
        while free > 0:
            conn.execute(f"PRAGMA incremental_vacuum({_VACUUM_PAGES_PER_STEP})").fetchall()
            conn.commit()
            now_free = conn.execute("PRAGMA freelist_count").fetchone()[0]
            if now_free >= free:  # no progress; never spin
                break
            free = now_free
            time.sleep(DELETE_BATCH_PAUSE_SECONDS)
    # TRUNCATE blocks writers while it waits for readers; give up quickly
    # rather than stalling DNS logging for the connection's whole busy timeout.
    original_timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute("PRAGMA busy_timeout = 500")
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    finally:
        conn.execute(f"PRAGMA busy_timeout = {int(original_timeout)}")


HELP_HISTORY_SETTING = "help_history_cleared"


def forget_help_history(conn) -> int:
    """Remove lookups of help sites that an older version (or an older list) recorded.

    New ones are never written (see ``backend/dns/essential.py``), so this looks through
    the history once, and again only after a name joined or left the list.
    """
    from backend.db import models
    from backend.dns import essential

    if models.get_setting(conn, HELP_HISTORY_SETTING) == essential.EDITION:
        return 0
    # Overwrite what is deleted, so the names don't linger in the file's free pages.
    conn.execute("PRAGMA secure_delete = ON")
    removed = 0
    # Old rows don't say whether anything answered, so a help name with any ending goes
    # ("988lifeline.org.lan"). What the danger list stopped stays, unless it is help itself.
    for table, dangerous in (("traffic_logs", "COALESCE(threat_level, 'none') <> 'none'"), ("seen_domains", "0")):
        if not _table_exists(conn, table):
            continue
        found = [
            row[0] for row in conn.execute(
                f"SELECT DISTINCT domain FROM {table} WHERE domain IS NOT NULL"  # nosec B608
            ) if essential.tells(row[0])
        ]
        if found and table == "traffic_logs":
            lifetime.roll_up(conn)  # the totals on Home name no website, and must not shrink
        for domain in found:
            removed += conn.execute(
                f"DELETE FROM {table} WHERE domain = ? AND (? OR NOT {dangerous})",  # nosec B608
                (domain, essential.covers(domain)),
            ).rowcount
            conn.commit()
    # A blocked lookup could also raise an alert that names the site, and resolving that
    # alert put its title on the timeline.
    alerts = [
        row["id"] for row in conn.execute(
            "SELECT id, title, alert_key FROM alerts WHERE alert_key LIKE 'blocked-dns:%' "
            "OR title LIKE 'Blocked %: %'"
        ) if essential.covers((row["alert_key"] or "").rsplit(":", 1)[-1])
        or essential.covers(row["title"].rsplit(": ", 1)[-1])
    ]
    events = [
        row["id"] for row in conn.execute(
            "SELECT id, detail FROM events WHERE event_type IN ('alert_raised', 'alert_resolved') "
            "AND detail LIKE 'Blocked %: %'"
        ) if essential.covers(row["detail"].rsplit(": ", 1)[-1])
    ]
    conn.executemany("DELETE FROM alerts WHERE id = ?", [(item,) for item in alerts])
    conn.executemany("DELETE FROM events WHERE id = ?", [(item,) for item in events])
    models.set_settings(conn, {HELP_HISTORY_SETTING: essential.EDITION})
    conn.commit()
    return removed + len(alerts) + len(events)


FORGOTTEN_BEFORE_SETTING = "websites_forgotten_before"


def _forget_old_websites(conn, cutoff: str) -> int:
    """Forget the websites a device last looked up before ``cutoff``.

    ``seen_domains`` lets the habit check tell a new website from a familiar one. A name
    stays only while the lookup history still holds it, so "how long to remember which
    websites each device looked up" is true for this table as well.

    Comparing the two means reading a device's whole history, which takes seconds on a
    busy home. So it runs once a day (or at once when the family shortens the time), and
    the reading is a plain SELECT, which holds nobody up: only the short deletes at the
    end take the write lock that DNS logging needs.
    """
    if not _table_exists(conn, "seen_domains"):
        return 0
    from backend.db import models

    done = models.get_setting(conn, FORGOTTEN_BEFORE_SETTING)
    try:
        if done and datetime.fromisoformat(cutoff) - datetime.fromisoformat(done) < timedelta(days=1):
            return 0
    except (TypeError, ValueError):
        pass  # an unreadable note only means the work is done again
    removed = 0
    devices = [row[0] for row in conn.execute(
        "SELECT DISTINCT device_id FROM seen_domains WHERE first_seen < ?", (cutoff,)
    ).fetchall()]
    for device_id in devices:
        newest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM traffic_logs").fetchone()[0]
        forgotten = [row[0] for row in conn.execute(
            """SELECT domain FROM seen_domains WHERE device_id = ? AND first_seen < ?
               EXCEPT SELECT domain FROM traffic_logs WHERE device_id = ?""",
            (device_id, cutoff, device_id),
        ).fetchall()]
        for start in range(0, len(forgotten), DELETE_BATCH_ROWS):
            batch = forgotten[start:start + DELETE_BATCH_ROWS]
            # Looked up again since the reading above? Then it is still remembered.
            again = {row[0] for row in conn.execute(
                "SELECT domain FROM traffic_logs WHERE id > ? AND +device_id = ?",
                (newest, device_id),
            )}
            removed += conn.executemany(
                "DELETE FROM seen_domains WHERE device_id = ? AND domain = ?",
                [(device_id, domain) for domain in batch if domain not in again],
            ).rowcount
            conn.commit()
            time.sleep(DELETE_BATCH_PAUSE_SECONDS)
    models.set_settings(conn, {FORGOTTEN_BEFORE_SETTING: cutoff})
    conn.commit()
    return removed


def cleanup_database(conn) -> dict:
    features.before_cleanup(conn)
    retention = get_retention(conn)
    # Count rows into the lifetime totals first; only counted rows may go.
    counted = lifetime.roll_up(conn)
    traffic = _delete_in_batches(
        conn,
        "traffic_logs",
        "created_at < ? AND id <= ?",
        (cutoff_iso(days=retention["traffic_days"]), counted),
    )
    # The row limit takes rows that are not old yet; the websites in them go as well.
    forget_before = cutoff_iso(days=retention["traffic_days"])
    newest = conn.execute("SELECT MAX(id) FROM traffic_logs").fetchone()[0] or 0
    too_many = min(counted, newest - TRAFFIC_MAX_ROWS)
    if too_many > 0:
        traffic += _delete_in_batches(conn, "traffic_logs", "id <= ?", (too_many,))
        oldest = conn.execute("SELECT created_at FROM traffic_logs ORDER BY id LIMIT 1").fetchone()
        if oldest:
            forget_before = max(forget_before, oldest[0])
    _forget_old_websites(conn, forget_before)
    alerts = _delete_in_batches(
        conn,
        "alerts",
        "is_resolved = 1 AND created_at < ?",
        (cutoff_iso(days=retention["alert_days"]),),
    )
    cache = conn.execute(
        "DELETE FROM threat_cache WHERE julianday(expires_at) < julianday('now')"
    ).rowcount
    health = 0
    if _table_exists(conn, "health_samples"):
        health += conn.execute(
            "DELETE FROM health_samples WHERE created_at < ?",
            (cutoff_iso(days=retention["health_days"]),),
        ).rowcount
    if _table_exists(conn, "health_outages"):
        health += conn.execute(
            """DELETE FROM health_outages
               WHERE ended_at IS NOT NULL AND started_at < ?""",
            (cutoff_iso(days=retention["alert_days"]),),
        ).rowcount
    prune_group_f(conn)  # Group F: events / trust history / findings / stale info alerts
    forget_old_strangers(conn)
    conn.commit()
    if traffic or alerts or cache or health:
        _reclaim_space(conn)
    return {
        "traffic_removed": traffic,
        "alerts_removed": alerts,
        "cache_removed": cache,
        "health_removed": health,
    }


def sweep_stale_backup_temp_files(backup_dir: Path = config.BACKUP_DIR, max_age_seconds: int = 3600) -> int:
    """Delete abandoned ``.partial`` copies and orphaned ``-journal`` files."""
    if not backup_dir.exists():
        return 0
    removed = 0
    cutoff = datetime.now(timezone.utc).timestamp() - max_age_seconds
    for pattern in (".homeradar-*.partial", ".homeradar-*.partial-journal", "homeradar-*.db-journal"):
        for path in backup_dir.glob(pattern):
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
    return removed


_scrubbed_backups: set[str] = set()


def _may_still_undo_upgrade(path: Path) -> bool:
    try:  # setup.sh names it in local time; the file date is that of the database it copied
        made = datetime.strptime(path.name, "pre-upgrade-%Y%m%d-%H%M%S.db")  # noqa: DTZ007
    except ValueError:
        return False
    return made.astimezone() > datetime.now(timezone.utc) - _UPGRADE_COPY_STAYS_COMPLETE


def _is_clean_copy(conn) -> bool:
    if any(entry.kind == "keys" and _table_exists(conn, table) for table, entry in features.tables().items()):
        return False
    if not _table_exists(conn, "settings"):
        return True
    marks = ",".join("?" * len(_SECRET_SETTING_KEYS))
    holds_secret = conn.execute(
        f"SELECT 1 FROM settings WHERE key IN ({marks}) LIMIT 1", _SECRET_SETTING_KEYS  # nosec B608
    ).fetchone()
    return not holds_secret and conn.execute("PRAGMA application_id").fetchone()[0] == _CLEAN_COPY_MARK


def _rewrite_without_secrets(path: Path) -> bool:
    """Replace an older copy with one that holds no secret. False when it was clean."""
    temp = path.with_name(f".homeradar-{path.name}.partial")  # a name the sweep knows
    try:
        with closing(sqlite3.connect(path, timeout=30)) as conn:
            if _is_clean_copy(conn):
                return False
            _copy_without_secrets(conn, temp)
        # Closing folds a write-ahead log into its database. One that is still there would
        # be replayed into the new file and ruin it.
        log = path.with_name(path.name + "-wal")
        if log.exists() and log.stat().st_size:
            raise OSError(f"{path.name} is in use")
        for suffix in _SIDE_FILES:
            path.with_name(path.name + suffix).unlink(missing_ok=True)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return True


def scrub_older_backups(backup_dir: Path = config.BACKUP_DIR) -> int:
    """Rewrite copies that may still hold a password or token (backups made before 2.0, and
    setup.sh's copies after their first day) and make every copy private to its owner.
    Each file is looked at once per run of the program."""
    paths = [backup_dir / item["name"] for item in list_backups(backup_dir)]
    if backup_dir.exists():
        paths += sorted(backup_dir.glob(_UPGRADE_COPIES))
    changed = 0
    for path in paths:
        if str(path) in _scrubbed_backups:
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            before = path.stat()
            for part in (path, *(path.with_name(path.name + suffix) for suffix in _SIDE_FILES)):
                if part.exists():
                    _hand_over(part, None, 0o600)
            if _may_still_undo_upgrade(path):
                continue  # look again later
            if shutil.disk_usage(backup_dir).free < before.st_size:
                logger.warning("Not enough free space to take the passwords out of %s yet", path.name)
                continue
            changed += _rewrite_without_secrets(path)
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))  # its age is its date
        except (OSError, sqlite3.OperationalError) as exc:  # in use, disk full: the next pass tries again
            logger.warning("Could not check %s for passwords yet: %s", path.name, exc)
            continue
        except (sqlite3.Error, RuntimeError):
            logger.warning("Could not check a damaged backup for passwords: %s", path.name)
        _scrubbed_backups.add(str(path))
    return changed


def backup_if_due(
    source_path: str = config.DB_PATH,
    backup_dir: Path = config.BACKUP_DIR,
) -> Path | None:
    sweep_stale_backup_temp_files(backup_dir)
    prune_full_copies(source_path, backup_dir)
    scrub_older_backups(backup_dir)
    now = datetime.now(timezone.utc)
    # Ignore backups dated in the future (clock stepped backwards after boot);
    # otherwise one of them would suppress new backups until real time catches up.
    dated = [
        datetime.fromisoformat(item["created_at"])
        for item in list_backups(backup_dir)
    ]
    dated = [stamp for stamp in dated if stamp <= now + timedelta(minutes=5)]
    if dated and now - max(dated) < timedelta(hours=24):
        return None
    backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    source = Path(source_path)
    if source.exists() and shutil.disk_usage(backup_dir).free < 2 * source.stat().st_size:
        logger.warning("Skipped the daily backup: there is not enough free disk space")
        return None
    result = create_backup(source_path, backup_dir)
    prune_backups(backup_dir)
    return result


_QUICK_CHECK_TTL_SECONDS = 600
_quick_check_cache: dict[str, tuple[float, str]] = {}


def _cached_quick_check(conn) -> str:
    """Run PRAGMA quick_check at most once per ~10 minutes per database."""
    row = conn.execute("PRAGMA database_list").fetchone()
    key = str(row[2]) if row else ""
    cached = _quick_check_cache.get(key)
    now = time.monotonic()
    if cached and now - cached[0] < _QUICK_CHECK_TTL_SECONDS:
        return cached[1]
    result = conn.execute("PRAGMA quick_check").fetchone()[0]
    _quick_check_cache[key] = (now, result)
    return result


def health_report(conn) -> dict:
    database_check = _cached_quick_check(conn)
    data_path = Path(config.DB_PATH).parent
    data_path.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(data_path)
    last_seen = conn.execute("SELECT MAX(last_seen) FROM devices").fetchone()[0]
    last_blocklist = conn.execute(
        "SELECT MAX(updated_at) FROM blocklist_metadata WHERE status = 'ok'"
    ).fetchone()[0]
    warnings = []
    if database_check != "ok":
        warnings.append("database integrity check failed")
    if disk.free < 500 * 1024 * 1024:
        warnings.append("less than 500 MB disk space remains")
    if config.DNS_ENABLED and not config.BLOCKLIST_PATH.exists():
        warnings.append("DNS is enabled but no downloaded blocklist is present")
    from backend.discovery.scan_runner import scans_stalled

    if scans_stalled():
        warnings.append(
            "Home Radar has not finished looking for devices for several minutes, "
            "so new devices may be missing. Restart Home Radar."
        )
    from backend.monitor.blocklist_status import FAILED, NEVER_DOWNLOADED, blocklist_status

    blocklist_state = blocklist_status(conn)
    if (
        config.DNS_ENABLED
        and blocklist_state["state"] in (FAILED, NEVER_DOWNLOADED)
        and not any("blocklist" in warning for warning in warnings)
    ):
        warnings.append(
            "The blocklist hasn't been downloaded yet"
            if blocklist_state["state"] == NEVER_DOWNLOADED
            else "The last blocklist update failed and no blocklist is loaded"
        )
    return {
        "status": "healthy" if not warnings else "degraded",
        "database": database_check,
        "disk": {
            "free_bytes": disk.free,
            "total_bytes": disk.total,
            "free_percent": round((disk.free / disk.total) * 100, 1),
        },
        "dns": {
            "enabled": config.DNS_ENABLED,
            "listen": f"{config.DNS_HOST}:{config.DNS_PORT}",
            "upstream": conn.execute(
                "SELECT COALESCE((SELECT value FROM settings WHERE key = 'dns_upstream'), ?)",
                (",".join(config.DNS_UPSTREAMS),),
            ).fetchone()[0],
        },
        "last_device_seen": last_seen,
        "last_blocklist_update": last_blocklist,
        "blocklists": blocklist_state,
        "backup_count": len(list_backups()),
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Restore (offline, CLI-driven: see scripts/restore_backup.py)
# ---------------------------------------------------------------------------

_REQUIRED_TABLES = frozenset(
    {"devices", "events", "alerts", "traffic_logs", "trust_scores", "settings"}
)


class RestoreError(RuntimeError):
    """The candidate backup is not safe to restore."""


def _open_backup(path: Path) -> sqlite3.Connection:
    """Open a backup read-only, also from a read-only disk or USB stick.

    1.x backups are in WAL mode, which makes SQLite want to create side files next to
    them. When there is no log to replay the file is complete, so it is opened as
    immutable and nothing is written beside it.
    """
    log = _stat_or_none(Path(f"{path}-wal"))
    immutable = "" if log and log.st_size else "&immutable=1"
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro{immutable}", uri=True, timeout=30)


def validate_backup_for_restore(path: Path | str) -> dict:
    """Check that ``path`` is a complete, compatible Home Radar database.

    Opens the file read-only and verifies ``PRAGMA integrity_check``, the core
    tables, and that its ``user_version`` is not newer than this release
    understands. Raises ``RestoreError`` on any problem.
    """
    from backend.db.migrations import SCHEMA_VERSION

    candidate = Path(path)
    try:
        found = candidate.is_file()
    except OSError as exc:
        raise RestoreError(f"cannot read {candidate}: {exc.strerror or exc}") from exc
    if not found:
        raise RestoreError(f"backup file not found: {candidate}")
    try:
        with closing(_open_backup(candidate)) as conn:
            result = conn.execute("PRAGMA integrity_check").fetchall()
            if [row[0] for row in result] != ["ok"]:
                raise RestoreError(f"integrity_check failed: {result[0][0]}")
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            missing = sorted(_REQUIRED_TABLES - tables)
            if missing:
                raise RestoreError(f"backup is missing tables: {', '.join(missing)}")
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    except sqlite3.DatabaseError as exc:
        raise RestoreError(f"not a readable SQLite database: {exc}") from exc
    if version > SCHEMA_VERSION:
        raise RestoreError(
            f"backup schema version {version} is newer than this release supports ({SCHEMA_VERSION})"
        )
    return {"path": str(candidate), "tables": sorted(tables), "schema_version": version}


def restore_backup(
    backup_file: Path | str,
    db_path: str = config.DB_PATH,
    pre_restore_dir: Path | None = None,
) -> dict:
    """Replace the live database with a validated backup. The app must be stopped.

    The current database is first copied to ``pre-restore-<timestamp>.db`` so
    the operation can be undone, even when it is too damaged for SQLite to read.
    The replacement is atomic (``os.replace``) and keeps the owner and mode the
    live file had, because the service runs as its own user while a restore is
    usually typed with sudo. (scripts/restore_backup.py stops being root first when the
    folder is not root's own: in someone else's folder, links must not be followed as root.)
    Secrets a backup from an older version still holds are dropped: the household may have
    revoked them since. ``email_password_needed`` in the result says that the owner has to
    type the mail password again.
    """
    info = validate_backup_for_restore(backup_file)
    live = Path(db_path)
    pre_dir = pre_restore_dir or live.parent / "pre-restore"
    owner = _stat_or_none(live) or _stat_or_none(live.parent)
    pre_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    _hand_over(pre_dir, owner, 0o700)
    pre_copy: Path | None = None
    if live.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        pre_copy = pre_dir / f"pre-restore-{stamp}.db"
        _copy_aside(live, pre_copy)
        for path in (pre_copy, *(Path(f"{pre_copy}{suffix}") for suffix in _SIDE_FILES)):
            if path.exists():
                _hand_over(path, owner, 0o600)
    staged = live.with_name(live.name + ".restoring")
    try:
        staged.unlink(missing_ok=True)
        with closing(_open_backup(Path(backup_file))) as src:
            _copy_without_secrets(src, staged)
        with closing(sqlite3.connect(staged)) as dst:
            dst.execute("PRAGMA application_id = 0")  # a home of its own again, not a copy
            lost = dst.execute(
                "SELECT value FROM settings WHERE key = ?", (smtp_settings.PASSWORD_LOST_KEY,)
            ).fetchone()
        _hand_over(staged, owner, 0o600)
    except BaseException:
        staged.unlink(missing_ok=True)
        if pre_copy:  # nothing was replaced, so there is nothing to undo
            _remove_database(pre_copy)
        raise
    try:
        # The old side files must be gone first: SQLite would replay an old
        # write-ahead log into the restored database.
        for suffix in _SIDE_FILES:
            Path(f"{live}{suffix}").unlink(missing_ok=True)
        os.replace(staged, live)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise
    return {
        **info,
        "pre_restore_copy": str(pre_copy) if pre_copy else None,
        "restored_to": str(live),
        "email_password_needed": bool(lost and lost[0] == "true"),
    }


def _stat_or_none(path: Path) -> os.stat_result | None:
    try:
        return path.stat()
    except OSError:
        return None


def _hand_over(path: Path, owner: os.stat_result | None, mode: int) -> None:
    """Give ``path`` to ``owner`` (when we may) and make it private to them."""
    os.chmod(path, mode)
    if owner is not None and sys.platform != "win32" and os.geteuid() == 0:
        os.chown(path, owner.st_uid, owner.st_gid)


def _copy_aside(live: Path, target: Path) -> None:
    """Copy the live database, byte for byte if SQLite can no longer read it."""
    _new_private_file(target)
    try:
        try:
            with closing(sqlite3.connect(live, timeout=30)) as src, closing(
                sqlite3.connect(target, timeout=30)
            ) as dst:
                src.backup(dst)
            return
        except sqlite3.DatabaseError as exc:
            if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL:
                raise
            logger.warning("SQLite cannot read the current database; keeping an exact copy of its files")
        for suffix in ("", *_SIDE_FILES):
            source = Path(f"{live}{suffix}")
            if source.exists():
                shutil.copyfile(source, f"{target}{suffix}")
    except BaseException:  # half a copy undoes nothing, and may be what filled the disk
        _remove_database(target)
        raise


def _remove_database(path: Path) -> None:
    for suffix in ("", *_SIDE_FILES):
        Path(f"{path}{suffix}").unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Write-health probe (REL-06): /health must notice a database that cannot be written
# ---------------------------------------------------------------------------

_write_state: dict = {
    "consecutive_failures": 0,
    "last_success_at": None,
    "last_failure_at": None,
    "last_error": None,
}
# /health is open to everyone on the network, so a probe that worked is reused for a
# moment instead of writing to the disk (often an SD card) for every request.
WRITE_PROBE_SECONDS = 10.0
_last_probe: dict[str, float] = {}


def record_write_failure(exc: BaseException) -> None:
    """Callable from any writer (DNS logger, discovery) to surface failures in /health."""
    _write_state["consecutive_failures"] += 1
    _write_state["last_failure_at"] = datetime.now(timezone.utc).isoformat()
    _write_state["last_error"] = (str(exc).splitlines() or [type(exc).__name__])[0][:200]


def write_health(conn) -> dict:
    """Try a tiny heartbeat write; report whether the database is writable."""
    path = str(conn.execute("PRAGMA database_list").fetchone()[2])
    recent = path and time.monotonic() - _last_probe.get(path, float("-inf")) < WRITE_PROBE_SECONDS
    if recent and not _write_state["consecutive_failures"]:
        return {"writable": True, **_write_state}
    now = datetime.now(timezone.utc).isoformat()
    try:
        conn.execute(
            """INSERT INTO settings (key, value, updated_at) VALUES ('last_write_probe', ?, ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
            (now, now),
        )
        conn.commit()
        _write_state["consecutive_failures"] = 0
        _write_state["last_success_at"] = now
        _last_probe[path] = time.monotonic()
        writable = True
    except sqlite3.Error as exc:
        with contextlib.suppress(sqlite3.Error):
            conn.rollback()
        record_write_failure(exc)
        writable = False
    return {"writable": writable, **_write_state}
