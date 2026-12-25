#!/usr/bin/env python3
"""Fail if any shipped version identifier disagrees with the root VERSION file.

Usage: python3 scripts/check_version.py [--tag v2.0.0]
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def json_version(rel: str, lock: bool = False) -> list[tuple[str, str]]:
    data = json.loads(read(rel))
    found = [(f"{rel} version", data["version"])]
    if lock:
        found.append((f"{rel} packages[''].version", data["packages"][""]["version"]))
    return found


def regex_version(rel: str, pattern: str, label: str) -> list[tuple[str, str]]:
    match = re.search(pattern, read(rel), re.MULTILINE)
    return [(f"{rel} {label}", match.group(1) if match else "<not found>")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tag", help="release tag that must be 'v' followed by VERSION")
    args = parser.parse_args(argv)
    expected = read("VERSION").strip()
    found: list[tuple[str, str]] = []
    found += json_version("desktop/package.json")
    found += json_version("desktop/package-lock.json", lock=True)
    found += json_version("frontend/package.json")
    found += json_version("frontend/package-lock.json", lock=True)
    found += regex_version("backend/main.py", r'FastAPI\([^)]*?version="([^"]+)"', "FastAPI version")
    found += regex_version("mobile/android/app/build.gradle.kts", r'versionName\s*=\s*"([^"]+)"', "versionName")
    found += regex_version("mobile/ios/HomeRadar/project.yml", r'MARKETING_VERSION:\s*"([^"]+)"', "MARKETING_VERSION")

    if args.tag is not None:
        found.append(("release tag", args.tag.removeprefix("v")))

    bad = [(where, v) for where, v in found if v != expected]
    for where, v in found:
        print(f"{'OK  ' if v == expected else 'FAIL'} {where}: {v}")
    if bad:
        print(f"\n{len(bad)} identifier(s) disagree with VERSION ({expected}).", file=sys.stderr)
        return 1
    print(f"\nAll version identifiers match VERSION ({expected}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
