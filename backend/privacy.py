"""Privacy helpers: outside-connection inventory, history deletion, data export."""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import secrets
import zipfile
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from backend import config
from backend.alerts import smtp_settings
from backend.db import models
from backend.maintenance import _SECRET_SETTING_KEYS, _table_exists, copies_with_history

TOKEN_SETTING = "history_delete_token"
AUDIT_SETTING = "last_history_delete"
TOKEN_TTL_SECONDS = 300
EXPORT_ROW_CAP = 200_000

# scope name -> {table: which rows} (never devices, settings or pairing tokens)
_ALL_ROWS = "1 = 1"
DELETE_SCOPES: dict[str, dict[str, str]] = {
    "traffic": {"traffic_logs": _ALL_ROWS, "seen_domains": _ALL_ROWS},
    # The timeline keeps the title of every alert, so those lines go with the alerts.
    "alerts": {"alerts": _ALL_ROWS, "events": "event_type IN ('alert_raised', 'alert_resolved')"},
    "events": {"events": _ALL_ROWS},
    "health": {"health_samples": _ALL_ROWS, "health_outages": _ALL_ROWS},
}


def _rows_in_scope(scope: Sequence[str]) -> dict[str, str]:
    """{table: SQL condition} for the chosen scopes; the wider choice wins."""
    wanted: dict[str, str] = {}
    for name in scope:
        for table, rows in DELETE_SCOPES[name].items():
            if wanted.get(table) != _ALL_ROWS:
                wanted[table] = rows
    return wanted

_SECRET_WORDS = ("token", "password", "passwd", "pass", "secret", "key", "credential", "auth", "smtp_user")
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def is_secret_setting(key: str) -> bool:
    lowered = key.lower()
    return (
        lowered in _SECRET_SETTING_KEYS
        or lowered.startswith("pairing_")
        or any(word in lowered for word in _SECRET_WORDS)
    )


def safe_url(url: str) -> str:
    """scheme://host[:port]/path with no credentials, query string or fragment."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return f"{parts.scheme}://{host}{parts.path}" if parts.scheme else host


def _host(url: str) -> str:
    return urlsplit(url).hostname or url


# ---------------------------------------------------------------- connections
def _scalar(conn, sql: str, params=()):
    try:
        row = conn.execute(sql, params).fetchone()
    except Exception:
        return None
    return row[0] if row else None


def build_connections(conn) -> dict:
    items: list[dict] = []
    blocklist_stamps = {}
    try:
        for row in conn.execute("SELECT source, updated_at FROM blocklist_metadata"):
            blocklist_stamps[row["source"]] = row["updated_at"]
    except Exception:
        pass

    from backend import services
    from backend.dns import category_lists

    when = (
        "Updated by itself regularly." if config.BLOCKLIST_AUTO_UPDATE else
        "Downloaded once when missing. After that, only when you update by hand, "
        "or by the daily update timer of a Linux install."
    )
    no_downloads = (
        "Set HOMERADAR_LIST_DOWNLOADS=false. Home Radar then never downloads a list by "
        "itself; the update buttons still work."
    )
    download = "Nothing about you or your devices. It is a plain download of a public file."
    for index, url in enumerate(config.BLOCKLIST_URLS):
        shown = safe_url(url)
        items.append({
            "id": f"blocklist-{index + 1}",
            "name": f"Ad and tracker blocklist ({_host(url)})",
            "kind": "blocklist_download",
            "destination": shown,
            "purpose": "Downloads a public list of known ad, tracker and malware websites "
                       f"so Home Radar can block them. {when}",
            "enabled": config.LIST_DOWNLOADS,
            "last_used_at": blocklist_stamps.get(url) or blocklist_stamps.get(shown),
            "data_sent": download,
            "how_to_disable": no_downloads,
        })
    for category in services.categories.wanted(conn):
        for index, source in enumerate(category_lists.SOURCES.get(category, [])):
            items.append({
                "id": f"category-{category}-{index + 1}",
                "name": f"{category_lists.INFO[category]['name']} list",
                "kind": "blocklist_download",
                "destination": source.url,
                "purpose": f"Downloads a public list of websites of this kind so Home Radar can block them. {when}",
                "enabled": config.LIST_DOWNLOADS,
                "last_used_at": blocklist_stamps.get(source.url),
                "data_sent": download,
                "how_to_disable": no_downloads,
            })

    items.append({
        "id": "cisa-kev",
        "name": "CISA known-exploited vulnerabilities catalog",
        "kind": "vulnerability_catalog",
        "destination": safe_url(config.CISA_KEV_URL),
        "purpose": "Downloads the US government list of security flaws that criminals are actively using, to flag risky devices.",
        "enabled": bool(config.LIST_DOWNLOADS and config.CISA_KEV_URL),
        # The demo's excerpt came with the program; nobody was asked for it.
        "last_used_at": None if models.get_setting(conn, "cisa_kev_catalog_is_sample") == "true"
        else _scalar(conn, "SELECT MAX(updated_at) FROM cisa_kev"),
        "data_sent": "Nothing about you or your devices. It is a plain download, checked by itself about once a week.",
        "how_to_disable": "Set HOMERADAR_LIST_DOWNLOADS=false, or set HOMERADAR_CISA_KEV_URL to an empty value.",
    })

    items.append({
        "id": "abuseipdb",
        "name": "AbuseIPDB reputation check",
        "kind": "threat_lookup",
        "destination": "api.abuseipdb.com",
        "purpose": "Asks a reputation service whether an internet address your devices talked to is known to be malicious.",
        "enabled": bool(config.ABUSEIPDB_API_KEY),
        "last_used_at": _scalar(
            conn, "SELECT MAX(updated_at) FROM threat_cache WHERE source = 'abuseipdb'"
        ),
        "data_sent": "Only the outside internet address being checked. Never your devices, names or traffic history.",
        "how_to_disable": "Remove HOMERADAR_ABUSEIPDB_API_KEY. Without a key this lookup never happens.",
    })

    mail = smtp_settings.load(conn)
    used = [
        value for key in ("email_last_used_at", "digest_last_sent_at")
        if (value := models.get_setting(conn, key))
    ]
    items.append({
        "id": "smtp-digest",
        "name": "Weekly email digest",
        "kind": "email",
        "destination": f"{mail.host}:{mail.port}" if mail.host else "not configured",
        "purpose": "Sends your weekly security summary to the email address you chose, through your own mail provider.",
        "enabled": mail.missing() is None,
        "last_used_at": max(used) if used else None,
        "data_sent": (
            "The summary email: your security score, how many lookups were blocked, the names of new "
            "devices and the titles of recent alerts. It goes to your mail provider and the recipient only."
        ),
        "how_to_disable": "In Settings, switch off the weekly email or clear the mail server.",
    })

    probe_on = bool(config.HEALTH_CHECK_ENABLED and config.HEALTH_HTTPS_PROBE_ENABLED
                    and config.HEALTH_HTTPS_PROBE_URL)
    items.append({
        "id": "health-https-probe",
        "name": "Internet connection test",
        "kind": "health_probe",
        "destination": safe_url(config.HEALTH_HTTPS_PROBE_URL) if config.HEALTH_HTTPS_PROBE_URL else "not configured",
        "purpose": "Quickly loads a tiny web page to check that your internet is working.",
        "enabled": probe_on,
        "last_used_at": _scalar(
            conn, "SELECT MAX(created_at) FROM health_samples WHERE https_ok IS NOT NULL"
        ),
        "data_sent": "A normal empty web request. Nothing about your devices.",
        "how_to_disable": "Set HOMERADAR_HEALTH_PROBE_ENABLED=false (or turn off the whole health check).",
    })

    upstream_setting = models.get_setting(conn, "dns_upstream")
    upstreams = [u.strip() for u in (upstream_setting or "").split(",") if u.strip()] or list(config.DNS_UPSTREAMS)
    last_lookup = _scalar(
        conn,
        "SELECT MAX(created_at) FROM traffic_logs WHERE was_blocked = 0 AND domain IS NOT NULL",
    )
    last_dns_check = _scalar(
        conn, "SELECT MAX(created_at) FROM health_samples WHERE dns_ok IS NOT NULL"
    )
    stamps = [s for s in (last_lookup, last_dns_check) if s]
    for index, upstream in enumerate(upstreams):
        items.append({
            "id": f"dns-upstream-{index + 1}",
            "name": f"Upstream DNS server ({upstream})",
            "kind": "dns_upstream",
            "destination": f"{upstream}:{config.DNS_UPSTREAM_PORT}",
            "purpose": "Looks up the address of websites your devices visit, when Home Radar doesn't already know the answer.",
            "enabled": True,
            "last_used_at": max(stamps) if stamps else None,
            "data_sent": "The website name being looked up (for example example.com). Not which device asked.",
            "how_to_disable": "Change the DNS server in Settings. DNS lookups need some upstream server to work.",
        })

    enabled = [i for i in items if i["enabled"]]
    return {
        "connections": items,
        "summary": {
            "total": len(items),
            "enabled": len(enabled),
            "disabled": len(items) - len(enabled),
            "text": (
                f"Home Radar can make {len(items)} kinds of outside connection; "
                f"{len(enabled)} are switched on right now."
            ),
        },
        "never_sent": [
            "Your list of devices (the weekly email, if you turn it on, names the new ones)",
            "Your traffic history or which websites each device visited",
            "Your alerts, events or health history (the weekly email, if you turn it on, has the titles of recent alerts)",
            "Your pairing code or access token",
        ],
    }


# -------------------------------------------------------------------- deletion
def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def count_scope(conn, scope: Sequence[str]) -> dict:
    return {
        table: conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {rows}").fetchone()[0]  # nosec B608
        if _table_exists(conn, table) else 0
        for table, rows in _rows_in_scope(scope).items()
    }


def issue_delete_token(conn, scope: Sequence[str]) -> dict:
    token = secrets.token_urlsafe(16)
    expires = _now() + timedelta(seconds=TOKEN_TTL_SECONDS)
    models.set_settings(conn, {TOKEN_SETTING: json.dumps({
        "hash": _hash(token),
        "expires_at": expires.isoformat(),
        "scope": sorted(scope),
    })})
    return {
        "confirmation_token": token,
        "expires_at": expires.isoformat(),
        "scope": sorted(scope),
        "will_delete": count_scope(conn, scope),
        "older_backups": len(copies_with_history(config.DB_PATH, config.BACKUP_DIR)),
    }


class DeleteRefused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def consume_delete_token(conn, token: str, scope: Sequence[str]) -> None:
    raw = models.get_setting(conn, TOKEN_SETTING)
    if not raw:
        raise DeleteRefused(403, "That confirmation code isn't valid. Ask for a new one and try again.")
    try:
        stored = json.loads(raw)
        valid = hmac.compare_digest(stored["hash"], _hash(token))
        expires = datetime.fromisoformat(stored["expires_at"])
    except (ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        raise DeleteRefused(403, "That confirmation code isn't valid. Ask for a new one and try again.")
    if _now() > expires:
        conn.execute("DELETE FROM settings WHERE key = ?", (TOKEN_SETTING,))
        raise DeleteRefused(400, "That confirmation code has expired. Ask for a new one and try again.")
    if sorted(scope) != stored.get("scope"):
        raise DeleteRefused(400, "That confirmation code was issued for a different selection. Ask for a new one.")
    conn.execute("DELETE FROM settings WHERE key = ?", (TOKEN_SETTING,))


def delete_history(conn, scope: Sequence[str]) -> dict:
    counts = {
        table: conn.execute(f"DELETE FROM {table} WHERE {rows}").rowcount  # nosec B608
        if _table_exists(conn, table) else 0
        for table, rows in _rows_in_scope(scope).items()
    }
    models.set_settings(conn, {AUDIT_SETTING: json.dumps({
        "at": _now().isoformat(),
        "scope": sorted(scope),
        "deleted": counts,
    })})
    return counts


# ---------------------------------------------------------------------- export
_EXPORT_TABLES = (
    "devices", "people", "alerts", "events", "traffic_logs", "seen_domains", "exposure_findings",
    "health_samples", "health_outages", "trust_scores", "behavior_baselines", "device_habits",
    "habit_flagged_hours", "device_policies", "device_quarantine", "device_category_overrides",
    "device_safesearch_overrides", "dns_allowlist", "person_category_choices", "device_category_person",
)
# Tables that say nothing about the household: public lists and the database's own notes.
EXPORT_SKIPPED = ("blocklist_metadata", "cisa_kev", "threat_cache", "schema_version")


def _table_rows(conn, table: str) -> tuple[list[str], list[dict]]:
    columns, rows = _table_cursor(conn, table)
    return columns, [dict(zip(columns, row, strict=False)) for row in rows]


def _table_cursor(conn, table: str):
    """Columns plus a lazy row iterator. `table` must come from _EXPORT_TABLES."""
    if table not in _EXPORT_TABLES or not _table_exists(conn, table):
        return [], iter(())
    cur = conn.execute(
        f"SELECT * FROM {table} ORDER BY rowid DESC LIMIT ?",  # nosec B608
        (EXPORT_ROW_CAP,),
    )
    return [c[0] for c in cur.description], cur


def csv_safe(value):
    """Stop spreadsheets treating exported text as a formula (CSV injection)."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def safe_settings(conn) -> dict:
    return {k: v for k, v in models.get_settings(conn).items() if not is_secret_setting(k)}


def export_data(conn) -> dict:
    data: dict = {
        "exported_at": _now().isoformat(),
        "note": "Secrets such as the pairing token and email password are never included.",
        "row_limit_per_table": EXPORT_ROW_CAP,
    }
    for table in _EXPORT_TABLES:
        data[table] = _table_rows(conn, table)[1]
    data["settings"] = safe_settings(conn)
    return data


def _write_csv(archive: zipfile.ZipFile, name: str, columns, rows) -> None:
    """Stream rows straight into the zip so large tables never sit in memory."""
    with archive.open(name, "w") as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
        writer = csv.writer(text)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([csv_safe(v) for v in row])
        text.flush()
        text.detach()


def export_csv_zip(conn) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for table in _EXPORT_TABLES:
            columns, rows = _table_cursor(conn, table)
            _write_csv(archive, f"{table}.csv", columns, rows)
        _write_csv(archive, "settings.csv", ["key", "value"], safe_settings(conn).items())
    return buffer.getvalue()
