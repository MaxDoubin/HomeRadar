"""Household and per-device "always allow" entries for the DNS firewall.

``decide()`` calls :func:`lookup` for every query, so the whole table is kept in memory
and rebuilt only after a write (:func:`invalidate`).  Expiry is checked on every lookup,
so a temporary entry stops working on time without any background job.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from backend.db import get_conn
from backend.dns.blocklists import normalize_domain
from backend.dns.decision import Override, QueryContext
from backend.dns.policy import _domain_matches

logger = logging.getLogger("homeradar.dns.allowlist")

SCOPES = ("device", "household")
MAX_MINUTES = 525600  # one year
SOURCE_HOUSEHOLD = "household allowlist"
SOURCE_DEVICE = "device allowlist"

_lock = threading.Lock()
_cache: list[dict] | None = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def invalidate() -> None:
    """Drop the in-memory copy; the next query reloads it from the database."""
    global _cache
    with _lock:
        _cache = None


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _load() -> list[dict]:
    global _cache
    with _lock:
        if _cache is not None:
            return _cache
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM dns_allowlist").fetchall()]
    for row in rows:
        row["_expires"] = _parse(row["expires_at"])
    with _lock:
        _cache = rows
    return rows


def _active(row: dict, now: datetime) -> bool:
    expires = row.get("_expires")
    return expires is None or expires > now


def _active_entries(device_id: int | None, now: datetime | None = None) -> list[dict]:
    now = now or _utcnow()
    return [
        row for row in _load()
        if _active(row, now)
        and (row["scope"] == "household" or (device_id is not None and row["device_id"] == device_id))
    ]


_FOR_GOOD = datetime.max.replace(tzinfo=timezone.utc)


def _best(matches: list[dict]) -> dict:
    # A confirmed entry can override a threat-list hit, so prefer it; then the one that lasts
    # longest, because the website stays open until then; then the device's own.
    return max(matches, key=lambda r: (
        bool(r["threat_confirmed"]), r.get("_expires") or _FOR_GOOD, r["scope"] == "device",
    ))


def lookup(ctx: QueryContext) -> Override | None:
    """The allowlist stage of ``decide()``: household entries, then this device's own."""
    try:
        entries = _active_entries((ctx.device or {}).get("id"), ctx.moment)
    except Exception:
        logger.warning("Could not read the allowlist", exc_info=True)
        return None
    matches = [row for row in entries if _domain_matches(ctx.domain, [row["domain"]])]
    if not matches:
        return None
    best = _best(matches)
    return Override(
        SOURCE_DEVICE if best["scope"] == "device" else SOURCE_HOUSEHOLD,
        best["domain"],
        bool(best["threat_confirmed"]),
        best["expires_at"],
    )


def matching_entry(domain: str, device_id: int | None) -> dict | None:
    """The active entry that would allow ``domain`` for this device, if any."""
    matches = [r for r in _active_entries(device_id) if _domain_matches(domain, [r["domain"]])]
    return _public(_best(matches)) if matches else None


def _public(row: dict, now: datetime | None = None) -> dict:
    now = now or _utcnow()
    expires = row.get("_expires") or _parse(row.get("expires_at"))
    remaining = max(0, int((expires - now).total_seconds())) if expires else None
    return {
        "id": row["id"],
        "domain": row["domain"],
        "scope": row["scope"],
        "device_id": row["device_id"],
        "expires_at": row["expires_at"],
        "remaining_seconds": remaining,
        "threat_confirmed": bool(row["threat_confirmed"]),
        "note": row["note"],
        "created_at": row["created_at"],
    }


def add(
    domain: str,
    scope: str,
    device_id: int | None = None,
    minutes: int | None = None,
    threat_confirmed: bool = False,
    note: str | None = None,
) -> dict:
    """Create or refresh an entry.  Raises ValueError/LookupError with a plain message."""
    clean = normalize_domain(domain or "")
    if not clean:
        raise ValueError("That doesn't look like a website address. Try something like example.com.")
    if scope not in SCOPES:
        raise ValueError("Choose whether to allow this for the whole household or for one device.")
    if scope == "device" and device_id is None:
        raise ValueError("Pick which device this should be allowed for.")
    if scope == "household":
        device_id = None
    if minutes is not None and not 1 <= minutes <= MAX_MINUTES:
        raise ValueError(
            "Choose a time between 1 minute and 1 year, or leave it blank to allow it for good."
        )
    now = _utcnow()
    expires_at = (now + timedelta(minutes=minutes)).isoformat() if minutes else None
    note = (note or "").strip()[:200] or None
    with get_conn() as conn:
        if device_id is not None and conn.execute(
            "SELECT 1 FROM devices WHERE id = ?", (device_id,)
        ).fetchone() is None:
            raise LookupError("That device wasn't found.")
        existing = conn.execute(
            "SELECT id FROM dns_allowlist WHERE domain = ? AND scope = ? AND device_id IS ?",
            (clean, scope, device_id),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE dns_allowlist SET expires_at = ?, threat_confirmed = ?, note = ?"
                " WHERE id = ?",
                (expires_at, int(threat_confirmed), note, existing["id"]),
            )
            row_id = existing["id"]
        else:
            try:
                row_id = conn.execute(
                    "INSERT INTO dns_allowlist (domain, scope, device_id, expires_at,"
                    " threat_confirmed, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (clean, scope, device_id, expires_at, int(threat_confirmed), note,
                     now.isoformat()),
                ).lastrowid
            except sqlite3.IntegrityError as exc:  # pragma: no cover - race only
                raise ValueError("That website is already allowed.") from exc
        row = dict(conn.execute("SELECT * FROM dns_allowlist WHERE id = ?", (row_id,)).fetchone())
    invalidate()
    logger.info(  # never the website: a log is read by others than the family
        "Allowlist: one website allowed (%s%s)%s", scope,
        f" device {device_id}" if device_id is not None else "",
        f" for {minutes} min" if minutes else "",
    )
    return _public(row, now)


def remove(domain: str, scope: str, device_id: int | None = None) -> bool:
    clean = normalize_domain(domain or "")
    if not clean or scope not in SCOPES:
        return False
    if scope == "household":
        device_id = None
    with get_conn() as conn:
        removed = conn.execute(
            "DELETE FROM dns_allowlist WHERE domain = ? AND scope = ? AND device_id IS ?",
            (clean, scope, device_id),
        ).rowcount > 0
    invalidate()
    if removed:
        logger.info(
            "Allowlist: one website removed (%s%s)", scope,
            f" device {device_id}" if device_id is not None else "",
        )
    return removed


def list_entries(include_expired: bool = False) -> dict:
    now = _utcnow()
    household: list[dict] = []
    devices: list[dict] = []
    for row in sorted(_load(), key=lambda r: (r["domain"], r["id"])):
        if not include_expired and not _active(row, now):
            continue
        (household if row["scope"] == "household" else devices).append(_public(row, now))
    return {"household": household, "devices": devices}


def purge_expired() -> int:
    """Delete expired rows (housekeeping; expiry is already honoured at lookup time)."""
    with get_conn() as conn:
        count = conn.execute(
            "DELETE FROM dns_allowlist WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (_utcnow().isoformat(),),
        ).rowcount
    invalidate()
    return count
