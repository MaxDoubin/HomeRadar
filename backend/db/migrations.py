"""Ordered, additive schema migrations tracked with ``PRAGMA user_version``.

``schema.sql`` stays the baseline (version 1: every ``CREATE TABLE IF NOT
EXISTS`` plus the legacy ``ALTER TABLE ADD COLUMN`` steps). Future changes that
``IF NOT EXISTS`` cannot express are appended to ``MIGRATIONS`` as
``(version, callable)``. Each pending step runs inside one transaction together
with its ``user_version`` bump, so a failed step leaves the database untouched.
"""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone

Migration = tuple[int, Callable[[sqlite3.Connection], None]]

# Append new steps here with strictly increasing version numbers (> 1).
MIGRATIONS: list[Migration] = []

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
    with closing(sqlite3.connect(target)) as destination:
        conn.backup(destination)
    try:  # the copy holds pairing secrets: owner-only
        os.chmod(target, 0o600)
    except OSError:
        pass


def apply_migrations(conn: sqlite3.Connection, db_path: str | None = None) -> int:
    """Bring ``conn``'s database to ``SCHEMA_VERSION``; returns the final version.

    A database written by a newer release raises ``SchemaTooNewError`` instead of
    being silently downgraded. Before the first real (version > baseline) step
    runs, a copy of the database is written to ``<db>.pre-v<N>.bak`` when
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
        if not backed_up:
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
