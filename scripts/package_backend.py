#!/usr/bin/env python3
"""Freeze the backend with PyInstaller and lay out ``desktop/resources/``.

desktop/build.sh and .github/workflows/desktop.yml both call this, so there is one list
of the files a packaged Home Radar needs. Build the dashboard first (``npm run build`` in
frontend/) and run it with a Python that has backend/requirements.txt and pyinstaller:

    python scripts/package_backend.py
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "homeradar-backend"

# Files the backend opens next to its own modules; PyInstaller only finds Python code.
# tests/test_packaging.py fails when a data file in backend/ is missing from this list.
BACKEND_DATA = (
    "backend/db/schema.sql",
    "backend/discovery/data/oui_vendors.json",
)
# Folders the backend serves from beside its executable (config.BASE_DIR when frozen).
SERVED = ("frontend/dist", "kiosk")
SERVED_IF_THERE = ("my",)


def pyinstaller_command(work: Path) -> list[str]:
    command = [
        sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "--onefile", "--name", NAME,
        "--distpath", str(work / "dist"), "--workpath", str(work / "build"), "--specpath", str(work),
        # Bedtimes need the time zone database, which Windows and small Linux systems lack.
        "--collect-all", "tzdata",
        # Feature files and their routes are only named in text, which PyInstaller cannot see.
        "--collect-submodules", "backend.features", "--collect-submodules", "backend.api",
    ]
    for item in BACKEND_DATA:
        command += ["--add-data", f"{ROOT / item}{os.pathsep}{Path(item).parent.as_posix()}"]
    return [*command, str(ROOT / "backend" / "main.py")]


def package(resources: Path, work: Path) -> Path:
    for item in SERVED:
        if not (ROOT / item).is_dir():
            raise SystemExit(f"{item} is missing. Build the dashboard first: cd frontend && npm ci && npm run build")
    subprocess.run(pyinstaller_command(work), cwd=ROOT, check=True)
    built = work / "dist" / (f"{NAME}.exe" if os.name == "nt" else NAME)
    if not built.is_file():
        raise SystemExit(f"PyInstaller did not produce {built}")
    shutil.rmtree(resources, ignore_errors=True)
    for item in (*SERVED, *(item for item in SERVED_IF_THERE if (ROOT / item).is_dir())):
        shutil.copytree(ROOT / item, resources / item)
    executable = resources / built.name
    shutil.copy2(built, executable)
    executable.chmod(0o755)
    return executable


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--resources", type=Path, default=ROOT / "desktop" / "resources")
    parser.add_argument("--work", type=Path, default=ROOT / "build", help="PyInstaller's working folder")
    args = parser.parse_args()
    executable = package(args.resources.resolve(), args.work.resolve())
    print(f"Packaged {executable} ({executable.stat().st_size // 1_000_000} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
