"""CISA Known Exploited Vulnerabilities catalog synchronization.

The KEV catalog identifies actively exploited software vulnerabilities; it is not
an IP reputation list. Home Radar stores it locally so exposed device software can
be correlated against it as fingerprinting becomes more version-specific.
"""
from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from backend import config
from backend.db import models
from backend.tls import https_context

logger = logging.getLogger("homeradar.cisa_kev")

REFRESH_DAYS = 7
RETRY_HOURS = 6  # after a failed refresh (offline, CISA down), wait this long
_LAST_ATTEMPT = "cisa_kev_last_attempt"


def parse_catalog(payload: dict) -> list[dict]:
    records = []
    for item in payload.get("vulnerabilities", []):
        cve_id = str(item.get("cveID", "")).strip().upper()
        if not cve_id.startswith("CVE-"):
            continue
        records.append(
            {
                "cve_id": cve_id,
                "vendor_project": str(item.get("vendorProject", ""))[:200],
                "product": str(item.get("product", ""))[:200],
                "vulnerability_name": str(item.get("vulnerabilityName", ""))[:500],
                "date_added": item.get("dateAdded"),
                "due_date": item.get("dueDate"),
                "ransomware_use": item.get("knownRansomwareCampaignUse"),
                "required_action": str(item.get("requiredAction", ""))[:1000],
            }
        )
    return records


def _validated_catalog_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("CISA catalog source must use an absolute HTTPS URL")
    if parsed.username or parsed.password:
        raise ValueError("CISA catalog source URL must not contain credentials")
    return urllib.parse.urlunsplit(parsed)


def update_catalog(conn, url: str = config.CISA_KEV_URL, timeout: float = 30) -> int:
    safe_url = _validated_catalog_url(url)
    request = urllib.request.Request(safe_url, headers={"User-Agent": "HomeRadar/0.3"})
    with urllib.request.urlopen(request, timeout=timeout, context=https_context()) as response:  # nosec B310: HTTPS validated above
        payload = json.load(response)
    records = parse_catalog(payload)
    now = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        """INSERT INTO cisa_kev (
               cve_id, vendor_project, product, vulnerability_name, date_added,
               due_date, ransomware_use, required_action, updated_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(cve_id) DO UPDATE SET
               vendor_project = excluded.vendor_project,
               product = excluded.product,
               vulnerability_name = excluded.vulnerability_name,
               date_added = excluded.date_added,
               due_date = excluded.due_date,
               ransomware_use = excluded.ransomware_use,
               required_action = excluded.required_action,
               updated_at = excluded.updated_at""",
        [
            (
                item["cve_id"],
                item["vendor_project"],
                item["product"],
                item["vulnerability_name"],
                item["date_added"],
                item["due_date"],
                item["ransomware_use"],
                item["required_action"],
                now,
            )
            for item in records
        ],
    )
    # A real download replaces the demo sample.
    models.set_settings(conn, {"cisa_kev_demo_sample": "false", "cisa_kev_catalog_is_sample": "false"})
    return len(records)


def _parse_time(value: str | None) -> datetime | None:
    try:
        moment = datetime.fromisoformat(value) if value else None
    except ValueError:
        return None
    if moment is not None and moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def catalog_is_stale(conn, now: datetime | None = None) -> bool:
    """True when the catalog is empty, is only the demo sample, or is over a week old."""
    now = now or datetime.now(timezone.utc)
    row = conn.execute("SELECT COUNT(*) AS size, MAX(updated_at) AS updated FROM cisa_kev").fetchone()
    if not row["size"] or models.get_setting(conn, "cisa_kev_catalog_is_sample") == "true":
        return True
    updated = _parse_time(row["updated"])
    return updated is None or now - updated > timedelta(days=REFRESH_DAYS)


def refresh_catalog_if_stale(
    conn, url: str = config.CISA_KEV_URL, now: datetime | None = None, timeout: float = 30
) -> int | None:
    """Weekly refresh. Returns the record count, or None when nothing was done.

    Safe to call on a timer: it does nothing while the catalog is fresh or after a
    recent failed attempt, and a network error is logged, not raised, so an
    offline household never sees a failure.
    """
    now = now or datetime.now(timezone.utc)
    if not catalog_is_stale(conn, now):
        return None
    last = _parse_time(models.get_setting(conn, _LAST_ATTEMPT))
    if last is not None and now - last < timedelta(hours=RETRY_HOURS):
        return None
    try:
        return update_catalog(conn, url, timeout=timeout)
    except Exception as exc:
        logger.warning("CISA KEV refresh skipped: %s", exc)
        models.set_settings(conn, {_LAST_ATTEMPT: now.isoformat()})
        return None


def search_catalog(conn, query: str = "", limit: int = 100) -> list[dict]:
    limit = max(1, min(limit, 500))
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        rows = conn.execute(
            """SELECT * FROM cisa_kev
               WHERE cve_id LIKE ? ESCAPE '\\' OR vendor_project LIKE ? ESCAPE '\\'
                    OR product LIKE ? ESCAPE '\\' OR vulnerability_name LIKE ? ESCAPE '\\'
               ORDER BY date_added DESC LIMIT ?""",
            (pattern, pattern, pattern, pattern, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM cisa_kev ORDER BY date_added DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]
