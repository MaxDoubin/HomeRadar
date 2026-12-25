"""mobile/ios/pick_simulator.py: a build machine without a ready iPhone still gets one."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "mobile" / "ios" / "pick_simulator.py"
IOS = "com.apple.CoreSimulator.SimRuntime.iOS-"


def _phone(name, udid):
    return {"name": name, "udid": udid, "isAvailable": True}


class Mac:
    """Answers the few Xcode commands the script uses."""

    def __init__(self, sdk="18.5", devices=(), runtimes=(), after_download=()):
        self.sdk, self.lists, self.runtimes = sdk, list(devices) or [{}], list(runtimes)
        self.after_download = list(after_download)
        self.created: list[tuple[str, str]] = []
        self.downloads = 0
        self.waited = 0

    def run(self, *command):
        if "--show-sdk-version" in command:
            return f"{self.sdk}\n"
        if command[:4] == ("xcrun", "simctl", "list", "devices"):
            listed = self.lists.pop(0) if len(self.lists) > 1 else self.lists[0]
            return json.dumps({"devices": listed})
        if command[:4] == ("xcrun", "simctl", "list", "runtimes"):
            return json.dumps({"runtimes": self.runtimes})
        if command[:3] == ("xcrun", "simctl", "create"):
            self.created.append(command[4:])
            return "NEW-PHONE\n"
        raise AssertionError(command)

    def download(self, command, **kwargs):
        assert command == ("xcodebuild", "-downloadPlatform", "iOS")
        assert kwargs["check"]
        self.downloads += 1
        self.runtimes = self.after_download

    def sleep(self, seconds):
        self.waited += seconds


@pytest.fixture
def on(monkeypatch):
    spec = importlib.util.spec_from_file_location("pick_simulator", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    def use(mac):
        monkeypatch.setattr(script, "run", mac.run)
        monkeypatch.setattr(script.subprocess, "run", mac.download)
        monkeypatch.setattr(script.time, "sleep", mac.sleep)
        return script

    return use


def _runtime(number, *kinds):
    return {"identifier": IOS + number, "name": f"iOS {number.replace('-', '.')}",
            "supportedDeviceTypes": [{"name": kind, "identifier": f"type.{kind.replace(' ', '-')}"} for kind in kinds]}


def test_the_version_xcode_builds_for_comes_first(on, capsys):
    mac = Mac(devices=[{
        IOS + "17-5": [_phone("iPhone 15", "OLD")],
        IOS + "26-1": [_phone("iPhone 17", "NEWER")],
        IOS + "18-5": [_phone("iPad Air", "PAD"), _phone("iPhone 16", "RIGHT")],
        "com.apple.CoreSimulator.SimRuntime.watchOS-11-5": [_phone("iPhone lookalike", "WATCH")],
    }])
    assert on(mac).main() == 0
    assert capsys.readouterr().out == "RIGHT\n"
    assert mac.waited == 0 and not mac.created and not mac.downloads


def test_without_that_version_the_newest_older_one_is_used(on):
    listed = {IOS + "17-5": [_phone("iPhone 15", "A")], IOS + "18-2": [_phone("iPhone 16", "B")],
              IOS + "26-1": [_phone("iPhone 17", "C")]}
    assert on(Mac(devices=[listed])).pick() == "B"
    del listed[IOS + "17-5"], listed[IOS + "18-2"]
    assert on(Mac(devices=[listed])).pick() == "C"


def test_waits_while_the_machine_is_still_starting(on):
    mac = Mac(devices=[{}, {IOS + "18-5": []}, {IOS + "18-5": [_phone("iPhone 16", "LATE")]}])
    assert on(mac).pick() == "LATE"
    assert mac.waited == 20 and not mac.created


def test_makes_a_phone_when_only_ios_is_installed(on):
    mac = Mac(runtimes=[_runtime("17-5", "iPhone 15"), _runtime("18-5", "iPhone 14", "iPhone 16", "iPad Air"),
                        {"identifier": "com.apple.CoreSimulator.SimRuntime.tvOS-18-5", "name": "tvOS 18.5"}])
    assert on(mac).pick() == "NEW-PHONE"
    assert mac.created == [("type.iPhone-16", IOS + "18-5")]
    assert not mac.downloads


def test_downloads_ios_when_there_is_none(on):
    mac = Mac(after_download=[_runtime("18-5", "iPhone 16")])
    assert on(mac).pick() == "NEW-PHONE"
    assert mac.downloads == 1


def test_says_so_when_nothing_works(on, capsys):
    assert on(Mac()).main() == 1
    said = capsys.readouterr()
    assert said.out == ""
    assert "::error::" in said.err


@pytest.mark.parametrize("sdk, wanted", [("18.5\n", (18, 5)), ("26.0.1", (26, 0)), ("27", (27, 0))])
def test_reads_the_sdk_version(on, sdk, wanted):
    assert on(Mac(sdk=sdk)).wanted_version() == wanted
