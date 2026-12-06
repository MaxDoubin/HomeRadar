import os
from pathlib import Path

from backend import runtime_helpers as rh
from backend.discovery import oui_lookup


def test_watchdog_disabled_without_env(monkeypatch):
    monkeypatch.delenv(rh.PARENT_PID_ENV, raising=False)
    assert rh.start_parent_watchdog() is None


def test_watchdog_exits_when_parent_gone(monkeypatch):
    monkeypatch.setenv(rh.PARENT_PID_ENV, "999999999")
    hits = []
    thread = rh.start_parent_watchdog(0.01, exit_fn=hits.append)
    thread.join(2)
    assert hits == [0]


def test_parent_alive_for_self():
    assert rh.parent_alive(os.getpid())


def test_frontend_warning(tmp_path, caplog):
    assert rh.warn_if_frontend_missing(tmp_path / "nope") is True
    assert rh.warn_if_frontend_missing(Path(tmp_path)) is False


def test_vendored_oui_file_resolves_non_fallback_vendor():
    assert oui_lookup._DATA_FILE.is_file()  # bundled offline OUI table that PyInstaller ships
    assert "apple" in (oui_lookup.lookup_vendor("00:03:93:11:22:33") or "").lower()
