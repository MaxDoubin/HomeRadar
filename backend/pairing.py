"""Lightweight pairing-token authentication for the Home Radar appliance.

Home Radar is a single-family appliance, not a multi-tenant service. It uses one
long-lived opaque management token and short-lived, single-use six-digit codes
to hand that token to newly paired browsers or mobile devices.
"""
from __future__ import annotations

import hmac
import secrets
import threading
from datetime import datetime, timedelta, timezone

from fastapi import Header, HTTPException, Request

from backend.db import get_conn, models

_TOKEN_KEY = "pairing_token"
_CODE_KEY = "pairing_code"
_CODE_EXPIRES_KEY = "pairing_code_expires_at"
_FAIL_COUNT_KEY = "pairing_fail_count"
_LOCKED_UNTIL_KEY = "pairing_locked_until"

# Set on ``request.state`` by backend/security.py for an allow-listed demo request.
DEMO_VISITOR_STATE = "homeradar_demo_visitor"

_MAX_FAILURES = 5
_LOCKOUT_SECONDS = 300


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def generate_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def get_or_create_token(conn) -> str:
    """Return the appliance management token, minting one on first use."""
    token = models.get_setting(conn, _TOKEN_KEY)
    if not token:
        token = generate_token()
        models.set_settings(conn, {_TOKEN_KEY: token})
    return token


def anyone_paired(conn) -> bool:
    """False until the first token is minted, and again after a backup is restored."""
    return bool(models.get_setting(conn, _TOKEN_KEY))


def regenerate_token(conn) -> str:
    """Mint a fresh token, invalidating every previously paired client."""
    token = generate_token()
    models.set_settings(conn, {_TOKEN_KEY: token})
    return token


def verify_token(conn, presented: str | None) -> bool:
    # Checking never mints a token: "no token yet" must stay visible at startup, where
    # it means nobody is paired (a first run, or a restored backup).
    token = models.get_setting(conn, _TOKEN_KEY)
    if not presented or not token:
        return False
    return hmac.compare_digest(presented.encode("utf-8", "replace"), token.encode("utf-8"))


# Failed-guess accounting lives in process memory behind one lock so concurrent
# guesses cannot slip past the limit. Each client IP has its own budget (one
# noisy LAN host cannot lock everyone else out) plus a larger global cap.
_MAX_GLOBAL_FAILURES = 20
_state_lock = threading.Lock()
_ip_failures: dict[str, tuple[int, datetime | None]] = {}
_global_failures: tuple[int, datetime | None] = (0, None)


def _locked(entry: tuple[int, datetime | None]) -> bool:
    return entry[1] is not None and _now() < entry[1]


def _bump(entry: tuple[int, datetime | None], cap: int) -> tuple[int, datetime | None]:
    if entry[1] is not None and _now() >= entry[1]:
        entry = (0, None)
    count = entry[0] + 1
    until = _now() + timedelta(seconds=_LOCKOUT_SECONDS) if count >= cap else entry[1]
    return count, until


def _reset_failures() -> None:
    global _global_failures
    with _state_lock:
        _ip_failures.clear()
        _global_failures = (0, None)


def issue_pairing_code(conn, ttl_seconds: int = 600) -> dict:
    ttl_seconds = max(60, min(int(ttl_seconds), 3600))
    code = generate_code()
    expires_at = _now() + timedelta(seconds=ttl_seconds)
    models.set_settings(
        conn,
        {_CODE_KEY: code, _CODE_EXPIRES_KEY: expires_at.isoformat()},
    )
    _reset_failures()
    return {"code": code, "expires_in": ttl_seconds}


def pairing_status(conn) -> dict:
    code = models.get_setting(conn, _CODE_KEY)
    expires_at = _parse_iso(models.get_setting(conn, _CODE_EXPIRES_KEY))
    if not code or expires_at is None or _now() >= expires_at:
        return {"pending": False, "expires_in": 0}
    return {"pending": True, "expires_in": max(0, int((expires_at - _now()).total_seconds()))}


def redeem_pairing_code(conn, presented_code: str, client_ip: str | None = None) -> str | None:
    """Exchange a valid, unexpired, unused pairing code for the API token."""
    global _global_failures
    key = client_ip or "unknown"
    with _state_lock:
        ip_entry = _ip_failures.get(key, (0, None))
        if _locked(ip_entry) or _locked(_global_failures):
            return None
        code = models.get_setting(conn, _CODE_KEY)
        expires_at = _parse_iso(models.get_setting(conn, _CODE_EXPIRES_KEY))
        if not code or expires_at is None or _now() >= expires_at:
            # Nothing is pending, so there is nothing to guess: not a failure.
            return None
        if not presented_code or not hmac.compare_digest(
            presented_code.encode("utf-8", "replace"), code.encode("utf-8")
        ):
            _ip_failures[key] = _bump(ip_entry, _MAX_FAILURES)
            _global_failures = _bump(_global_failures, _MAX_GLOBAL_FAILURES)
            return None
        models.set_settings(conn, {_CODE_KEY: "", _CODE_EXPIRES_KEY: ""})
        _ip_failures.pop(key, None)
        return get_or_create_token(conn)


def _bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, separator, value = authorization.partition(" ")
    if separator and scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return None


def require_token(
    x_homeradar_token: str | None = Header(default=None, alias="X-HomeRadar-Token"),
    authorization: str | None = Header(default=None),
    request: Request = None,  # type: ignore[assignment]  # FastAPI always passes it
) -> None:
    """Gate protected routes behind the token header or a Bearer token.

    Never a cookie: browsers send cookies to every port of the same host, so any
    other program's web server on this machine would receive the token.

    A public-demo visitor has no token (and must never get one): the security
    middleware marks the few requests they may make.
    """
    if request is not None and getattr(request.state, DEMO_VISITOR_STATE, False):
        return
    presented = x_homeradar_token or _bearer_token(authorization)
    with get_conn() as conn:
        if not verify_token(conn, presented):
            raise HTTPException(status_code=401, detail="Missing or invalid pairing token")
