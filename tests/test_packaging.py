"""The packaged desktop backend must contain every file the backend opens by itself."""
from __future__ import annotations

import importlib.util
import re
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
