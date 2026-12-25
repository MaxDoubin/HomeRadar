"""The Linux installer runs as root next to files an attacker may have written."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = (ROOT / "scripts/setup.sh").read_text()

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the installer is for Linux")


def test_root_never_writes_into_the_service_users_folder():
    """A planted link there would make root overwrite, or give away, any file."""
    lines = [line.strip() for line in SCRIPT.splitlines() if not line.strip().startswith("#")]
    writers = [line for line in lines if re.search(r"\b(cp|mv|rm|chown|chmod|mkdir|touch)\b", line)
               and re.search(r"backup_dir|db_copy|data_root", line)]
    assert writers and all(line.startswith("as_service ") for line in writers), writers


def _part(start: str, end: str) -> str:
    return SCRIPT[SCRIPT.index(start):SCRIPT.index(end, SCRIPT.index(start))]


def _run(body: str, data: Path, tmp_path: Path) -> None:
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    runuser = fake / "runuser"
    runuser.write_text('#!/bin/sh\nshift 3\nexec "$@"\n')  # drop: -u <user> --
    runuser.chmod(0o755)
    subprocess.run(
        ["bash", "-euo", "pipefail", "-c", f'service_user=homeradar data_root="$1"\n{body}', "_", str(data)],
        check=True, env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"},
    )


def test_upgrade_copies_the_database_and_keeps_the_newest_three(tmp_path):
    data = tmp_path / "data"
    (data / "backups").mkdir(parents=True)
    (data / "homeradar.db").write_text("live")
    (data / "homeradar.db-wal").write_text("log")
    for age in range(1, 6):
        for suffix in ("", "-wal"):
            old = data / "backups" / f"pre-upgrade-2025010{6 - age}-120000.db{suffix}"  # 1 is the newest
            old.write_text("x")
            # The date in the name decides: copying keeps the time the database last changed.
            os.utime(old, (1_000_000 + age, 1_000_000 + age))
    daily = data / "backups" / "homeradar-20260101T000000Z.db"
    daily.write_text("daily")
    helper = _part("keep_upgrade_copies=", "# How long") + _part("as_service() {", "\n") + "\n"
    _run(helper + _part('if [[ -f "${data_root}/homeradar.db" ]]; then\n  backup_dir=', "\nunit_copies="), data, tmp_path)
    _run(helper + _part('if [[ -d "${data_root}/backups" ]]', "\n# ---"), data, tmp_path)
    left = sorted(p.name for p in (data / "backups").iterdir())
    new = [n for n in left if n.startswith("pre-upgrade-") and "-2025010" not in n]
    assert len(new) == 2 and new[1] == new[0] + "-wal"
    assert (data / "backups" / new[0]).read_text() == "live"
    assert left == sorted([daily.name, *new, *(f"pre-upgrade-2025010{6 - a}-120000.db{s}" for a in (1, 2) for s in ("", "-wal"))])
