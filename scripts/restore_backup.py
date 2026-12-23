#!/usr/bin/env python3
"""Restore a Home Radar database backup. Stop the appliance first.

    sudo python3 scripts/restore_backup.py /path/to/homeradar-20260101T000000000000Z.db
    sudo python3 scripts/restore_backup.py BACKUP --dry-run     # validate only
    sudo python3 scripts/restore_backup.py BACKUP --db /data/homeradar.db --yes

docs/INSTALL.md, "Restoring a backup", has the full steps for each kind of install.

The backup is validated (integrity_check, expected tables, schema version) and
the current database is copied to ``pre-restore/`` before it is replaced. Backups
made by Home Radar 1.x work too: 2.0 upgrades them on its next start.

The live database is ``--db``, else ``HOMERADAR_DB_PATH``, else the path in
``/etc/homeradar/homeradar.env`` (a native install), else this checkout's ``data/``.
Started with sudo, the script works as the owner of that folder, not as root.
"""
from __future__ import annotations

import argparse
import contextlib
import errno
import os
import shutil
import sqlite3
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Iterator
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


@contextlib.contextmanager
def as_owner_of(folder: Path, backup: Path) -> Iterator[Path]:
    """Stop being root before touching ``folder``; yields a backup its owner can read.

    The service owns its data folder. As root, a link that something planted in there
    could make this script overwrite, or give away, any file on the computer. As the
    owner it can only reach what the service can reach anyway.
    """
    while not folder.exists():
        folder = folder.parent
    owner = folder.stat()
    if sys.platform == "win32" or os.geteuid() != 0 or owner.st_uid == 0:
        yield backup
        return
    # Open the backup first: it may lie in a home folder that the service cannot look into.
    # One inside the data folder must do without: it could be a link to a secret of root's.
    names = [] if folder in backup.absolute().parents else [backup, Path(f"{backup}-wal")]
    with contextlib.ExitStack() as stack:
        files = [stack.enter_context(open(name, "rb")) for name in names if name.exists()]
        os.umask(0o077)
        os.setgroups([])
        os.setgid(owner.st_gid)
        os.setuid(owner.st_uid)
        if not files or os.access(backup, os.R_OK):
            yield backup
            return
        with tempfile.TemporaryDirectory(prefix=".restore-", dir=folder) as private:
            for source, name in zip(files, names, strict=False):
                with open(Path(private, name.name), "xb") as target:
                    shutil.copyfileobj(source, target)
            yield Path(private, backup.name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("backup", type=Path, help="backup .db file to restore")
    parser.add_argument("--db", default=None, help="live database path (default: found as described above)")
    parser.add_argument("--dry-run", action="store_true", help="validate the backup and exit")
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    parser.add_argument(
        "--ignore-running", action="store_true",
        help="restore although a Home Radar answers on this computer (only if it uses another database)",
    )
    args = parser.parse_args(argv)

    with_sudo = sys.platform != "win32" and os.geteuid() == 0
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
    if not args.ignore_running and is_running(port):
        print(
            "Home Radar is still running. Stop it first (sudo systemctl stop homeradar, "
            "docker stop homeradar, or quit the desktop app), then run this again. If it uses "
            "another database than this one, add --ignore-running.",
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
        with as_owner_of(Path(target).absolute().parent, args.backup) as backup:
            result = restore_backup(backup, target)
    except PermissionError as exc:
        print(f"Restore failed: {exc}", file=sys.stderr)
        print(
            "Some files in the data folder do not belong to Home Radar. On a native install, hand them "
            "back with: sudo chown -R homeradar: /var/lib/homeradar" if with_sudo
            else "Run this command again with sudo.",
            file=sys.stderr,
        )
        return 3
    except (RuntimeError, OSError, sqlite3.Error) as exc:
        print(f"Restore failed: {exc}", file=sys.stderr)
        if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL or getattr(exc, "errno", None) == errno.ENOSPC:
            print(
                "Your current data was not changed. A restore needs free space for about two more copies "
                "of the database: make room on this disk, then run this again.",
                file=sys.stderr,
            )
        return 3
    print(f"Restored to {result['restored_to']}.")
    if result["pre_restore_copy"]:
        print(f"Previous database saved at {result['pre_restore_copy']}.")
    print("Start Home Radar again. Backups do not hold pairing keys, so phones and other browsers")
    print("must pair once more: the start-up log shows a PAIRING CODE that works for 30 minutes.")
    if result["email_password_needed"]:
        print("Backups do not hold your email password either. Type it again in the dashboard")
        print("(Settings, Weekly email) so Home Radar can send email.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
