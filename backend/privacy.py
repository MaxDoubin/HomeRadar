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

from backend import config, services
from backend.alerts import digest_scheduler, smtp_settings
from backend.db import lifetime, models
from backend.dns import categories as cat
from backend.dns import category_lists
from backend.maintenance import _SECRET_SETTING_KEYS, _table_exists, copies_with_history

TOKEN_SETTING = "history_delete_token"
AUDIT_SETTING = "last_history_delete"
TOKEN_TTL_SECONDS = 300
EXPORT_ROW_CAP = 200_000

# scope name -> {table: which rows} (never devices, settings or pairing tokens)
_ALL_ROWS = "1 = 1"
DELETE_SCOPES: dict[str, dict[str, str]] = {
    # Everything that says which websites a device used, including what the habit check learned.
    "traffic": {
        "traffic_logs": _ALL_ROWS, "seen_domains": _ALL_ROWS,
        "habit_flagged_hours": _ALL_ROWS, "device_habits": _ALL_ROWS,
    },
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


# What a connection is doing. ``DOWNLOADED``: the file is here and in use, and is not
# fetched again.
IN_USE, DOWNLOADED, OFF = "in_use", "downloaded", "off"

_SECRET_WORDS = (
    "token",
    "password",
    "passwd",
    "pass",
    "secret",
    "key",
    "credential",
    "auth",
    "smtp_user",
)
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

    # A list that has never been downloaded is fetched once even with automatic updates
    # off (backend/dns/blocklist_schedule.py), so that alone does not switch these off.
    # HOMERADAR_LIST_DOWNLOADS=false does.
    keep_fresh = bool(config.LIST_DOWNLOADS and config.BLOCKLIST_AUTO_UPDATE)
    when = (
        "Updated by itself regularly." if config.BLOCKLIST_AUTO_UPDATE else
        "Downloaded once when missing. After that, only when you update by hand, "
        "or by the daily update timer of a Linux install."
    ) if config.LIST_DOWNLOADS else "Automatic downloads are switched off, so this happens only when you update by hand."

    def purpose(sentence: str, used: bool = True) -> str:
        return f"{sentence} {when}" if used else sentence

    no_downloads = (
        "Set HOMERADAR_LIST_DOWNLOADS=false. Home Radar then never downloads a list by "
        "itself; the update buttons still work."
    )

    def list_state(used: bool, downloaded: bool) -> str:
        """The connection, not the protection: a list that is here keeps blocking."""
        if not used:
            return OFF
        if downloaded and not keep_fresh:
            return DOWNLOADED
        return IN_USE if config.LIST_DOWNLOADS else OFF

    def last_download(urls) -> str | None:
        stamps = (blocklist_stamps.get(url) or blocklist_stamps.get(safe_url(url)) for url in urls)
        return max((stamp for stamp in stamps if stamp), default=None)

    if config.BLOCKLIST_URLS:
        addresses = [safe_url(url) for url in config.BLOCKLIST_URLS]
        items.append(
            {
                "id": "blocklists",
                "name": "Ads & trackers list",
                "kind": "blocklist_download",
                "destination": addresses[0],
                "destinations": addresses,
                "purpose": purpose(
                    "Downloads a public list of known ad, tracker and malware websites so Home Radar can block them."
                ),
                "state": list_state(True, services.blocklists.count > 0),
                "last_used_at": last_download(config.BLOCKLIST_URLS),
                "data_sent": "Nothing about you or your devices. It is a plain download of a public file.",
                "how_to_disable": no_downloads,
            }
        )
    wanted = services.categories.wanted(conn)
    for category, sources in category_lists.SOURCES.items():
        if not sources:
            continue
        always = category == cat.THREAT
        addresses = [safe_url(source.url) for source in sources]
        items.append(
            {
                "id": f"category-{category}",
                "name": f"{category_lists.INFO[category]['name']} list",
                "kind": "blocklist_download",
                "destination": addresses[0],
                "destinations": addresses,
                "purpose": purpose(
                    "Downloads a public list of dangerous websites so Home Radar can block them."
                    if always
                    else "Downloads a public list of this kind of website, only while you block it somewhere at home.",
                    category in wanted,
                ),
                "state": list_state(
                    category in wanted, services.categories.downloaded_count(category) > 0
                ),
                "last_used_at": last_download(source.url for source in sources),
                "data_sent": "Nothing about you or your devices. It is a plain download of a public file.",
                "how_to_disable": (
                    no_downloads
                    if always
                    else "Stop blocking this kind of website and the list isn't downloaded any more."
                ),
            }
        )

    items.append(
        {
            "id": "cisa-kev",
            "name": "CISA known-exploited vulnerabilities catalog",
            "kind": "vulnerability_catalog",
            "destination": safe_url(config.CISA_KEV_URL),
            "purpose": "Downloads the US government list of security flaws that criminals are actively using, to flag risky devices.",
            "enabled": bool(config.LIST_DOWNLOADS and config.CISA_KEV_URL),
            # The demo's excerpt came with the program; nobody was asked for it.
            "last_used_at": None if models.get_setting(conn, "cisa_kev_catalog_is_sample") == "true"
            else _scalar(conn, "SELECT MAX(updated_at) FROM cisa_kev"),
            "data_sent": "Nothing about you or your devices. It is a plain download, about once a week or when you ask for it.",
            "how_to_disable": "Set HOMERADAR_LIST_DOWNLOADS=false, or set HOMERADAR_CISA_KEV_URL to an empty value.",
        }
    )

    items.append(
        {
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
        }
    )

    # Saved in Settings, or HOMERADAR_SMTP_* when nothing is saved there. A test email
    # needs only the server; the weekly one needs all three.
    mail = smtp_settings.load(conn)
    can_send = mail.missing() is None
    weekly_on = can_send and digest_scheduler.is_enabled(conn)
    sent = [
        value for key in ("email_last_used_at", "digest_last_sent_at")
        if (value := models.get_setting(conn, key))
    ]
    items.append(
        {
            "id": "smtp-digest",
            "name": "Weekly email digest",
            "kind": "email",
            "destination": f"{mail.host}:{mail.port}" if mail.host else "not configured",
            "purpose": "Sends your weekly security summary to the email address you chose, through your own mail provider.",
            "enabled": weekly_on,
            "last_used_at": max(sent) if sent else None,
            "data_sent": (
                "The summary itself: your score, how many website lookups were checked and blocked, the names of "
                "new devices, and the week's alerts with the device each one is about. It never names a website. "
                "The email passes through your mail provider to the address you chose."
            ),
            "how_to_disable": (
                'Under Weekly email in Settings, untick "Send the weekly summary automatically" and save the '
                "schedule."
                if weekly_on
                else "Email is set up, but the weekly summary is switched off. One is sent only when you press "
                '"Send now" in Settings.'
                if can_send
                else "Email is not set up, so nothing is sent."
            ),
        }
    )

    probe_on = bool(
        config.HEALTH_CHECK_ENABLED
        and config.HEALTH_HTTPS_PROBE_ENABLED
        and config.HEALTH_HTTPS_PROBE_URL
    )
    items.append(
        {
            "id": "health-https-probe",
            "name": "Internet connection test",
            "kind": "health_probe",
            "destination": safe_url(config.HEALTH_HTTPS_PROBE_URL)
            if config.HEALTH_HTTPS_PROBE_URL
            else "not configured",
            "purpose": "Quickly loads a tiny web page to check that your internet is working.",
            "enabled": probe_on,
            "last_used_at": _scalar(
                conn, "SELECT MAX(created_at) FROM health_samples WHERE https_ok IS NOT NULL"
            ),
            "data_sent": "A normal empty web request. Nothing about your devices.",
            "how_to_disable": "Set HOMERADAR_HEALTH_PROBE_ENABLED=false (or turn off the whole health check).",
        }
    )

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

    for item in items:
        item.setdefault("state", IN_USE if item.get("enabled") else OFF)
        item["enabled"] = item["state"] == IN_USE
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
        # The summary email names new devices and the week's alerts, but never a website
        # (backend/alerts/email_digest.py). Once an email can be sent (weekly, or with
        # "Send now"), promising "never" about devices and alerts would be false.
        "never_sent": [
            *([] if can_send else ["Your list of devices (names, addresses, makers)"]),
            "Your traffic history or which websites each device visited",
            *([] if can_send else ["Your alerts, events or health history"]),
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
    # The lifetime numbers hold no website, device or person, so they stay.
    lifetime.count_now(conn)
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
    "devices", "alerts", "events", "traffic_logs", "exposure_findings",
    "health_samples", "health_outages",
    # The family's own rules, and what Home Radar worked out from the history above.
    "people", "device_policies", "dns_allowlist", "device_category_overrides",
    "person_category_choices", "device_category_person",
    "device_safesearch_overrides", "device_quarantine", "trust_scores",
    "seen_domains", "device_habits", "habit_flagged_hours", "behavior_baselines",
    "lifetime_totals",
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
