"""Running totals since Home Radar was set up ("Since you started").

``traffic_logs`` only reaches back as far as the household keeps history, so counting
its rows makes the lifetime numbers shrink every night. ``lifetime_totals`` (one row)
holds what was already counted and the id of the last row that is in it. The number a
family sees is always *stored totals + rows after that id*.

The totals and the id move forward in the same transaction, so a crash or a restart can
neither lose nor repeat a row. Rows are counted before they may be pruned or erased, and
a backup carries the totals together with the rows they belong to. Only counts are kept:
no website, device or person.

Simulated rows never enter the stored totals; the demo counts them live, because seeding
the demo again replaces them.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from backend import config
from backend.db.blockstats import OTHER, SIMULATED_REASONS, THREAT, TRACKER, classify_block, legacy_category

BATCH_ROWS = 20_000
BATCH_PAUSE_SECONDS = 0.01

# An old computer with a flat clock battery starts in 1970 until it has asked the
# internet for the time. Nothing it wrote in that minute may become "the first day".
_EARLIEST_BELIEVABLE = datetime(2020, 1, 1, tzinfo=timezone.utc)

_NOT_SIMULATED = f"COALESCE(threat_reason, '') NOT IN ({','.join('?' * len(SIMULATED_REASONS))})"
_SIMULATED = f"threat_reason IN ({','.join('?' * len(SIMULATED_REASONS))})"


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    parsed = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return parsed if parsed >= _EARLIEST_BELIEVABLE else None


def _count(conn, where: str, params: tuple) -> dict[str, int]:
    """Lookups and blocks among the matching rows. ``where`` is a trusted constant."""
    counts = {THREAT: 0, TRACKER: 0, OTHER: 0}
    counts["lookups"] = conn.execute(
        f"SELECT COUNT(domain) FROM traffic_logs WHERE {where}", params  # nosec B608
    ).fetchone()[0]
    for domain, category, reason, n in conn.execute(
        f"""SELECT domain, block_category,
                   CASE WHEN block_category IS NULL THEN threat_reason END AS reason, COUNT(*)
            FROM traffic_logs WHERE was_blocked = 1 AND {where}
            GROUP BY domain, block_category, reason""",  # nosec B608
        params,
    ):
        counts[classify_block(category or legacy_category(domain, reason), domain)] += n
    return counts


def _stored(conn):
    conn.execute("INSERT OR IGNORE INTO lifetime_totals (id) VALUES (1)")
    return conn.execute(
        "SELECT threats, trackers, other_blocked, lookups, first_at, counted_through_id "
        "FROM lifetime_totals WHERE id = 1"
    ).fetchone()


def _advance(conn) -> bool:
    """Count the next batch into the totals, in the caller's transaction."""
    counted = _stored(conn)[5]
    last = conn.execute(
        "SELECT MAX(id) FROM (SELECT id FROM traffic_logs WHERE id > ? ORDER BY id LIMIT ?)",
        (counted, BATCH_ROWS),
    ).fetchone()[0]
    if last is None:
        return False
    new = _count(conn, f"id > ? AND id <= ? AND {_NOT_SIMULATED}", (counted, last, *SIMULATED_REASONS))
    conn.execute(
        """UPDATE lifetime_totals SET threats = threats + ?, trackers = trackers + ?,
               other_blocked = other_blocked + ?, lookups = lookups + ?,
               counted_through_id = ?, updated_at = ?
           WHERE id = 1""",
        (new[THREAT], new[TRACKER], new[OTHER], new["lookups"], last,
         datetime.now(timezone.utc).isoformat()),
    )
    return True


def _first_sign(conn) -> datetime | None:
    """The oldest trace still stored: a device, an event, a lookup, the setup, or the
    first day remembered from before those were pruned."""
    setup = conn.execute("SELECT updated_at FROM settings WHERE key = 'setup_complete'").fetchone()
    stored = conn.execute("SELECT first_at FROM lifetime_totals WHERE id = 1").fetchone()
    floor = _EARLIEST_BELIEVABLE.isoformat()
    candidates = [setup[0] if setup else None, stored[0] if stored else None]
    for table, column in (("devices", "first_seen"), ("events", "created_at"), ("traffic_logs", "created_at")):
        candidates.append(conn.execute(
            f"SELECT MIN({column}) FROM {table} WHERE {column} >= ?", (floor,)  # nosec B608
        ).fetchone()[0])
    return min((p for p in map(_parse, candidates) if p is not None), default=None)


def _remember_first_day(conn) -> None:
    first = _first_sign(conn)
    if first is not None:
        conn.execute("UPDATE lifetime_totals SET first_at = ? WHERE id = 1", (first.isoformat(),))


def count_now(conn) -> int:
    """Count every row into the totals within the caller's transaction, and return the
    last id counted. For callers about to delete rows they hold in that transaction."""
    while _advance(conn):
        pass
    _remember_first_day(conn)
    return _stored(conn)[5]


def roll_up(conn) -> int:
    """Like :func:`count_now`, in short transactions, so that DNS logging never waits
    long, not even on the first pass over millions of rows."""
    while True:
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            more = _advance(conn)
            if not more:
                _remember_first_day(conn)
                counted = _stored(conn)[5]
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        if not more:
            return counted
        time.sleep(BATCH_PAUSE_SECONDS)


def totals(conn) -> dict:
    """``threats``, ``trackers``, ``other_blocked``, ``lookups`` and ``first_at`` (UTC
    datetime or None) since the start. Read-only: a page view never writes."""
    row = conn.execute(
        "SELECT threats, trackers, other_blocked, lookups, counted_through_id FROM lifetime_totals WHERE id = 1"
    ).fetchone() or (0, 0, 0, 0, 0)
    parts = [_count(conn, f"id > ? AND {_NOT_SIMULATED}", (row[4], *SIMULATED_REASONS))]
    if config.DEMO_MODE_ENABLED:
        parts.append(_count(conn, _SIMULATED, SIMULATED_REASONS))
    return {
        "threats": row[0] + sum(p[THREAT] for p in parts),
        "trackers": row[1] + sum(p[TRACKER] for p in parts),
        "other_blocked": row[2] + sum(p[OTHER] for p in parts),
        "lookups": row[3] + sum(p["lookups"] for p in parts),
        "first_at": _first_sign(conn),
    }
