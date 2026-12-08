"""Honest blocklist state for the API and UI (Group A).

Every path yields exactly one of ``never_downloaded``, ``updating``, ``ready`` or
``failed`` so a client never has to show an open-ended "loading" spinner.
"""
from __future__ import annotations

import re
import threading
import urllib.parse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator

from backend import config
from backend.dns.blocklists import UpdateResult, record_update_results

NEVER_DOWNLOADED = "never_downloaded"
UPDATING = "updating"
READY = "ready"
FAILED = "failed"

MAX_ERROR_LENGTH = 200

_lock = threading.Lock()
_updating_depth = 0

_URL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://[^\s'\"<>)]+")
_CREDENTIAL_RE = re.compile(r"[^\s/@:]+:[^\s/@]+@")
_PATH_RE = re.compile(r"(?:[A-Za-z]:\\[^\s'\"<>]+|(?<![\w:])/(?:[\w.\-~]+/)+[\w.\-~]*)")


def is_updating() -> bool:
    with _lock:
        return _updating_depth > 0


@contextmanager
def updating() -> Iterator[None]:
    """Mark a blocklist download as in progress for the duration of the block."""
    global _updating_depth
    with _lock:
        _updating_depth += 1
    try:
        yield
    finally:
        with _lock:
            _updating_depth -= 1


def _url_host(match: re.Match) -> str:
    try:
        host = urllib.parse.urlsplit(match.group(0)).hostname
    except ValueError:
        host = None
    return host or "the blocklist server"


def sanitize_error(message: str | None) -> str | None:
    """Make an error safe to show: no credentials, URL paths, traces or file paths."""
    if not message:
        return None
    text = str(message).strip()
    if "Traceback (most recent call last)" in text:
        text = "The update failed unexpectedly."
    text = text.splitlines()[0] if text else text
    text = _URL_RE.sub(_url_host, text)
    text = re.sub(r"\?\S*", "", text)  # query strings on scheme-less URLs (tokens)
    text = re.sub(
        r"(?i)\b(authorization|bearer|token|api[_-]?key|secret|password)\b\s*[:=]?\s*(?:(?:bearer|basic)\s+)?\S+",
        r"\1 <hidden>",
        text,
    )
    text = _CREDENTIAL_RE.sub("", text)
    text = _PATH_RE.sub("<path>", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > MAX_ERROR_LENGTH:
        text = text[: MAX_ERROR_LENGTH - 1].rstrip() + "…"
    return text or None


def safe_source(source: str) -> str:
    """A source URL without credentials, query string or fragment."""
    try:
        parts = urllib.parse.urlsplit(source)
        if parts.hostname:
            netloc = parts.hostname + (f":{parts.port}" if parts.port else "")
            return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    except ValueError:
        pass
    return sanitize_error(source) or "unknown source"


def record_failure(conn, sources: list[str], exc: BaseException) -> None:
    """Record that an update crashed outside per-source handling (e.g. disk write)."""
    message = "The blocklist update failed unexpectedly. We'll try again later."
    record_results(
        conn, [UpdateResult(source, 0, "error", message, message) for source in sources]
    )


def record_results(conn, results: list[UpdateResult]) -> list[UpdateResult]:
    """Persist update results with sanitized errors and per-source last_success_at.

    A failing source keeps the ``last_success_at`` it had before. Returns the
    sanitized results, which are what callers should report to clients.
    """
    stored = [
        UpdateResult(
            safe_source(result.source),
            result.domain_count,
            result.status,
            sanitize_error(result.friendly_error or result.error) if result.status != "ok" else None,
            sanitize_error(result.friendly_error),
        )
        for result in results
    ]
    record_update_results(conn, stored)
    now = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        "UPDATE blocklist_metadata SET last_success_at = ? WHERE source = ?",
        [(now, result.source) for result in stored if result.status == "ok"],
    )
    return [
        UpdateResult(
            kept.source,
            kept.domain_count,
            kept.status,
            sanitize_error(original.error),
            kept.friendly_error,
        )
        for kept, original in zip(stored, results, strict=True)
    ]


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _category_only_sources() -> set[str]:
    """Stored source keys of category lists that are not also community lists."""
    from backend.dns import category_lists

    community = {safe_source(url) for url in config.BLOCKLIST_URLS}
    return {
        safe_source(source.url)
        for sources in category_lists.SOURCES.values()
        for source in sources
    } - community


def blocklist_status(conn, domain_count: int | None = None) -> dict:
    """The blocklist state: one of four explicit states plus supporting detail."""
    if domain_count is None:
        from backend.services import blocklists

        domain_count = blocklists.count
    # blocklist_metadata also holds the per-category lists (Group B); those have their
    # own status under /dns/categories and must not make the community list look
    # failed (or downloaded) when it is not.
    category_only = _category_only_sources()
    rows = [
        dict(row) for row in conn.execute(
            "SELECT * FROM blocklist_metadata ORDER BY source"
        ).fetchall()
        if row["source"] not in category_only
    ]
    sources = []
    for row in rows:
        ok = row["status"] == "ok"
        last_success = row.get("last_success_at") or (row["updated_at"] if ok else None)
        sources.append({
            "source": row["source"],
            "url": row["source"],
            "status": READY if ok else FAILED,
            "domain_count": row["domain_count"],
            "last_success_at": last_success,
            "last_error": None if ok else sanitize_error(row.get("error")),
        })
    successes = [s["last_success_at"] for s in sources if s["last_success_at"]]
    last_success_at = max(successes, key=lambda v: _parse(v) or datetime.min.replace(tzinfo=timezone.utc)) if successes else None
    errors = [s["last_error"] for s in sources if s["status"] == FAILED]
    last_error = next((e for e in errors if e), None)
    if rows and not errors:
        last_error = None

    if is_updating():
        state = UPDATING
    elif domain_count > 0:
        state = READY
    elif rows:
        state = FAILED
        last_error = last_error or "No blocklist domains are loaded."
    else:
        state = NEVER_DOWNLOADED
    if state == READY and not errors:
        last_error = None

    last_dt = _parse(last_success_at)
    stale = bool(
        last_dt
        and datetime.now(timezone.utc) - last_dt
        > timedelta(hours=2 * max(1, config.BLOCKLIST_UPDATE_HOURS))
    )
    return {
        "state": state,
        "domain_count": domain_count,
        "last_success_at": last_success_at,
        "last_error": last_error,
        "stale": stale,
        "auto_update": bool(config.BLOCKLIST_AUTO_UPDATE),
        "sources": sources,
    }
