"""Ordered, additive schema migrations tracked with ``PRAGMA user_version``.

``schema.sql`` stays the baseline (version 1: every ``CREATE TABLE IF NOT
EXISTS`` plus the legacy ``ALTER TABLE ADD COLUMN`` steps). Future changes that
``IF NOT EXISTS`` cannot express are appended to ``MIGRATIONS`` as
``(version, callable)``. Each pending step runs inside one transaction together
with its ``user_version`` bump, so a failed step leaves the database untouched.

A step that has to touch many old rows must not do it there: one long transaction would
keep an old laptop from starting. It leaves a bookmark in ``settings`` instead, and
``continue_backfills`` works through the rows in short transactions: briefly at start
(enough for most homes) and then in the maintenance loop.
"""
from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone

Migration = tuple[int, Callable[[sqlite3.Connection], None]]

# Rows with a lower traffic_logs.id may still need a block_category. Newest first, so the
# numbers people look at (today, this week) are right within the first moments.
CATEGORY_BOOKMARK = "backfill_block_category_below_id"
BACKFILL_BATCH_ROWS = 5000
BACKFILL_PAUSE_SECONDS = 0.01


def _label_old_blocks(conn: sqlite3.Connection) -> None:
    """label lookups blocked before 2.0 with why they were blocked"""
    newest = conn.execute("SELECT MAX(id) FROM traffic_logs").fetchone()[0]
    if newest is not None:
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
            (CATEGORY_BOOKMARK, str(newest + 1), datetime.now(timezone.utc).isoformat()),
        )


# Append new steps here with strictly increasing version numbers (> 1).
MIGRATIONS: list[Migration] = [
    (2, _label_old_blocks),
]
# Steps that only add something and lose nothing. They need no copy of the whole database
# first, which on an old disk with years of history takes minutes and as much free space.
ADDITIVE_STEPS = {_label_old_blocks}

BASELINE_VERSION = 1
SCHEMA_VERSION = max([BASELINE_VERSION, *(version for version, _ in MIGRATIONS)])


def get_user_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


class SchemaTooNewError(RuntimeError):
    """The database was written by a newer release; refuse to open it."""


def _record(conn: sqlite3.Connection, version: int, description: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO schema_version (version, applied_at, description) VALUES (?, ?, ?)",
        (version, datetime.now(timezone.utc).isoformat(), description),
    )


def _pre_migration_backup(conn: sqlite3.Connection, db_path: str | None, current: int) -> None:
    if not db_path:
        return
    target = f"{db_path}.pre-v{current}.bak"
    try:  # the copy holds pairing secrets: owner-only, before the first byte is written
        os.close(os.open(target, os.O_CREAT | os.O_WRONLY, 0o600))
        os.chmod(target, 0o600)
    except OSError:
        pass
    with closing(sqlite3.connect(target)) as destination:
        conn.backup(destination)


def apply_migrations(conn: sqlite3.Connection, db_path: str | None = None) -> int:
    """Bring ``conn``'s database to ``SCHEMA_VERSION``; returns the final version.

    A database written by a newer release raises ``SchemaTooNewError`` instead of
    being silently downgraded. Before the first step that is not in
    ``ADDITIVE_STEPS`` runs, a copy of the database is written to ``<db>.pre-v<N>.bak`` when
    ``db_path`` is given.
    """
    current = get_user_version(conn)
    if current > SCHEMA_VERSION:
        raise SchemaTooNewError(
            f"database schema version {current} is newer than this release supports ({SCHEMA_VERSION})"
        )
    if current < BASELINE_VERSION:
        conn.execute(f"PRAGMA user_version = {BASELINE_VERSION}")
        current = BASELINE_VERSION
    _record(conn, BASELINE_VERSION, "baseline schema")
    conn.commit()
    backed_up = False
    for version, step in sorted(MIGRATIONS, key=lambda item: item[0]):
        if version <= current:
            continue
        if not backed_up and step not in ADDITIVE_STEPS:
            _pre_migration_backup(conn, db_path, current)
            backed_up = True
        try:
            conn.execute("BEGIN IMMEDIATE")
            step(conn)
            _record(conn, version, getattr(step, "__doc__", None) or step.__name__)
            conn.execute(f"PRAGMA user_version = {int(version)}")
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        current = version
    return current


def _label_batch(conn: sqlite3.Connection) -> bool:
    """Label one batch and move the bookmark, in one transaction. False when done."""
    from backend.db.blockstats import legacy_category

    conn.commit()
    saved = conn.execute("SELECT value FROM settings WHERE key = ?", (CATEGORY_BOOKMARK,)).fetchone()
    if saved is None:
        return False
    below = int(saved[0]) if str(saved[0]).isdigit() else 0
    start = conn.execute(
        "SELECT MIN(id) FROM (SELECT id FROM traffic_logs WHERE id < ? ORDER BY id DESC LIMIT ?)",
        (below, BACKFILL_BATCH_ROWS),
    ).fetchone()[0]
    labels: list[tuple[str, int]] = []
    if start is not None:
        # "+" keeps SQLite on the short id range; the category index would visit every
        # allowed lookup ever made, because those have no category either.
        labels = [
            (legacy_category(domain, reason), row_id)
            for row_id, domain, reason in conn.execute(
                """SELECT id, domain, threat_reason FROM traffic_logs
                   WHERE id >= ? AND id < ? AND was_blocked = 1 AND +block_category IS NULL""",
                (start, below),
            )
        ]
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.executemany(
            "UPDATE traffic_logs SET block_category = ? WHERE id = ? AND block_category IS NULL", labels
        )
        if start is None:
            conn.execute("DELETE FROM settings WHERE key = ?", (CATEGORY_BOOKMARK,))
        else:
            conn.execute("UPDATE settings SET value = ? WHERE key = ?", (str(start), CATEGORY_BOOKMARK))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return start is not None


def continue_backfills(conn: sqlite3.Connection, budget_seconds: float | None = None) -> bool:
    """Work through old rows a step left behind; True when nothing is left.

    Stops after ``budget_seconds``. Safe to interrupt at any moment, and to call again
    after a restart or on a restored backup: the bookmark lives in the database.
    """
    deadline = None if budget_seconds is None else time.monotonic() + budget_seconds
    while _label_batch(conn):
        if deadline is not None and time.monotonic() >= deadline:
            return False
        time.sleep(BACKFILL_PAUSE_SECONDS)
    return True
