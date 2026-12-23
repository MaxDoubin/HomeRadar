"""The example in docs/ADDING_A_FEATURE.md works as it is written there."""
from __future__ import annotations

import importlib.util
import inspect
import re
import sys
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import features, pairing
from backend.db import models
from tests.helpers_features import new_app, plant, real_proxy

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "docs" / "ADDING_A_FEATURE.md").read_text(encoding="utf-8")


def _code(path: str) -> str:
    return next(code for code in re.findall(r"^```\w+\n(.*?)^```$", PAGE, re.M | re.S) if path in code.splitlines()[0])


def _module(path: str) -> types.ModuleType:
    module = types.ModuleType(path.removesuffix(".py").replace("/", "."))
    exec(compile(_code(path), path, "exec"), module.__dict__)
    return module


@pytest.fixture
def conn(patched_db, monkeypatch):
    monkeypatch.setitem(sys.modules, "backend.api.dinner_routes", _module("backend/api/dinner_routes.py"))
    real_proxy(monkeypatch)
    with models.get_conn(patched_db) as open_conn:
        parts = {name: value for name, value in vars(_module("backend/features/dinner.py")).items() if name.isupper()}
        assert parts.keys() >= {"SCHEMA", "TABLES", "ROUTERS", "ROLES", "DNS"}
        plant(monkeypatch, open_conn, "dinner", **parts)
        yield open_conn


def test_its_own_test_passes(conn):
    tests = {name: run for name, run in vars(_module("tests/test_dinner.py")).items() if name.startswith("test_")}
    assert len(tests) == 1
    for run in tests.values():
        assert list(inspect.signature(run).parameters) == ["conn"]
        run(conn)


def test_its_addresses_are_there_for_who_it_says(conn):
    device = models.upsert_device(conn, "3C:06:30:00:00:09", "192.168.1.39", "tablet", "Example")
    key = {"X-HomeRadar-Token": pairing.get_or_create_token(conn)}
    conn.commit()
    here = TestClient(new_app(), base_url="http://localhost", client=("127.0.0.1", 40000))
    away = TestClient(new_app(), base_url="http://192.168.1.2", client=("192.168.1.77", 40000))
    dinner = {"starts": "18:00", "ends": "19:00"}
    assert here.put(f"/dinners/{device}", json=dinner).status_code in (401, 403), "a change needs the key"
    assert here.put(f"/dinners/{device}", json=dinner, headers=key).status_code == 200
    assert here.put("/dinners/999", json=dinner, headers=key).status_code == 404
    assert here.put(f"/dinners/{device}", json={**dinner, "ends": "late"}, headers=key).status_code == 422
    assert here.get("/dinners").json() == [{"device_id": device, **dinner}]
    assert away.get("/dinners").status_code in (401, 403)


def test_every_name_on_the_page_exists():
    listed = features.__doc__ + "".join(features.HOOKS)
    for name in ("COLUMNS", "on_upgrade", "JOBS", "person_extras", "live", "alert_actions", "rule_facts",
                 "log_row", "connections", "seed_demo", "SENTENCES"):
        assert name in PAGE and name in listed, name
    assert all(f"`{kind}`" in PAGE for kind in features.KINDS)
    assert all(f"| `{role}` |" in PAGE for role in features.ROLE_NAMES)
    spanish = {path.name: path.read_text(encoding="utf-8") for path in (ROOT / "frontend/src/i18n/es").glob("*.js")}
    assert any('"Yes, until {time}, so it stops here"' in text for text in spanish.values())


def test_every_packaged_program_brings_the_feature_files():
    """PyInstaller cannot see modules that are only named in text, so each build says so."""
    builds = [ROOT / "desktop/build.sh", ROOT / ".github/workflows/desktop.yml", ROOT / "scripts/package_backend.py"]
    texts = [path.read_text(encoding="utf-8") for path in builds if path.is_file()]
    texts = [text for text in texts if "PyInstaller" in text]
    assert texts, "nothing builds the desktop program any more?"
    for text in texts:
        assert "--collect-submodules" in text and "backend.features" in text and "backend.api" in text


def test_the_packaged_program_is_asked_for_the_routes_of_feature_files(tmp_path):
    spec = importlib.util.spec_from_file_location("smoke_packaged", ROOT / "scripts/smoke_packaged_backend.py")
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    folder = tmp_path / "backend" / "features"
    folder.mkdir(parents=True)
    (folder / "core.py").write_text('ROLES = {"GET /devices": "viewer"}\n', encoding="utf-8")
    (folder / "dinner.py").write_text(_code("backend/features/dinner.py"), encoding="utf-8")
    assert smoke.feature_routes(tmp_path) == ["/dinners"]
