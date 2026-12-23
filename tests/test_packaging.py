"""The packaged desktop backend must contain every file the backend opens by itself."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def packager():
    spec = importlib.util.spec_from_file_location("package_backend", ROOT / "scripts" / "package_backend.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _backend_data_files() -> set[str]:
    return {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "backend").rglob("*")
        if path.is_file()
        and path.suffix not in {".py", ".pyc"}
        and not path.name.startswith("requirements")
        and "data/homeradar" not in path.as_posix()
    }


def test_every_backend_data_file_is_packaged(packager):
    assert _backend_data_files() == set(packager.BACKEND_DATA)


def test_data_files_land_where_the_frozen_code_looks(packager, tmp_path):
    command = packager.pyinstaller_command(tmp_path)
    for item in packager.BACKEND_DATA:
        assert (ROOT / item).is_file()
        source, separator, target = command[command.index("--add-data") + 1:][0].partition(packager.os.pathsep)
        assert separator and target == str(Path(source).relative_to(ROOT).parent.as_posix())
        command = command[command.index("--add-data") + 2:]


def test_modules_named_only_in_text_are_packaged(packager, tmp_path):
    """backend/features finds its files by looking, and each names its routes as text."""
    command = packager.pyinstaller_command(tmp_path)
    collected = {command[at + 1] for at, word in enumerate(command) if word == "--collect-submodules"}
    assert collected == {"backend.features", "backend.api"}


def test_folders_the_backend_serves_are_packaged(packager):
    """Each folder main.py serves from config.BASE_DIR must be copied beside the executable."""
    source = (ROOT / "backend" / "main.py").read_text(encoding="utf-8")
    served = {
        "/".join(re.findall(r'"([^"]+)"', parts))
        for parts in re.findall(r'config\.BASE_DIR((?: / "[^"]+")+)', source)
    }
    assert served == {*packager.SERVED, *packager.SERVED_IF_THERE}


def test_a_missing_dashboard_is_explained_before_the_slow_part(packager, tmp_path, monkeypatch):
    monkeypatch.setattr(packager, "ROOT", tmp_path)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("PyInstaller must not start"))
    with pytest.raises(SystemExit, match="Build the dashboard first"):
        packager.package(tmp_path / "resources", tmp_path / "work")


@pytest.mark.parametrize("path", ["desktop/build.sh", ".github/workflows/desktop.yml"])
def test_local_and_published_builds_share_one_recipe(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    assert "scripts/package_backend.py" in text
    assert "-m PyInstaller" not in text


def test_the_backend_prints_a_vendor_and_exits():
    """The smoke test's --lookup-oui check, on the source tree."""
    result = subprocess.run(
        [sys.executable, "-m", "backend.main", "--lookup-oui", "00:03:93:11:22:33"],
        cwd=ROOT, capture_output=True, text=True, timeout=60, check=True,
    )
    assert "apple" in result.stdout.lower()


# ---- the question a Mac asks about the local network -----------------------------------

REASON = "NSLocalNetworkUsageDescription"
MAC_LANGUAGE = ROOT / "desktop" / "mac-language"
STRINGS = re.compile(r'^"(\w+)" = "([^"]+)";$', re.MULTILINE)


def _mac_sentence(language: str) -> str:
    return dict(STRINGS.findall((MAC_LANGUAGE / f"{language}.lproj" / "InfoPlist.strings").read_text(encoding="utf-8")))[REASON]


def test_the_mac_question_is_packed_in_both_languages():
    mac = json.loads((ROOT / "desktop" / "package.json").read_text(encoding="utf-8"))["build"]["mac"]
    assert {"from": "mac-language", "to": "."} in mac["extraResources"]
    assert _mac_sentence("en") == mac["extendInfo"][REASON]
    # Electron brings an es_419 folder of its own, so a Mac in Latin American Spanish looks there first.
    assert _mac_sentence("es") == _mac_sentence("es_419") != _mac_sentence("en")


@pytest.fixture
def packed_app(tmp_path, monkeypatch):
    """A made-up HomeRadar.app and a stand-in for `plutil`, which only a Mac has."""
    contents = tmp_path / "HomeRadar.app" / "Contents"
    shutil.copytree(MAC_LANGUAGE, contents / "Resources")
    (contents / "Info.plist").write_text(f'"{REASON}" = "{_mac_sentence("en")}";\n', encoding="utf-8")
    plutil = tmp_path / "bin" / "plutil"
    plutil.parent.mkdir()
    # plutil -extract KEY raw -o - FILE
    plutil.write_text('#!/bin/sh\nsed -n "s/^\\"$2\\" = \\"\\(.*\\)\\";$/\\1/p" "$6" | grep .\n', encoding="utf-8")
    plutil.chmod(0o755)
    monkeypatch.setenv("PATH", f"{plutil.parent}{os.pathsep}{os.environ['PATH']}")
    return contents


def _check_question(contents: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(ROOT / "scripts" / "check_mac_question.sh"), str(contents.parent)],
                          capture_output=True, text=True, check=False)


def test_the_check_of_the_packed_app_passes_and_shows_every_sentence(packed_app):
    done = _check_question(packed_app)
    assert done.returncode == 0, done.stderr
    assert done.stdout.count(_mac_sentence("es")) == 2 and done.stdout.count(_mac_sentence("en")) == 2


@pytest.mark.parametrize("break_it", [
    lambda c: (c / "Info.plist").write_text('"CFBundleName" = "Home Radar";\n', encoding="utf-8"),
    lambda c: (c / "Resources" / "es.lproj" / "InfoPlist.strings").unlink(),
    lambda c: shutil.rmtree(c / "Resources" / "es_419.lproj"),
    lambda c: (c / "Resources" / "es.lproj" / "InfoPlist.strings").write_text("", encoding="utf-8"),
    lambda c: shutil.copy(c / "Resources" / "en.lproj" / "InfoPlist.strings", c / "Resources" / "es.lproj"),
])
def test_the_check_of_the_packed_app_fails_when_a_sentence_is_missing(packed_app, break_it):
    break_it(packed_app)
    done = _check_question(packed_app)
    assert done.returncode == 1 and done.stderr


# ---- the check of the packaged program --------------------------------------------------

@pytest.mark.parametrize("answer, fine", [
    ({"lan_access": {"state": "ok"}}, True), ({"lan_access": {"state": "held_back"}}, True),
    ({"lan_access": {"state": "no_network"}}, True), ({"lan_access": {"state": "unknown"}}, True),
    ({"lan_access": {}}, False), ({}, False),
])
def test_the_smoke_test_prints_the_local_network_state_and_fails_only_without_one(monkeypatch, capsys, answer, fine):
    spec = importlib.util.spec_from_file_location("smoke", ROOT / "scripts" / "smoke_packaged_backend.py")
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    answers = {
        "/pair/local-token": {"token": "t"}, "/bedtime/timezone": {"timezone": "America/Los_Angeles"},
        "/backups": {"backup": {"size_bytes": 1}}, "/dns/categories": {"categories": [1] * 5},
        "/protection/status": answer,
    }
    monkeypatch.setattr(smoke, "fetch_json", lambda port, path, *rest: answers.get(path, {}))
    if fine:
        smoke.check_features(1)
        assert f"Local network: {answer['lan_access']['state']}" in capsys.readouterr().out
    else:
        with pytest.raises(RuntimeError, match="local network"):
            smoke.check_features(1)
