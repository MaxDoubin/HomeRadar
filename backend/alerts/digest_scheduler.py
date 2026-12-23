"""Weekly digest scheduling: when to send, catch-up, and no-double-send logic.

Everything takes an injectable ``now`` and send function so it is testable
without a clock or a mail server.  Delivery is at-most-once per scheduled
moment: the moment is *claimed* in the settings table (and committed) before
the send starts, so a crash or restart mid-send can never resend it.  A send
that fails releases the claim, records ``digest_last_error``, and is retried
no sooner than ``RETRY_BACKOFF`` later.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime, time, timedelta, timezone

from backend.activity import record_event
from backend.alerts import smtp_settings
from backend.alerts.email_digest import send_digest
from backend.db import models
from backend.dns.policy import household_now, is_valid_clock, timezone_for

logger = logging.getLogger("homeradar.digest")

CHECK_INTERVAL_SECONDS = 300
RETRY_BACKOFF = timedelta(hours=1)
DEFAULT_DAY = 6  # Sunday
DEFAULT_TIME = "18:00"


def _household_zone(conn):
    zone, name, _ = timezone_for(models.get_setting(conn, "household_timezone"))
    if zone is None:
        zone = datetime.now().astimezone().tzinfo
    return zone, name


def _local_now(conn, now: datetime | None) -> datetime:
    zone, _ = _household_zone(conn)
    if now is None:
        return household_now(models.get_setting(conn, "household_timezone"))
    if now.tzinfo is None:
        return now.replace(tzinfo=zone)
    return now.astimezone(zone)


def _moment(zone, day: date, at: time) -> datetime:
    """Wall-clock ``at`` on ``day`` in ``zone``; a time that doesn't exist
    (spring-forward gap) lands on the equivalent instant after the gap."""
    local = datetime.combine(day, at.replace(tzinfo=None), tzinfo=zone)
    return local.astimezone(timezone.utc).astimezone(zone)


def next_scheduled(now: datetime, day: int, at: time) -> datetime:
    for ahead in range(0, 9):
        candidate_day = now.date() + timedelta(days=ahead)
        if candidate_day.weekday() == day:
            moment = _moment(now.tzinfo, candidate_day, at)
            if moment > now:
                return moment
    raise ValueError("no upcoming digest moment")  # pragma: no cover


def last_scheduled(now: datetime, day: int, at: time) -> datetime:
    for back in range(0, 9):
        candidate_day = now.date() - timedelta(days=back)
        if candidate_day.weekday() == day:
            moment = _moment(now.tzinfo, candidate_day, at)
            if moment <= now:
                return moment
    raise ValueError("no previous digest moment")  # pragma: no cover


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _read_config(conn) -> tuple[bool, int, time]:
    enabled = models.get_setting(conn, "digest_enabled", "false") == "true"
    try:
        day = int(models.get_setting(conn, "digest_day", str(DEFAULT_DAY)) or DEFAULT_DAY)
    except (TypeError, ValueError):
        day = DEFAULT_DAY
    if not 0 <= day <= 6:
        day = DEFAULT_DAY
    clock = models.get_setting(conn, "digest_time", DEFAULT_TIME) or DEFAULT_TIME
    if not is_valid_clock(clock):
        clock = DEFAULT_TIME
    return enabled, day, time.fromisoformat(clock).replace(second=0, microsecond=0)


def is_enabled(conn) -> bool:
    """Whether the family switched the weekly email on."""
    return _read_config(conn)[0]


def get_schedule(conn, now: datetime | None = None) -> dict:
    local = _local_now(conn, now)
    enabled, day, at = _read_config(conn)
    zone, tz_name = _household_zone(conn)
    last_sent = _parse(models.get_setting(conn, "digest_last_sent_at"))
    error_at = _parse(models.get_setting(conn, "digest_last_error_at"))
    return {
        "enabled": enabled,
        "day": day,
        "time": at.strftime("%H:%M"),
        "timezone": tz_name,
        "next_send_at": next_scheduled(local, day, at).isoformat() if enabled else None,
        "last_sent_at": last_sent.astimezone(zone).isoformat() if last_sent else None,
        "last_error": models.get_setting(conn, "digest_last_error") or None,
        "last_error_at": error_at.astimezone(zone).isoformat() if error_at else None,
        "status": models.get_setting(conn, "digest_status") or ("idle" if enabled else "disabled"),
    }


def set_schedule(
    conn,
    enabled: bool | None = None,
    day: int | None = None,
    at: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Update the schedule.  Enabling or moving it re-arms the schedule so the
    first send waits for the next scheduled moment rather than firing at once
    for a moment that passed before it was configured."""
    old_enabled, old_day, old_at = _read_config(conn)
    new_enabled = old_enabled if enabled is None else enabled
    new_day = old_day if day is None else day
    new_at = old_at.strftime("%H:%M") if at is None else at
    values = {
        "digest_enabled": "true" if new_enabled else "false",
        "digest_day": str(new_day),
        "digest_time": new_at,
    }
    changed = (new_enabled and not old_enabled) or new_day != old_day or new_at != old_at.strftime("%H:%M")
    if changed:
        values["digest_armed_at"] = _iso(_local_now(conn, now))
    if not new_enabled:
        values["digest_status"] = "disabled"
    elif changed:
        values["digest_status"] = "idle"
    models.set_settings(conn, values)
    return get_schedule(conn, now)


def _set(conn, **values: str) -> None:
    models.set_settings(conn, values)


def _claim(conn, due: datetime, previous: str | None) -> bool:
    """Compare-and-set the claim row so two workers can't both take a moment."""
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES ('digest_claim', '', ?)",
        (_iso(due),),
    )
    cur = conn.execute(
        "UPDATE settings SET value = ?, updated_at = ? WHERE key = 'digest_claim' AND value = ?",
        (_iso(due), _iso(due), previous or ""),
    )
    conn.commit()
    return cur.rowcount == 1


def tick(
    conn,
    now: datetime | None = None,
    send_fn: Callable | None = None,
) -> dict:
    """One scheduler pass.  Returns {"action": sent|failed|skipped|idle, ...}."""
    send_fn = send_fn or send_digest
    local = _local_now(conn, now)
    enabled, day, at = _read_config(conn)
    if not enabled:
        _set(conn, digest_status="disabled")
        conn.commit()
        return {"action": "skipped", "reason": "disabled"}
    problem = smtp_settings.load(conn).missing()
    if problem:
        _set(conn, digest_status=f"skipped: {problem}")
        conn.commit()
        return {"action": "skipped", "reason": problem}
    armed = _parse(models.get_setting(conn, "digest_armed_at"))
    if armed is None:
        _set(conn, digest_armed_at=_iso(local), digest_status="idle")
        conn.commit()
        return {"action": "idle", "reason": "armed"}

    due = last_scheduled(local, day, at)
    claim_raw = models.get_setting(conn, "digest_claim") or None
    marks = [armed, _parse(models.get_setting(conn, "digest_last_sent_at")), _parse(claim_raw)]
    baseline = max(m for m in marks if m is not None)
    if due <= baseline:
        return {"action": "idle", "reason": "not due"}

    failed_at = _parse(models.get_setting(conn, "digest_last_error_at"))
    if failed_at and local.astimezone(timezone.utc) - failed_at < RETRY_BACKOFF:
        return {"action": "skipped", "reason": "backing off after a failed send"}

    if not _claim(conn, due, claim_raw):
        return {"action": "skipped", "reason": "another worker holds this send"}
    try:
        send_fn(conn)
    except Exception as exc:
        message = str(exc) if isinstance(exc, RuntimeError) and str(exc) else "Couldn't send the email"
        message = smtp_settings.load(conn).redact(message)
        logger.warning("Weekly digest failed: %s", message)
        conn.execute(
            "UPDATE settings SET value = ? WHERE key = 'digest_claim'", (claim_raw or "",)
        )
        _set(
            conn,
            digest_last_error=message,
            digest_last_error_at=_iso(local),
            digest_status="failed",
        )
        record_event(conn, "digest_failed", f"Weekly digest could not be sent: {message}")
        conn.commit()
        return {"action": "failed", "error": message}
    _set(
        conn,
        digest_last_sent_at=_iso(local),
        digest_last_error="",
        digest_last_error_at="",
        digest_status="sent",
    )
    record_event(conn, "digest_sent", "Weekly digest emailed")
    conn.commit()
    return {"action": "sent", "due": due.isoformat()}
