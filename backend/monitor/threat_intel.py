"""Cached IP/domain reputation checks with an optional AbuseIPDB provider."""
from __future__ import annotations

import ipaddress
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone

from backend import config
from backend.db import models
from backend.tls import https_context

logger = logging.getLogger("homeradar.threat_intel")
_ABUSEIPDB_ENDPOINT = "https://api.abuseipdb.com/api/v2/check"

SOURCE = "abuseipdb"
FAILURE_SOURCE = "abuseipdb-failure"  # negative-cache rows for failed lookups
DAILY_QUOTA = 1000  # AbuseIPDB's free tier
DAILY_LIMIT = 900  # stop here and keep some headroom
FAILURE_CACHE_MINUTES = 15
CLEAN_CACHE_HOURS = 24
DEFAULT_RETRY_AFTER_SECONDS = 3600
MAX_RETRY_AFTER_SECONDS = 24 * 3600
_QUOTA_DAY = "abuseipdb_quota_day"
_QUOTA_USED = "abuseipdb_quota_used"
_BLOCKED_UNTIL = "abuseipdb_blocked_until"


@dataclass(frozen=True)
class Reputation:
    indicator: str
    indicator_type: str
    malicious: bool
    confidence: int
    source: str
    detail: str = ""
    # Added fields: ``checked`` is False when no reputation lookup actually
    # happened (no key, quota spent, recent failure, private address), so the
    # UI can say "not checked" instead of implying "clean".
    checked: bool = True
    state: str = "checked"  # checked | unchecked | local


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_public_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
        return not (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
        )
    except ValueError:
        return False


def _cached(conn, indicator: str, indicator_type: str, source: str) -> Reputation | None:
    row = conn.execute(
        """SELECT * FROM threat_cache
           WHERE indicator = ? AND indicator_type = ? AND source = ?
             AND julianday(expires_at) > julianday(?)""",
        (indicator, indicator_type, source, _now().isoformat()),
    ).fetchone()
    if not row:
        return None
    return Reputation(
        indicator,
        indicator_type,
        bool(row["is_malicious"]),
        row["confidence"],
        source,
        row["detail"] or "",
    )


def _store(conn, reputation: Reputation, ttl: timedelta | None = None) -> None:
    now = _now()
    expires = now + (ttl if ttl is not None else timedelta(hours=config.THREAT_CACHE_HOURS))
    conn.execute(
        """INSERT INTO threat_cache (
               indicator, indicator_type, is_malicious, confidence, source,
               detail, expires_at, updated_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(indicator, indicator_type, source) DO UPDATE SET
               is_malicious = excluded.is_malicious,
               confidence = excluded.confidence,
               detail = excluded.detail,
               expires_at = excluded.expires_at,
               updated_at = excluded.updated_at""",
        (
            reputation.indicator,
            reputation.indicator_type,
            int(reputation.malicious),
            reputation.confidence,
            reputation.source,
            reputation.detail,
            expires.isoformat(),
            now.isoformat(),
        ),
    )


def _abuseipdb_url(ip: str) -> str:
    endpoint = urllib.parse.urlsplit(_ABUSEIPDB_ENDPOINT)
    if endpoint.scheme != "https" or endpoint.hostname != "api.abuseipdb.com":
        raise RuntimeError("invalid AbuseIPDB endpoint configuration")
    query = urllib.parse.urlencode({"ipAddress": ip, "maxAgeInDays": 90, "verbose": ""})
    return f"{_ABUSEIPDB_ENDPOINT}?{query}"


def _unchecked(ip: str, detail: str) -> Reputation:
    return Reputation(ip, "ip", False, 0, SOURCE, detail, checked=False, state="unchecked")


def _today() -> str:
    return _now().strftime("%Y-%m-%d")


def quota_status(conn) -> dict:
    """Today's AbuseIPDB request counter (UTC day), e.g. "N of 1000 used today"."""
    used = 0
    if models.get_setting(conn, _QUOTA_DAY) == _today():
        try:
            used = int(models.get_setting(conn, _QUOTA_USED, "0") or 0)
        except ValueError:
            used = 0
    blocked_until = models.get_setting(conn, _BLOCKED_UNTIL)
    if blocked_until:
        try:
            until = datetime.fromisoformat(blocked_until)
            if until.tzinfo is None:
                until = until.replace(tzinfo=timezone.utc)
            if until <= _now():
                blocked_until = None
        except (ValueError, TypeError):
            blocked_until = None
    return {
        "used": used,
        "limit": DAILY_QUOTA,
        "stop_at": DAILY_LIMIT,
        "remaining": max(0, DAILY_LIMIT - used),
        "blocked_until": blocked_until,
    }


def _record_requests(conn, count: int) -> None:
    if count <= 0:
        return
    used = quota_status(conn)["used"] + count
    models.set_settings(conn, {_QUOTA_DAY: _today(), _QUOTA_USED: str(used)})


def _block_until(conn, seconds: int) -> None:
    seconds = max(1, min(seconds, MAX_RETRY_AFTER_SECONDS))
    models.set_settings(conn, {_BLOCKED_UNTIL: (_now() + timedelta(seconds=seconds)).isoformat()})


def _lookup_allowed(conn) -> str | None:
    """None when a network lookup may go ahead, else the reason it may not."""
    status = quota_status(conn)
    if status["blocked_until"]:
        return "AbuseIPDB asked us to slow down; reputation checks resume later"
    if status["remaining"] <= 0:
        return f"daily reputation-check budget used ({status['used']} of {DAILY_QUOTA})"
    return None


def parse_retry_after(raw, now: datetime | None = None) -> int:
    """Seconds to wait from a Retry-After header: delta-seconds or an HTTP-date.
    Garbage, negative or missing values fall back to the default; never raises."""
    try:
        text = str(raw).strip() if raw is not None else ""
        if not text:
            return DEFAULT_RETRY_AFTER_SECONDS
        if text.isdigit():
            if len(text) > 9:
                return MAX_RETRY_AFTER_SECONDS
            return max(1, min(int(text), MAX_RETRY_AFTER_SECONDS))
        moment = parsedate_to_datetime(text)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        seconds = int((moment - (now or _now())).total_seconds())
        return max(1, min(seconds, MAX_RETRY_AFTER_SECONDS))
    except (ValueError, TypeError, OverflowError, IndexError):
        return DEFAULT_RETRY_AFTER_SECONDS


class LookupFailure(Exception):
    def __init__(self, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after  # seconds, from a 429 response


def fetch_abuseipdb(ip: str) -> tuple[Reputation, bool]:
    """One network lookup. Touches no database; raises ``LookupFailure``.
    Returns ``(reputation, daily_limit_reached)``."""
    request = urllib.request.Request(
        _abuseipdb_url(ip),
        headers={
            "Accept": "application/json",
            "Key": config.ABUSEIPDB_API_KEY,
            "User-Agent": "HomeRadar/0.3",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10, context=https_context()) as response:  # nosec B310: fixed HTTPS host
            data = json.load(response)["data"]
            headers = getattr(response, "headers", None)
        remaining = headers.get("X-RateLimit-Remaining") if headers is not None else None
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raw = exc.headers.get("Retry-After") if exc.headers is not None else None
            retry = parse_retry_after(raw)
            raise LookupFailure("rate limited (HTTP 429)", retry_after=retry) from exc
        raise LookupFailure(f"HTTP {exc.code}") from exc
    except Exception as exc:
        raise LookupFailure(str(exc) or type(exc).__name__) from exc
    try:
        confidence = int(data.get("abuseConfidenceScore", 0))
    except (ValueError, TypeError, AttributeError) as exc:
        raise LookupFailure("unexpected response from AbuseIPDB") from exc
    detail = (
        f"{data.get('totalReports', 0)} reports; "
        f"country={data.get('countryCode') or 'unknown'}; "
        f"usage={data.get('usageType') or 'unknown'}"
    )
    result = Reputation(ip, "ip", confidence >= config.ABUSEIPDB_MIN_CONFIDENCE, confidence, SOURCE, detail)
    # X-RateLimit-Remaining 0 means out of requests for the day, whatever our own counter says.
    return result, remaining is not None and str(remaining).strip() == "0"


def _store_result(conn, result: Reputation, exhausted: bool = False) -> None:
    ttl = None if result.malicious else timedelta(hours=CLEAN_CACHE_HOURS)
    _store(conn, result, ttl)
    if exhausted:
        _block_until(conn, _seconds_until_utc_midnight())


def _seconds_until_utc_midnight() -> int:
    now = _now()
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int((midnight - now).total_seconds())


def _store_failure(conn, ip: str, failure: LookupFailure) -> Reputation:
    """Remember a failed lookup for a few minutes so it isn't retried every flush."""
    if failure.retry_after is not None:
        _block_until(conn, failure.retry_after)
    _store(
        conn,
        Reputation(ip, "ip", False, 0, FAILURE_SOURCE, f"lookup failed: {failure}"),
        timedelta(minutes=FAILURE_CACHE_MINUTES),
    )
    return _unchecked(ip, f"lookup failed: {failure}")


def _feed_hit(conn, ip: str) -> Reputation | None:
    """A known-bad entry for this IP from any imported feed or earlier lookup."""
    row = conn.execute(
        """SELECT * FROM threat_cache
           WHERE indicator = ? AND indicator_type = 'ip' AND is_malicious = 1
             AND julianday(expires_at) > julianday(?)
           ORDER BY confidence DESC LIMIT 1""",
        (ip, _now().isoformat()),
    ).fetchone()
    if not row:
        return None
    return Reputation(
        ip, "ip", True, row["confidence"], row["source"], row["detail"] or ""
    )


def cached_reputation(conn, ip: str) -> Reputation | None:
    """Everything check_ip can answer without the network, or None if a lookup is needed."""
    if not _is_public_ip(ip):
        return Reputation(
            ip, "ip", False, 0, "local", "private or non-routable address",
            checked=False, state="local",
        )
    hit = _feed_hit(conn, ip)
    if hit:
        return hit
    cached = _cached(conn, ip, "ip", SOURCE)
    if cached:
        return cached
    failed = _cached(conn, ip, "ip", FAILURE_SOURCE)
    if failed:
        return _unchecked(ip, failed.detail)
    if not config.ABUSEIPDB_API_KEY:
        return _unchecked(ip, "API key not configured")
    return None


def reputation_without_network(conn, ip: str) -> Reputation:
    """Cache-only answer; an IP that would need a lookup is reported unchecked."""
    return cached_reputation(conn, ip) or _unchecked(ip, "reputation not looked up yet")


def check_ip(conn, ip: str) -> Reputation:
    """Check a public IP. Without an API key, or once the daily budget is spent,
    return a transparent *unchecked* result rather than pretending it is clean."""
    answer = cached_reputation(conn, ip)
    if answer is not None:
        return answer
    reason = _lookup_allowed(conn)
    if reason:
        return _unchecked(ip, reason)
    try:
        result, exhausted = fetch_abuseipdb(ip)
    except LookupFailure as failure:
        logger.warning("AbuseIPDB lookup failed for %s: %s", ip, failure)
        _record_requests(conn, 1)
        return _store_failure(conn, ip, failure)
    _record_requests(conn, 1)
    _store_result(conn, result, exhausted)
    return result


def prefetch(ips, conn_factory) -> dict[str, Reputation]:
    """Look up many IPs with no database transaction open during the network calls.

    Reads the cache and quota in one short connection, does the (bounded, at most
    the remaining daily budget) lookups with none open, then writes everything in
    a second short connection. Returns the fresh results by IP; check_ip then
    answers from the cache.
    """
    with conn_factory() as conn:
        todo = [ip for ip in sorted(set(ips)) if cached_reputation(conn, ip) is None]
        if not todo or _lookup_allowed(conn):
            return {}
        todo = todo[: quota_status(conn)["remaining"]]
    outcomes: list[tuple[str, tuple[Reputation, bool] | LookupFailure]] = []
    for ip in todo:
        try:
            outcomes.append((ip, fetch_abuseipdb(ip)))
        except LookupFailure as failure:
            logger.warning("AbuseIPDB lookup failed for %s: %s", ip, failure)
            outcomes.append((ip, failure))
            if failure.retry_after is not None:
                break  # rate limited: stop hammering the API
    fresh: dict[str, Reputation] = {}
    with conn_factory() as conn:
        _record_requests(conn, len(outcomes))
        for ip, outcome in outcomes:
            if isinstance(outcome, LookupFailure):
                fresh[ip] = _store_failure(conn, ip, outcome)
            else:
                _store_result(conn, *outcome)
                fresh[ip] = outcome[0]
    return fresh


def cache_feed_indicators(
    conn,
    indicators: set[str],
    *,
    indicator_type: str,
    source: str,
    confidence: int = 100,
    detail: str = "community threat feed",
) -> int:
    """Import known-bad indicators from a curated local or downloaded feed."""
    for indicator in indicators:
        _store(
            conn,
            Reputation(indicator, indicator_type, True, confidence, source, detail),
        )
    return len(indicators)
