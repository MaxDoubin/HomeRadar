#!/usr/bin/env python3
"""Restore a Home Radar database backup. Stop the appliance first.

    python scripts/restore_backup.py /path/to/homeradar-20260101T000000000000Z.db
    python scripts/restore_backup.py BACKUP --dry-run     # validate only
    python scripts/restore_backup.py BACKUP --db /data/homeradar.db --yes

The backup is validated (integrity_check, expected tables, schema version) and
the current database is copied to ``pre-restore/`` before it is replaced.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import config  # noqa: E402
from backend.maintenance import RestoreError, restore_backup, validate_backup_for_restore  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("backup", type=Path, help="backup .db file to restore")
    parser.add_argument("--db", default=config.DB_PATH, help=f"live database path (default: {config.DB_PATH})")
    parser.add_argument("--dry-run", action="store_true", help="validate the backup and exit")
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    args = parser.parse_args(argv)

    try:
        info = validate_backup_for_restore(args.backup)
    except RestoreError as exc:
        print(f"Backup rejected: {exc}", file=sys.stderr)
        return 2
    print(f"Backup OK (schema version {info['schema_version']}, {len(info['tables'])} tables).")
    if args.dry_run:
        return 0
    if not args.yes:
        try:
            answer = input(f"Replace {args.db} with this backup? The appliance must be stopped. [y/N] ")
        except EOFError:  # no terminal: never proceed without an explicit --yes
            answer = ""
        if answer.strip().lower() not in {"y", "yes"}:
            print("Cancelled.")
            return 1
    try:
        result = restore_backup(args.backup, args.db)
    except (RuntimeError, OSError, sqlite3.Error) as exc:
        print(f"Restore failed: {exc}", file=sys.stderr)
        return 3
    print(f"Restored to {result['restored_to']}.")
    if result["pre_restore_copy"]:
        print(f"Previous database saved at {result['pre_restore_copy']}.")
    if result["email_password_needed"]:
        print(
            "Backups never contain your email password. Type it again in the dashboard "
            "(Settings, Weekly email); weekly emails stay paused until then."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
