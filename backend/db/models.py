"""Thin SQLite data-access layer. No ORM by design -- Home Radar's DB is meant
to stay a single portable file a family never has to think about."""
import contextlib
import json
import logging
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from backend import config, features
from backend.db import migrations
from backend.db.blockstats import classify_block
from backend.db.not_kept import NOT_KEPT
from backend.db.timeutil import cutoff_iso
from backend.activity import record_event

logger = logging.getLogger("homeradar.db")

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

_DEVICE_COLUMNS = {
    "model": "TEXT",
    "fingerprint_confidence": "REAL DEFAULT 0",
    "services": "TEXT",
    "discovery_sources": "TEXT",
    "fingerprint": "TEXT",
    # Group A: scores
    "custom_name": "TEXT",
    "trust_factors": "TEXT",
    "trust_computed_at": "TEXT",
    "trust_status": "TEXT",
}

# -- Group E: discovery (additive columns; filled by backend/discovery/scan_runner.py)
_DEVICE_COLUMNS.update({
    "friendly_name": "TEXT",          # best discovered name (Cast/SSDP/mDNS/hostname)
    "name_source": "TEXT",            # where friendly_name came from
    "mac_randomized": "INTEGER DEFAULT 0",  # 1 = private/locally-administered MAC
    "brand": "TEXT",
    "product_family": "TEXT",
    "last_fingerprinted_at": "TEXT",  # last full (port-scanning) fingerprint pass
})

_TRAFFIC_COLUMNS = {
    "threat_level": "TEXT DEFAULT 'none'",
    "threat_reason": "TEXT",
    "query_type": "TEXT",
    "block_category": "TEXT",
}

_BLOCKLIST_COLUMNS = {
    # Group A: scores
    "last_success_at": "TEXT",
}

# Group A: scores
_ALERT_COLUMNS = {
    "alert_key": "TEXT",
    "occurrence_count": "INTEGER NOT NULL DEFAULT 1",
    "last_seen": "TEXT",
}

_HABIT_COLUMNS = {
    "timezone": "TEXT",
}

# How long a start may spend labelling old rows; the maintenance loop does the rest.
START_BACKFILL_SECONDS = 1.0

_JSON_DEVICE_FIELDS = ("open_ports", "services", "discovery_sources", "fingerprint")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db(db_path: str = config.DB_PATH) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        with contextlib.suppress(OSError):  # it holds the pairing token: owner only
            os.chmod(db_path, 0o600)
        if conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None:
            # Group F: only a brand-new file can switch auto_vacuum (it must be
            # set before the first table). Existing databases are left alone.
            conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
        conn.executescript(SCHEMA_PATH.read_text())
        existing = {
            row[1] for row in conn.execute("PRAGMA table_info(devices)").fetchall()
        }
        for column, definition in _DEVICE_COLUMNS.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE devices ADD COLUMN {column} {definition}")
        # Older releases stored everything a device announced, without a limit, and read
        # it back every few seconds. The next scan fills in the real list again.
        conn.execute("UPDATE devices SET services = '[]' WHERE length(services) > 16384")
        traffic_existing = {
            row[1] for row in conn.execute("PRAGMA table_info(traffic_logs)").fetchall()
        }
        for column, definition in _TRAFFIC_COLUMNS.items():
            if column not in traffic_existing:
                conn.execute(f"ALTER TABLE traffic_logs ADD COLUMN {column} {definition}")
        # Group F: covering index for the dashboard summary. Created here, after
        # the column upgrades, because it carries block_category (Group A's
        # threats/trackers split) which older databases only gain just above.
        cover = [row[2] for row in conn.execute("PRAGMA index_info(idx_traffic_created_cover)").fetchall()]
        if cover and "block_category" not in cover:
            conn.execute("DROP INDEX idx_traffic_created_cover")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_traffic_created_cover ON traffic_logs("
            "created_at, domain, was_blocked, device_id, bytes_sent, bytes_received, block_category)"
        )
        blocklist_existing = {
            row[1] for row in conn.execute("PRAGMA table_info(blocklist_metadata)").fetchall()
        }
        for column, definition in _BLOCKLIST_COLUMNS.items():
            if column not in blocklist_existing:
                conn.execute(f"ALTER TABLE blocklist_metadata ADD COLUMN {column} {definition}")
        for table, columns in (("alerts", _ALERT_COLUMNS), ("device_habits", _HABIT_COLUMNS)):
            have = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            for column, definition in columns.items():
                if column not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_alerts_key ON alerts(device_id, alert_key, is_resolved)"
        )
        _file_away_1x_block_notices(conn)
        # -- Group C: family (additive) ------------------------------------
        events_existing = {
            row[1] for row in conn.execute("PRAGMA table_info(events)").fetchall()
        }
        if "meta" not in events_existing:
            conn.execute("ALTER TABLE events ADD COLUMN meta TEXT")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_type_created ON events(event_type, created_at)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_trust_scores_created ON trust_scores(created_at)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_traffic_category_created "
            "ON traffic_logs(block_category, created_at)"
        )
        # -- Group C: family (people, device assignment, weekly/timed policy) --
        conn.executescript(_FAMILY_SCHEMA)
        for table, columns in (
            ("devices", _FAMILY_DEVICE_COLUMNS),
            ("device_policies", _FAMILY_POLICY_COLUMNS),
        ):
            have = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            for column, definition in columns.items():
                if column not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_devices_person ON devices(person_id)")

        from backend.dns import bypass  # decides new-install vs upgrade defaults once

        bypass.seed_defaults(conn)
        features.create_tables(conn)
        conn.commit()
        migrations.apply_migrations(conn, db_path)  # Group F: PRAGMA user_version scaffolding
        try:
            migrations.continue_backfills(conn, budget_seconds=START_BACKFILL_SECONDS)
        except sqlite3.Error:  # labels are not worth a home without its DNS filter
            logger.warning("Could not label old lookups yet; the maintenance pass tries again", exc_info=True)


def _file_away_1x_block_notices(conn) -> int:
    """Resolve the "Blocked DNS request" alerts a 1.x database arrives with.

    1.x opened a warning for every blocked ad, tracker or threat, without recording
    which it was, so an upgraded home would start with hundreds of open alerts about
    lookups that were already blocked. They stay in the history, marked resolved. Only
    1.x rows have no ``alert_key``, and setting it means one the family reopens stays open.
    """
    return conn.execute(
        """UPDATE alerts SET is_resolved = 1, alert_key = ?
           WHERE alert_key IS NULL AND is_resolved = 0 AND title LIKE 'Blocked DNS request: %'""",
        (derive_alert_key("Blocked DNS request"),),
    ).rowcount


_FAMILY_SCHEMA = """
-- Group C: family
CREATE TABLE IF NOT EXISTS people (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    emoji           TEXT,
    color           TEXT,
    role            TEXT NOT NULL DEFAULT 'kid',   -- kid | teen | adult | guest
    school_start    TEXT,                          -- Sun-Thu night bedtime start
    school_end      TEXT,
    weekend_start   TEXT,                          -- Fri-Sat night bedtime start
    weekend_end     TEXT,
    paused_until    TEXT,                          -- UTC instant; PAUSE_FOREVER = until resumed
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
-- What a person's profile blocks or allows; no row = same as the household.
CREATE TABLE IF NOT EXISTS person_category_choices (
    person_id   INTEGER NOT NULL REFERENCES people(id),
    category    TEXT NOT NULL,
    mode        TEXT NOT NULL CHECK (mode IN ('on', 'off')),
    PRIMARY KEY (person_id, category)
);
-- Which device_category_overrides rows a profile wrote (no row = the device's own choice),
-- and the device's own choice that was set aside for it. See backend/category_choices.py.
CREATE TABLE IF NOT EXISTS device_category_person (
    device_id   INTEGER NOT NULL REFERENCES devices(id),
    category    TEXT NOT NULL,
    person_id   INTEGER NOT NULL REFERENCES people(id),
    own_mode    TEXT CHECK (own_mode IN ('on', 'off')),
    PRIMARY KEY (device_id, category)
);
"""

# Additive columns for existing databases (guarded ALTER TABLE ADD COLUMN).
_FAMILY_DEVICE_COLUMNS = {"person_id": "INTEGER REFERENCES people(id)"}
_FAMILY_POLICY_COLUMNS = {
    "school_start": "TEXT",
    "school_end": "TEXT",
    "weekend_start": "TEXT",
    "weekend_end": "TEXT",
    "paused_until": "TEXT",       # UTC instant, evaluated at decision time
    "pause_source": "TEXT",       # 'device' | 'person'
    "schedule_source": "TEXT",    # 'person' when weekly fields came from a profile
}

@contextmanager
def get_conn(db_path: str = config.DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _record_address(conn, device_id: int, old: str | None, new: str | None, now: str) -> None:
    """Keep the device's address history, also when another device took its address."""
    record_event(conn, "ip_changed", f"{old or 'none'} -> {new or 'none (now used by another device)'}", device_id=device_id, created_at=now)


def _take_address(conn, mac: str, ip: str, now: str) -> None:
    """The device with ``mac`` is at ``ip`` now, so whoever held that address before has
    gone. Left in place, the old device's rules and history would follow the address."""
    for (old_id,) in conn.execute(
        "SELECT id FROM devices WHERE ip = ? AND mac != ?", (ip, mac)
    ).fetchall():
        conn.execute("UPDATE devices SET ip = NULL WHERE id = ?", (old_id,))
        _record_address(conn, old_id, ip, None, now)


def upsert_device(
    conn,
    mac: str,
    ip: str | None,
    hostname: str | None,
    vendor: str | None,
    *,
    model: str | None = None,
    device_type: str = "unknown",
    confidence: float = 0.0,
    open_ports: list[int] | None = None,
    services: list[str] | None = None,
    discovery_sources: list[str] | None = None,
    fingerprint: dict | None = None,
) -> int:
    now = _now()
    mac = mac.upper()
    if ip:
        _take_address(conn, mac, ip, now)
    row = conn.execute(
        "SELECT id, ip, device_type FROM devices WHERE mac = ?",
        (mac,),
    ).fetchone()
    ports_json = json.dumps(open_ports or [])
    services_json = json.dumps(services or [])
    sources_json = json.dumps(discovery_sources or [])
    fingerprint_json = json.dumps(fingerprint or {})
    if row is None:
        cur = conn.execute(
            """INSERT INTO devices (
                   mac, ip, hostname, vendor, model, device_type,
                   fingerprint_confidence, open_ports, services, discovery_sources,
                   fingerprint, first_seen, last_seen
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                mac, ip, hostname, vendor, model, device_type, confidence,
                ports_json, services_json, sources_json, fingerprint_json, now, now,
            ),
        )
        device_id = cur.lastrowid
        record_event(conn, "new_device", f"First seen at {ip}" if ip else "First seen",
                     device_id=device_id, created_at=now)
        from backend import quarantine  # Group C: family
        quarantine.on_new_device(conn, device_id, ip, device_type)  # Group C: family
        from backend.monitor.trust_scoring import refresh_device_trust

        refresh_device_trust(conn, device_id)
        return device_id

    device_id = row["id"]
    if (row["ip"] or None) != (ip or None):
        _record_address(conn, device_id, row["ip"], ip, now)
    if (
        device_type != "unknown"
        and row["device_type"] != device_type
        and row["device_type"] != "unknown"
    ):
        record_event(
            conn, "type_changed", f"{row['device_type']} -> {device_type}",
            device_id=device_id, created_at=now,
        )

    conn.execute(
        """UPDATE devices SET
               ip = ?,
               hostname = COALESCE(?, hostname),
               vendor = COALESCE(?, vendor),
               -- What an approved device is called must not change because of what
               -- something on the network announces.
               model = CASE WHEN is_authorized = 1 THEN COALESCE(model, ?) ELSE COALESCE(?, model) END,
               device_type = CASE WHEN ? = 'unknown' THEN device_type ELSE ? END,
               fingerprint_confidence = CASE
                   WHEN ? = 'unknown' THEN fingerprint_confidence ELSE ?
               END,
               open_ports = ?,
               services = ?,
               discovery_sources = ?,
               fingerprint = ?,
               last_seen = ?
           WHERE id = ?""",
        (
            ip, hostname, vendor, model, model, device_type, device_type,
            device_type, confidence,
            ports_json, services_json, sources_json, fingerprint_json, now, device_id,
        ),
    )
    return device_id


def _device_dict(row) -> dict:
    device = dict(row)
    for field in _JSON_DEVICE_FIELDS:
        default: dict | list = {} if field == "fingerprint" else []
        try:
            device[field] = json.loads(device.get(field) or json.dumps(default))
        except (TypeError, json.JSONDecodeError):
            device[field] = default
    return _enrich_device(device)


def identification(device: dict) -> dict:
    """How well the device is identified, as a label (never score points)."""
    confidence = float(device.get("fingerprint_confidence") or 0)
    vendor_known = bool(device.get("vendor")) and device["vendor"] not in {
        "Unknown", "Private / randomized MAC"
    }
    type_known = device.get("device_type") not in (None, "", "unknown")
    if vendor_known and type_known and confidence >= 0.75:
        label = "well identified"
    elif vendor_known or type_known:
        label = "partly identified"
    else:
        label = "unidentified"
    return {"label": label, "confidence": round(confidence, 2)}


def _enrich_device(device: dict) -> dict:
    """Add the computed Group A fields every device payload carries."""
    from backend.insights.naming import device_name_fields

    try:
        factors = json.loads(device.get("trust_factors") or "[]")
    except (TypeError, json.JSONDecodeError):
        factors = []
    device["trust"] = {
        "score": device.get("trust_score"),
        "factors": factors,
        "computed_at": device.get("trust_computed_at"),
        "status": device.get("trust_status"),
        "identification": identification(device),
        "status_action": "Review this device and tap Trust if it is yours"
        if device.get("trust_status") == "unreviewed" else None,
    }
    device.update(device_name_fields(device))
    return device


def list_devices(conn) -> list[dict]:
    rows = conn.execute("SELECT * FROM devices ORDER BY last_seen DESC").fetchall()
    return [_device_dict(row) for row in rows]


def get_device(conn, device_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
    if row is None:
        return None
    return _device_dict(row)


def inventory_summary(conn) -> dict:
    """Return counts used by dashboards without loading every device."""
    total = conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]
    by_type = {
        row["device_type"]: row["count"]
        for row in conn.execute(
            """SELECT COALESCE(device_type, 'unknown') AS device_type, COUNT(*) AS count
               FROM devices GROUP BY COALESCE(device_type, 'unknown')
               ORDER BY count DESC"""
        ).fetchall()
    }
    from backend.insights.naming import friendly_vendor

    # Grouped by the name shown, so "Amazon" and "Amazon Technologies Inc." are one maker.
    makers: dict[str, int] = {}
    for row in conn.execute("SELECT vendor, COUNT(*) AS count FROM devices GROUP BY vendor").fetchall():
        name = friendly_vendor(row["vendor"]) or "Unknown"
        makers[name] = makers.get(name, 0) + row["count"]
    by_vendor = [
        {"vendor": name, "count": count}
        for name, count in sorted(makers.items(), key=lambda item: (-item[1], item[0]))[:20]
    ]
    return {"total": total, "by_type": by_type, "top_vendors": by_vendor}


_ALERT_KEY_NOISE = re.compile(
    r"\b\d{1,3}(?:\.\d{1,3}){3}\b"  # IPv4 addresses
    r"|\b(?:[0-9a-f]{1,4}:){2,7}[0-9a-f]{1,4}\b"  # IPv6 addresses
    r"|\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b",  # domain names
    re.IGNORECASE,
)


_SEVERITY_RANK = {"info": 1, "warning": 2, "critical": 3}


def derive_alert_key(title: str) -> str:
    """A stable key for an alert title: embedded domains and IPs are removed so
    "Blocked DNS request: a.example" and "...: b.example" share one key."""
    stripped = _ALERT_KEY_NOISE.sub("", title or "")
    return re.sub(r"[\s:;,\-]+", " ", stripped).strip().lower() or (title or "").strip().lower()


def create_alert(
    conn,
    device_id: int | None,
    severity: str,
    title: str,
    description: str = "",
    *,
    alert_key: str | None = None,
) -> int:
    now = _now()
    cur = conn.execute(
        """INSERT INTO alerts (device_id, severity, title, description, created_at,
                               alert_key, occurrence_count, last_seen)
           VALUES (?, ?, ?, ?, ?, ?, 1, ?)""",
        (device_id, severity, title, description, now, alert_key or derive_alert_key(title), now),
    )
    alert_id = cur.lastrowid
    record_event(
        conn, "alert_raised", title, device_id=device_id,
        meta={"alert_id": alert_id, "severity": severity},
    )
    features.on_alert(conn, {
        "id": alert_id, "device_id": device_id, "severity": severity, "title": title,
        "description": description, "alert_key": alert_key or derive_alert_key(title), "created_at": now,
    })
    return alert_id


def create_alert_once(
    conn,
    device_id: int | None,
    severity: str,
    title: str,
    description: str = "",
    *,
    window_minutes: int = 60,
    alert_key: str | None = None,
) -> int | None:
    """Create an alert unless the same condition is already open.

    Alerts dedupe on ``(device_id, alert_key)`` among unresolved alerts however
    old they are; a repeat refreshes ``last_seen`` and ``occurrence_count`` and
    returns None. Resolved alerts never block a new one. ``window_minutes`` is
    kept for backward compatibility and no longer limits the dedupe.
    """
    key = alert_key or derive_alert_key(title)
    existing = conn.execute(
        """SELECT id, severity FROM alerts
           WHERE device_id IS ? AND is_resolved = 0
             AND (alert_key = ? OR (alert_key IS NULL AND title = ?))
           ORDER BY created_at DESC LIMIT 1""",
        (device_id, key, title),
    ).fetchone()
    if existing:
        conn.execute(
            """UPDATE alerts SET last_seen = ?, occurrence_count = COALESCE(occurrence_count, 1) + 1
               WHERE id = ?""",
            (_now(), existing["id"]),
        )
        # A repeat that is more severe than the open alert escalates it, so a
        # warning can't hide a later critical for the same condition.
        if _SEVERITY_RANK.get(severity, 0) > _SEVERITY_RANK.get(existing["severity"], 0):
            conn.execute(
                "UPDATE alerts SET severity = ?, description = ? WHERE id = ?",
                (severity, description, existing["id"]),
            )
        return None
    return create_alert(conn, device_id, severity, title, description, alert_key=key)


def list_alerts(
    conn,
    unresolved_only: bool = False,
    *,
    limit: int | None = None,
    offset: int = 0,
    severity: str | None = None,
) -> list[dict]:
    query = "SELECT * FROM alerts WHERE 1 = 1"
    params: list = []
    if unresolved_only:
        query += " AND is_resolved = 0"
    if severity:
        query += " AND severity = ?"
        params.append(severity)
    query += " ORDER BY created_at DESC, id DESC"
    if limit is not None:
        query += " LIMIT ? OFFSET ?"
        params.extend([max(0, int(limit)), max(0, int(offset))])
    elif offset:
        query += " LIMIT -1 OFFSET ?"
        params.append(max(0, int(offset)))
    from backend.insights.naming import identities

    alerts = [dict(row) for row in conn.execute(query, params).fetchall()]
    devices = identities(conn, (alert["device_id"] for alert in alerts))
    for alert in alerts:
        # Whose words the device's name in the text is: see naming.identities().
        alert["device"] = devices.get(alert["device_id"])
    return alerts


def open_alert_severity_counts(conn) -> dict[str, int]:
    """Unresolved alert counts per severity, computed in SQL."""
    return {
        row["severity"]: row["n"]
        for row in conn.execute(
            "SELECT severity, COUNT(*) AS n FROM alerts WHERE is_resolved = 0 GROUP BY severity"
        ).fetchall()
    }


def count_open_alerts(conn) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM alerts WHERE is_resolved = 0").fetchone()[0])


def resolve_alert(conn, alert_id: int, resolved: bool = True) -> bool:
    before = conn.execute(
        "SELECT is_resolved, device_id, title FROM alerts WHERE id = ?", (alert_id,)
    ).fetchone()
    cur = conn.execute(
        "UPDATE alerts SET is_resolved = ? WHERE id = ?",
        (int(resolved), alert_id),
    )
    if before is not None and resolved and not before["is_resolved"]:
        record_event(
            conn, "alert_resolved", before["title"], device_id=before["device_id"],
            meta={"alert_id": alert_id},
        )
    return cur.rowcount > 0


def set_device_custom_name(conn, device_id: int, name: str | None) -> bool:
    """Set (or clear, with None/empty) the user-chosen device name."""
    cur = conn.execute(
        "UPDATE devices SET custom_name = ? WHERE id = ?",
        (name or None, device_id),
    )
    if cur.rowcount:
        conn.execute(
            """INSERT INTO events (device_id, event_type, detail, created_at)
               VALUES (?, 'renamed', ?, ?)""",
            (device_id, name or "reverted to automatic name", _now()),
        )
    return cur.rowcount > 0


def set_device_authorization(conn, device_id: int, state: int) -> bool:
    if state not in {0, 1, 2}:
        raise ValueError("authorization state must be 0, 1, or 2")
    cur = conn.execute(
        "UPDATE devices SET is_authorized = ? WHERE id = ?",
        (state, device_id),
    )
    if cur.rowcount:
        labels = {0: "pending", 1: "authorized", 2: "blocked"}
        record_event(conn, "authorization_changed", labels[state], device_id=device_id)
        from backend import quarantine  # Group C: family
        quarantine.on_authorization_changed(conn, device_id, state)  # Group C: family
        from backend.monitor.trust_scoring import refresh_device_trust

        refresh_device_trust(conn, device_id)
    return cur.rowcount > 0


def devices_by_ip(devices: list[dict]) -> dict[str, dict]:
    """Address -> the device that has it now.

    Routers hand an address on once a device has been away, so an old row and a new one
    can name the same address. The most recently seen device is the one using it; the
    newest row breaks a tie, so the answer never depends on the order of the list.
    """
    current: dict[str, dict] = {}
    for device in sorted(devices, key=lambda item: (item["last_seen"] or "", item["id"])):
        if device.get("ip"):
            current[device["ip"]] = device
    return current


def find_device_by_ip(conn, ip: str) -> dict | None:
    """The device using ``ip`` now (same rule as :func:`devices_by_ip`)."""
    row = conn.execute(
        "SELECT * FROM devices WHERE ip = ? ORDER BY last_seen DESC, id DESC LIMIT 1", (ip,)
    ).fetchone()
    return _device_dict(row) if row else None


def move_known_device(conn, mac: str, ip: str) -> bool:
    """Record that a device already known by MAC address is at ``ip`` now.

    False for an unknown device: the next scan identifies those first.
    """
    row = conn.execute("SELECT id, ip FROM devices WHERE mac = ?", (mac.upper(),)).fetchone()
    if row is None:
        return False
    now = _now()
    _take_address(conn, mac.upper(), ip, now)
    conn.execute("UPDATE devices SET ip = ?, last_seen = ? WHERE id = ?", (ip, now, row["id"]))
    if row["ip"] != ip:
        _record_address(conn, row["id"], row["ip"], ip, now)
    return True


def log_traffic(
    conn,
    *,
    device_id: int | None,
    domain: str | None = None,
    dest_ip: str | None = None,
    was_blocked: bool = False,
    threat_level: str = "none",
    threat_reason: str | None = None,
    query_type: str | None = None,
    bytes_sent: int = 0,
    bytes_received: int = 0,
    block_category: str | None = None,
) -> int | None:
    """Store one lookup or connection. The features have the last word on what is written
    down; None: this one is not stored at all."""
    row = features.log_row(conn, {
        "device_id": device_id, "domain": domain, "dest_ip": dest_ip, "bytes_sent": bytes_sent,
        "bytes_received": bytes_received, "was_blocked": int(was_blocked), "threat_level": threat_level,
        "threat_reason": threat_reason, "query_type": query_type, "block_category": block_category,
        "created_at": _now(),
    })
    if row is None:
        return None
    return conn.execute(
        """INSERT INTO traffic_logs (
               device_id, domain, dest_ip, bytes_sent, bytes_received, was_blocked,
               threat_level, threat_reason, query_type, block_category, created_at
           ) VALUES (:device_id, :domain, :dest_ip, :bytes_sent, :bytes_received, :was_blocked,
                     :threat_level, :threat_reason, :query_type, :block_category, :created_at)""",
        row,
    ).lastrowid


def list_traffic(
    conn,
    *,
    device_id: int | None = None,
    limit: int = 200,
) -> list[dict]:
    limit = max(1, min(limit, 1000))
    query = """
        SELECT traffic_logs.*, devices.hostname, devices.vendor, devices.model,
               devices.device_type, devices.custom_name, devices.friendly_name,
               devices.brand, devices.mac_randomized, devices.mac
        FROM traffic_logs
        LEFT JOIN devices ON devices.id = traffic_logs.device_id
    """
    params: list = []
    if device_id is not None:
        query += " WHERE traffic_logs.device_id = ?"
        params.append(device_id)
    query += " ORDER BY traffic_logs.created_at DESC LIMIT ?"
    params.append(limit)
    from backend.insights.naming import compute_display_name

    rows = []
    for row in conn.execute(query, params).fetchall():
        item = dict(row)
        item["device_name"] = compute_display_name(item) if item.get("device_id") else None
        rows.append(item)
    return rows


def _add_nullable(current: int | None, value: int | None) -> int | None:
    """SUM() semantics: NULL only when every addend was NULL."""
    if value is None:
        return current
    return value if current is None else current + value


def traffic_summary(conn, hours: int = 24) -> dict:
    hours = max(1, min(hours, 24 * 30))
    # One sargable range scan (created_at >= cutoff) folded in Python, instead
    # of separate scans of the window. block_category rides along so the
    # threats/trackers/other split (Group A) comes from the same pass; the
    # covering index idx_traffic_created_cover carries every column read here.
    rows = conn.execute(
        """SELECT strftime('%Y-%m-%dT%H:00:00Z', created_at) AS bucket,
                  domain,
                  block_category,
                  COUNT(*) AS queries,
                  SUM(was_blocked) AS blocked,
                  COALESCE(SUM(bytes_sent), 0) AS bytes_sent,
                  COALESCE(SUM(bytes_received), 0) AS bytes_received
           FROM traffic_logs WHERE created_at >= ?
           GROUP BY bucket, +domain, block_category""",
        (cutoff_iso(hours=hours),),
    ).fetchall()
    queries = lookups = bytes_sent = bytes_received = 0
    blocked_total = 0
    domains: dict[str, list] = {}
    buckets: dict[str, list] = {}
    split = {"threat": 0, "tracker": 0, "other": 0}
    bucket_split: dict[str, dict[str, int]] = {}
    for bucket, domain, block_category, count, blocked, sent, received in rows:
        queries += count
        blocked_total += blocked or 0
        bytes_sent += sent
        bytes_received += received
        entry = buckets.setdefault(bucket, [0, None])
        entry[0] += count
        entry[1] = _add_nullable(entry[1], blocked)
        if domain is not None:
            lookups += count  # the rest are connections the traffic monitor saw, not lookups
            dom = domains.setdefault(domain, [0, None])
            dom[0] += count
            dom[1] = _add_nullable(dom[1], blocked)
        if blocked:
            # was_blocked is 0/1, so SUM(was_blocked) is the blocked-row count.
            kind = classify_block(block_category, domain)
            counts = bucket_split.setdefault(bucket, {"threat": 0, "tracker": 0, "other": 0})
            counts[kind] += int(blocked)
            split[kind] += int(blocked)
    top_domains = [
        {"domain": domain, "count": count, "blocked": blocked}
        for domain, (count, blocked) in sorted(
            ((name, counted) for name, counted in domains.items() if name != NOT_KEPT),
            key=lambda item: (-item[1][0], item[0]),
        )[:12]
    ]
    timeline = []
    for bucket, (count, blocked) in sorted(buckets.items(), key=lambda item: (item[0] is None, item[0])):
        counts = bucket_split.get(bucket, {"threat": 0, "tracker": 0, "other": 0})
        timeline.append({
            "bucket": bucket,
            "queries": count,
            "blocked": blocked,
            "threats": counts["threat"],
            "trackers": counts["tracker"],
            "other": counts["other"],
        })
    return {
        "queries": queries,
        "lookups": lookups,
        "blocked": blocked_total,
        "bytes_sent": bytes_sent,
        "bytes_received": bytes_received,
        "threats_blocked": split["threat"],
        "trackers_blocked": split["tracker"],
        "other_blocked": split["other"],
        "top_domains": top_domains,
        "timeline": timeline,
        "hours": hours,
    }


def device_bandwidth_timeseries(conn, device_id: int, hours: int = 24) -> list[dict]:
    """Hourly bytes_sent/bytes_received buckets for one device, oldest first --
    feeds the per-device bandwidth sparkline on the Devices page."""
    hours = max(1, min(hours, 24 * 30))
    return [
        dict(row) for row in conn.execute(
            """SELECT strftime('%Y-%m-%dT%H:00:00Z', created_at) AS bucket,
                      COALESCE(SUM(bytes_sent), 0) AS bytes_sent,
                      COALESCE(SUM(bytes_received), 0) AS bytes_received
               FROM traffic_logs
               WHERE device_id = ? AND created_at >= ?
               GROUP BY bucket ORDER BY bucket""",
            (device_id, cutoff_iso(hours=hours)),
        ).fetchall()
    ]


def set_trust_score(conn, device_id: int, score: int, reason: str) -> None:
    score = max(0, min(100, int(score)))
    current = conn.execute(
        "SELECT trust_score FROM devices WHERE id = ?", (device_id,)
    ).fetchone()
    if current is None:
        return
    has_history = conn.execute(
        "SELECT 1 FROM trust_scores WHERE device_id = ? LIMIT 1", (device_id,)
    ).fetchone()
    if current["trust_score"] != score or not has_history:
        conn.execute(
            "UPDATE devices SET trust_score = ? WHERE id = ?",
            (score, device_id),
        )
        conn.execute(
            """INSERT INTO trust_scores (device_id, score, reason, created_at)
               VALUES (?, ?, ?, ?)""",
            (device_id, score, reason, _now()),
        )


def trust_history(conn, device_id: int, limit: int = 100) -> list[dict]:
    return [
        dict(row) for row in conn.execute(
            """SELECT * FROM trust_scores WHERE device_id = ?
               ORDER BY created_at DESC LIMIT ?""",
            (device_id, max(1, min(limit, 500))),
        ).fetchall()
    ]


def get_setting(conn, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_settings(conn, settings: dict[str, str]) -> None:
    now = _now()
    if any("password" in key or "token" in key for key in settings):
        # Zero the bytes of the value being replaced: SQLite would leave them in the
        # file, and every later copy of it would carry them along.
        conn.execute("PRAGMA secure_delete = ON").fetchone()
    conn.executemany(
        """INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET value = excluded.value,
           updated_at = excluded.updated_at""",
        [(key, str(value), now) for key, value in settings.items()],
    )


def get_settings(conn) -> dict[str, str]:
    return {
        row["key"]: row["value"]
        for row in conn.execute("SELECT key, value FROM settings ORDER BY key").fetchall()
    }


def get_device_policy(conn, device_id: int) -> dict:
    """The rules that hold for a device right now: what is stored, as the features shape it."""
    by_device = {device_id: stored_device_policy(conn, device_id)}
    features.shape_policies(conn, by_device)
    return by_device[device_id]


def stored_device_policy(conn, device_id: int) -> dict:
    """The rules somebody saved for this device. Whatever is edited and saved again starts
    from these, or a feature's change for tonight would be saved for good."""
    row = conn.execute(
        "SELECT * FROM device_policies WHERE device_id = ?", (device_id,)
    ).fetchone()
    return no_policy(device_id) if row is None else _policy_dict(row)


def no_policy(device_id: int) -> dict:
    """A device nobody made a rule for."""
    return {
        "device_id": device_id,
        "internet_enabled": True,
        "block_start": None,
        "block_end": None,
        "blocked_domains": [],
        "allowed_domains": [],
        "school_start": None,
        "school_end": None,
        "weekend_start": None,
        "weekend_end": None,
        "paused_until": None,
        "pause_source": None,
        "schedule_source": None,
    }


def forget_device(conn, device_id: int) -> bool:
    """Delete one device with its rules and history. Its alerts stay, as handled: their
    text says what happened, and they follow the alert retention."""
    conn.execute(
        "UPDATE alerts SET device_id = NULL, is_resolved = 1 WHERE device_id = ?", (device_id,)
    )
    for table, entry in features.tables().items():
        if entry.device:
            conn.execute(f"DELETE FROM {table} WHERE {entry.device} = ?", (device_id,))  # nosec B608
    return conn.execute("DELETE FROM devices WHERE id = ?", (device_id,)).rowcount == 1


def get_device_policies(conn) -> dict[int, dict]:
    """The stored policy of every device that has one, in one query."""
    return {
        row["device_id"]: _policy_dict(row)
        for row in conn.execute("SELECT * FROM device_policies").fetchall()
    }


def _policy_dict(row) -> dict:
    policy = dict(row)
    policy["internet_enabled"] = bool(policy["internet_enabled"])
    for field in ("blocked_domains", "allowed_domains"):
        try:
            policy[field] = json.loads(policy[field] or "[]")
        except json.JSONDecodeError:
            policy[field] = []
    return policy


def set_device_policy(
    conn,
    device_id: int,
    *,
    internet_enabled: bool = True,
    block_start: str | None = None,
    block_end: str | None = None,
    blocked_domains: list[str] | None = None,
    allowed_domains: list[str] | None = None,
) -> dict:
    if get_device(conn, device_id) is None:
        raise LookupError("device not found")
    previous = stored_device_policy(conn, device_id)
    conn.execute(
        """INSERT INTO device_policies (
               device_id, internet_enabled, block_start, block_end,
               blocked_domains, allowed_domains, updated_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(device_id) DO UPDATE SET
               internet_enabled = excluded.internet_enabled,
               block_start = excluded.block_start,
               block_end = excluded.block_end,
               blocked_domains = excluded.blocked_domains,
               allowed_domains = excluded.allowed_domains,
               updated_at = excluded.updated_at""",
        (
            device_id,
            int(internet_enabled),
            block_start,
            block_end,
            json.dumps(sorted(set(blocked_domains or []))),
            json.dumps(sorted(set(allowed_domains or []))),
            _now(),
        ),
    )
    current = stored_device_policy(conn, device_id)
    watched = ("internet_enabled", "block_start", "block_end", "blocked_domains")
    if any(previous[key] != current[key] for key in watched):
        if not current["internet_enabled"] and previous["internet_enabled"]:
            detail = "Internet access was turned off for this device"
        elif current["internet_enabled"] and not previous["internet_enabled"]:
            detail = "Internet access was turned back on for this device"
        else:
            detail = "Protection rules for this device were changed"
        record_event(
            conn, "protection_changed", detail, device_id=device_id,
            meta={"internet_enabled": current["internet_enabled"]},
        )
    return current


def list_findings(
    conn,
    *,
    device_id: int | None = None,
    unresolved_only: bool = True,
    limit: int | None = None,
    offset: int = 0,
    severity: str | None = None,
) -> list[dict]:
    query = """
        SELECT exposure_findings.*, devices.hostname, devices.ip, devices.vendor,
               devices.custom_name, devices.friendly_name, devices.model, devices.device_type,
               devices.brand, devices.mac, devices.mac_randomized
        FROM exposure_findings
        JOIN devices ON devices.id = exposure_findings.device_id
        WHERE 1 = 1
    """
    params: list = []
    if device_id is not None:
        query += " AND exposure_findings.device_id = ?"
        params.append(device_id)
    if unresolved_only:
        query += " AND exposure_findings.is_resolved = 0"
    if severity:
        query += " AND exposure_findings.severity = ?"
        params.append(severity)
    query += """
        ORDER BY CASE exposure_findings.severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END,
                 exposure_findings.last_seen DESC, exposure_findings.id DESC
    """
    if limit is not None:
        query += " LIMIT ? OFFSET ?"
        params.extend([max(0, int(limit)), max(0, int(offset))])
    elif offset:
        query += " LIMIT -1 OFFSET ?"
        params.append(max(0, int(offset)))
    from backend.insights.naming import compute_display_name

    rows = []
    for row in conn.execute(query, params).fetchall():
        finding = dict(row)
        try:
            finding["evidence"] = json.loads(finding["evidence"] or "[]")
        except json.JSONDecodeError:
            finding["evidence"] = []
        finding["device_name"] = compute_display_name(finding)
        for key in ("custom_name", "friendly_name", "model", "device_type", "brand", "mac", "mac_randomized"):
            finding.pop(key)  # only read to work out the name
        rows.append(finding)
    return rows
