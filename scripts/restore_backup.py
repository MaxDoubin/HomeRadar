#!/usr/bin/env python3
"""Restore a Home Radar database backup. Stop the appliance first.

    sudo python3 scripts/restore_backup.py /path/to/homeradar-20260101T000000000000Z.db
    sudo python3 scripts/restore_backup.py BACKUP --dry-run     # validate only
    sudo python3 scripts/restore_backup.py BACKUP --db /data/homeradar.db --yes

The backup is validated (integrity_check, expected tables, schema version) and
the current database is copied to ``pre-restore/`` before it is replaced. Backups
made by Home Radar 1.x work too: 2.0 upgrades them on its next start.

The live database is ``--db``, else ``HOMERADAR_DB_PATH``, else the path in
``/etc/homeradar/homeradar.env`` (a native install), else this checkout's ``data/``.
"""
from __future__ import annotations

import argparse
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import config  # noqa: E402
from backend.maintenance import RestoreError, restore_backup, validate_backup_for_restore  # noqa: E402

NATIVE_ENV_FILE = Path("/etc/homeradar/homeradar.env")


def native_settings(env_file: Path = NATIVE_ENV_FILE) -> dict[str, str]:
    """``KEY=value`` lines of the systemd environment file; empty when there is none."""
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {}
    pairs = (line.strip().split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#"))
    return {key.strip(): value.strip().strip("\"'") for key, value in pairs}


def live_database(env_file: Path = NATIVE_ENV_FILE) -> str:
    if "HOMERADAR_DB_PATH" in os.environ:
        return config.DB_PATH
    return native_settings(env_file).get("HOMERADAR_DB_PATH") or config.DB_PATH


def is_running(port: str | int) -> bool:
    """True when a Home Radar answers on this computer. Swapping the file under it loses data."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=3) as response:
            return "X-HomeRadar-API-Version" in response.headers
    except urllib.error.HTTPError as error:
        return "X-HomeRadar-API-Version" in error.headers
    except (OSError, ValueError):
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("backup", type=Path, help="backup .db file to restore")
    parser.add_argument("--db", default=None, help="live database path (default: found as described above)")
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
    try:
        target = args.db or live_database()
        port = os.environ.get("HOMERADAR_API_PORT") or native_settings().get("HOMERADAR_API_PORT") or config.API_PORT
    except PermissionError:
        print(f"Cannot read {NATIVE_ENV_FILE}. Run this command again with sudo.", file=sys.stderr)
        return 3
    if args.db is None and is_running(port):
        print(
            "Home Radar is still running. Stop it first (sudo systemctl stop homeradar, "
            "docker stop homeradar, or quit the desktop app), then run this again.",
            file=sys.stderr,
        )
        return 4
    if not args.yes:
        try:
            answer = input(f"Replace {target} with this backup? The appliance must be stopped. [y/N] ")
        except EOFError:  # no terminal: never proceed without an explicit --yes
            answer = ""
        if answer.strip().lower() not in {"y", "yes"}:
            print("Cancelled.")
            return 1
    try:
        result = restore_backup(args.backup, target)
    except (RestoreError, OSError) as exc:
        print(f"Restore failed: {exc}", file=sys.stderr)
        return 3
    print(f"Restored to {result['restored_to']}.")
    if result["pre_restore_copy"]:
        print(f"Previous database saved at {result['pre_restore_copy']}.")
    print("Start Home Radar again. Backups do not hold pairing keys, so phones and other browsers")
    print("must pair once more: the start-up log shows a PAIRING CODE that works for 30 minutes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
