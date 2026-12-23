#!/usr/bin/env python3
"""Print the id of an iPhone simulator on this Mac, making one first if there is none.

The build machines differ: right after start the list can still be empty, some have iOS
but no phone, and some have neither. The iOS version this Xcode builds for is preferred.
Only the id is printed; what happens goes to stderr.
"""
from __future__ import annotations

import json
import re
import subprocess  # nosec B404
import sys
import time
from typing import Any

_IOS = re.compile(r"SimRuntime\.iOS-(\d+)-(\d+)")
_WAITS = 12          # times the list is read before anything is made or downloaded
_WAIT_SECONDS = 10


def run(*command: str) -> str:
    return subprocess.run(command, check=True, text=True, stdout=subprocess.PIPE).stdout  # nosec B603


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def version(name: str) -> tuple[int, int]:
    found = _IOS.search(name)
    return (int(found[1]), int(found[2])) if found else (0, 0)


def rank(found: tuple[int, int], wanted: tuple[int, int]) -> tuple[int, int, int]:
    """Sort key: the wanted version, then older ones (newest first), then newer ones."""
    if found == wanted:
        return (0, 0, 0)
    return (1 if found < wanted else 2, -found[0], -found[1])


def wanted_version() -> tuple[int, int]:
    major, _, minor = run("xcrun", "--sdk", "iphonesimulator", "--show-sdk-version").strip().partition(".")
    return int(major), int(minor.partition(".")[0] or 0)


def existing_phone(wanted: tuple[int, int]) -> str | None:
    devices: dict[str, list[dict[str, Any]]] = json.loads(
        run("xcrun", "simctl", "list", "devices", "available", "--json"))["devices"]
    phones = [(rank(version(runtime), wanted), phone["name"], phone["udid"])
              for runtime, listed in devices.items() if _IOS.search(runtime)
              for phone in listed if phone["name"].startswith("iPhone")]
    if not phones:
        return None
    _, name, udid = min(phones, key=lambda phone: phone[0])
    say(f"Using {name} ({udid})")
    return udid


def new_phone(wanted: tuple[int, int]) -> str | None:
    """Make a phone for an iOS version that is installed without one."""
    runtimes = [runtime for runtime in json.loads(
        run("xcrun", "simctl", "list", "runtimes", "available", "--json"))["runtimes"]
        if _IOS.search(runtime["identifier"])]
    for runtime in sorted(runtimes, key=lambda item: rank(version(item["identifier"]), wanted)):
        for kind in reversed(runtime.get("supportedDeviceTypes", [])):
            if kind["name"].startswith("iPhone"):
                say(f"Making a {kind['name']} with {runtime['name']}")
                return run("xcrun", "simctl", "create", "HomeRadar iPhone",
                           kind["identifier"], runtime["identifier"]).strip()
    return None


def pick() -> str | None:
    wanted = wanted_version()
    for attempt in range(_WAITS):
        phone = existing_phone(wanted)
        if phone:
            return phone
        if attempt + 1 < _WAITS:
            time.sleep(_WAIT_SECONDS)
    phone = new_phone(wanted)
    if phone:
        return phone
    say("No iOS simulator is installed. Downloading it, which takes several minutes.")
    subprocess.run(("xcodebuild", "-downloadPlatform", "iOS"), check=True, stdout=sys.stderr)  # nosec B603
    return existing_phone(wanted) or new_phone(wanted)


def main() -> int:
    phone = pick()
    if not phone:
        say("::error::This Mac has no iPhone simulator and none could be made.")
        return 1
    print(phone)
    return 0


if __name__ == "__main__":
    sys.exit(main())
