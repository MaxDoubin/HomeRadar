"""Database retention, verified backups, and appliance health diagnostics."""
from __future__ import annotations

import re
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend import config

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


def cleanup_database(conn) -> dict:
    retention = get_retention(conn)
    traffic = conn.execute(
        """DELETE FROM traffic_logs
           WHERE julianday(created_at) < julianday('now', ?)""",
        (f"-{retention['traffic_days']} days",),
    ).rowcount
    alerts = conn.execute(
        """DELETE FROM alerts
           WHERE is_resolved = 1 AND julianday(created_at) < julianday('now', ?)""",
        (f"-{retention['alert_days']} days",),
    ).rowcount
    cache = conn.execute(
        "DELETE FROM threat_cache WHERE julianday(expires_at) < julianday('now')"
    ).rowcount
    health = 0
    if _table_exists(conn, "health_samples"):
        health += conn.execute(
            "DELETE FROM health_samples WHERE julianday(created_at) < julianday('now', ?)",
            (f"-{retention['health_days']} days",),
        ).rowcount
    if _table_exists(conn, "health_outages"):
        health += conn.execute(
            """DELETE FROM health_outages
               WHERE ended_at IS NOT NULL
                 AND julianday(started_at) < julianday('now', ?)""",
            (f"-{retention['alert_days']} days",),
        ).rowcount
    return {
        "traffic_removed": traffic,
        "alerts_removed": alerts,
        "cache_removed": cache,
        "health_removed": health,
    }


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
