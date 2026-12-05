"""Database retention, verified backups, and appliance health diagnostics."""
from __future__ import annotations

import re
import shutil
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend import config
from backend.db.timeutil import cutoff_iso

_BACKUP_NAME = re.compile(r"^homeradar-\d{8}T\d{6}(?:\d{6})?Z\.db$")
_SECRET_SETTING_KEYS = (
    "pairing_token",
    "pairing_code",
    "pairing_code_expires_at",
    "pairing_fail_count",
    "pairing_locked_until",
)


def create_backup(
    source_path: str = config.DB_PATH,
    backup_dir: Path = config.BACKUP_DIR,
) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = backup_dir / f"homeradar-{timestamp}.db"
    try:
        with sqlite3.connect(source_path, timeout=30) as source, sqlite3.connect(
            target, timeout=30
        ) as destination:
            source.backup(destination)
            settings_exists = destination.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'settings'"
            ).fetchone()
            if settings_exists:
                destination.executemany(
                    "DELETE FROM settings WHERE key = ?",
                    ((key,) for key in _SECRET_SETTING_KEYS),
                )
                destination.commit()
            check = destination.execute("PRAGMA quick_check").fetchone()[0]
    except Exception:
        target.unlink(missing_ok=True)
        raise
    if check != "ok":
        target.unlink(missing_ok=True)
        raise RuntimeError(f"backup integrity check failed: {check}")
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
    """Resolve a generated backup name without allowing path traversal."""
    if not _BACKUP_NAME.fullmatch(name):
        return None
    if Path(name).name != name or "/" in name or "\\" in name:
        return None
    candidate = backup_dir / name
    try:
        resolved = candidate.resolve(strict=True)
        root = backup_dir.resolve(strict=True)
    except (FileNotFoundError, OSError):
        return None
    if resolved.parent != root or not resolved.is_file():
        return None
    return resolved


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
        removed += 1
    return removed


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


def _reclaim_space(conn) -> None:
    """Truncate the WAL and, only for databases created with
    auto_vacuum=INCREMENTAL, hand freed pages back to the filesystem. Existing
    databases are never VACUUMed."""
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


def cleanup_database(conn) -> dict:
    traffic = _delete_in_batches(
        conn,
        "traffic_logs",
        "created_at < ?",
        (cutoff_iso(days=max(1, config.TRAFFIC_RETENTION_DAYS)),),
    )
    alerts = _delete_in_batches(
        conn,
        "alerts",
        "is_resolved = 1 AND created_at < ?",
        (cutoff_iso(days=max(1, config.ALERT_RETENTION_DAYS)),),
    )
    cache = conn.execute(
        "DELETE FROM threat_cache WHERE julianday(expires_at) < julianday('now')"
    ).rowcount
    if traffic or alerts or cache:
        _reclaim_space(conn)
    return {"traffic_removed": traffic, "alerts_removed": alerts, "cache_removed": cache}


def backup_if_due(
    source_path: str = config.DB_PATH,
    backup_dir: Path = config.BACKUP_DIR,
) -> Path | None:
    backups = list_backups(backup_dir)
    if backups:
        newest = datetime.fromisoformat(backups[0]["created_at"])
        if datetime.now(timezone.utc) - newest < timedelta(hours=24):
            return None
    result = create_backup(source_path, backup_dir)
    prune_backups(backup_dir)
    return result


def health_report(conn) -> dict:
    database_check = conn.execute("PRAGMA quick_check").fetchone()[0]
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
        "backup_count": len(list_backups()),
        "warnings": warnings,
    }
