"""The one-command demo: a visitor lands on a full, labelled home, never in a dead end."""
from __future__ import annotations

import ast
import importlib.util
import ipaddress
import json
import os
import signal
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from backend import config
from backend.db import models
from backend.insights.demo_household import DEMO_MARKER

VISITOR = ("203.0.113.7", 50000)
APPLIANCE = ("127.0.0.1", 50000)


async def _noop_loop():
    return


@pytest.fixture
def quiet_app(monkeypatch, patched_db):
    """The real app and lifespan, without the loops that would touch the network."""
    for name in ("_discovery_loop", "_trust_loop", "_blocklist_loop", "_maintenance_loop",
                 "_kev_loop", "_digest_loop", "_health_loop"):
        monkeypatch.setattr(main, name, _noop_loop)
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    monkeypatch.setattr(config, "TRAFFIC_MONITOR_ENABLED", False)
    return main.app


def test_demo_visitor_is_not_sent_into_a_setup_wizard_they_cannot_finish(quiet_app, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    with TestClient(quiet_app, client=VISITOR) as visitor:
        assert visitor.post("/setup", json={}).status_code == 403  # setup is not theirs to run
        assert visitor.get("/setup").json()["complete"] is True
    # The person at the appliance itself can finish setup, so they still see it.
    with TestClient(quiet_app, client=APPLIANCE, base_url="http://127.0.0.1") as owner:
        assert owner.get("/setup").json()["complete"] is False


def test_real_home_still_gets_first_run_setup(quiet_app, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", False)
    with TestClient(quiet_app, client=APPLIANCE, base_url="http://127.0.0.1") as owner:
        assert owner.get("/setup").json()["complete"] is False


def test_demo_seed_fills_the_home_at_every_start_without_duplicating(quiet_app, monkeypatch, db_path):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    monkeypatch.setattr(config, "DEMO_SEED_ON_START", True)
    counts = []
    for _ in range(2):
        with TestClient(quiet_app, client=APPLIANCE, base_url="http://127.0.0.1") as owner:
            assert owner.get("/setup").json()["complete"] is True
            assert owner.get("/settings").json()["household_name"] == "Demo household"
            assert [p["name"] for p in owner.get("/people").json()] == ["Mom", "Leo", "Sofia"]
        with models.get_conn(db_path) as conn:
            counts.append((
                conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0],
                conn.execute("SELECT COUNT(*) FROM traffic_logs WHERE threat_reason = ?", (DEMO_MARKER,)).fetchone()[0],
            ))
            unlabelled = conn.execute(
                "SELECT COUNT(*) FROM traffic_logs WHERE threat_reason IS NOT ?", (DEMO_MARKER,)
            ).fetchone()[0]
        assert unlabelled == 0
    assert counts[0] == counts[1] and counts[0][0] == 5


def test_demo_seed_keeps_a_name_the_owner_chose(quiet_app, monkeypatch, db_path):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    monkeypatch.setattr(config, "DEMO_SEED_ON_START", True)
    with models.get_conn(db_path) as conn:
        models.set_settings(conn, {"household_name": "Science fair", "setup_complete": "true"})
    with TestClient(quiet_app, client=APPLIANCE, base_url="http://127.0.0.1") as owner:
        assert owner.get("/settings").json()["household_name"] == "Science fair"


def test_demo_seed_does_nothing_without_demo_mode(quiet_app, monkeypatch, db_path):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", False)
    monkeypatch.setattr(config, "DEMO_SEED_ON_START", True)
    with TestClient(quiet_app, client=APPLIANCE, base_url="http://127.0.0.1"):
        pass
    with models.get_conn(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 0
        assert models.get_setting(conn, "setup_complete", "false") != "true"


def test_a_failed_demo_seed_does_not_stop_the_appliance(quiet_app, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    monkeypatch.setattr(config, "DEMO_SEED_ON_START", True)

    def broken():
        raise RuntimeError("no room for a demo")

    monkeypatch.setattr(main, "_seed_demo_household", broken)
    with TestClient(quiet_app, client=APPLIANCE, base_url="http://127.0.0.1") as owner:
        assert owner.get("/health").status_code == 200


# --- scripts/demo.py ---------------------------------------------------------


@pytest.fixture
def demo():
    path = Path(__file__).resolve().parent.parent / "scripts" / "demo.py"
    spec = importlib.util.spec_from_file_location("homeradar_demo_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_demo_uses_only_the_standard_library(demo):
    tree = ast.parse(Path(demo.__file__).read_text(encoding="utf-8"))
    used = {
        (node.module if isinstance(node, ast.ImportFrom) else alias.name).split(".")[0]
        for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert used <= set(sys.stdlib_module_names)


def test_demo_never_reuses_a_real_homes_settings_or_network(demo, tmp_path):
    real = {
        "PATH": "/usr/bin", "HOMERADAR_DB_PATH": "/data/homeradar.db",
        "HOMERADAR_SMTP_PASSWORD": "secret", "HOMERADAR_API_HOST": "0.0.0.0",
    }
    env = demo.demo_environment(real, tmp_path, 8123, 5455)
    assert env["PATH"] == "/usr/bin" and "HOMERADAR_SMTP_PASSWORD" not in env
    assert env["HOMERADAR_DB_PATH"] == str(tmp_path / "homeradar.db")
    assert env["HOMERADAR_API_HOST"] == env["HOMERADAR_DNS_HOST"] == "127.0.0.1"
    assert env["HOMERADAR_API_PORT"] == "8123" and env["HOMERADAR_DNS_PORT"] == "5455"
    assert ipaddress.ip_network(env["HOMERADAR_LAN_SUBNET"], strict=False).is_loopback
    assert env["HOMERADAR_PORT_SCAN"] == env["HOMERADAR_MDNS_ADVERTISE"] == "false"
    # Every setting it uses is one the appliance really reads.
    known = Path(config.__file__).read_text(encoding="utf-8")
    assert [key for key in env if key.startswith("HOMERADAR_") and f'"{key}"' not in known] == []


def test_demo_moves_to_a_free_port_when_the_usual_one_is_taken(demo):
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        taken = busy.getsockname()[1]
        assert demo.free_port(taken) != taken
    assert demo.free_port(taken) == taken


def test_demo_says_what_to_do_without_node(demo, tmp_path, monkeypatch):
    monkeypatch.setattr(demo.shutil, "which", lambda name: None)
    with pytest.raises(demo.DemoError, match="Node.js 20"):
        demo.ensure_dashboard(tmp_path)
    (tmp_path / "frontend/dist").mkdir(parents=True)
    (tmp_path / "frontend/dist/index.html").write_text("<!doctype html>")
    demo.ensure_dashboard(tmp_path)  # an already built dashboard needs no Node.js


@pytest.mark.skipif(os.name == "nt", reason="stops the demo with a POSIX signal")
def test_demo_starts_a_filled_home_and_leaves_nothing_behind(demo, tmp_path):
    port = demo.free_port(0)
    env = {**os.environ, "TMPDIR": str(tmp_path), "PYTHONUNBUFFERED": "1"}
    # Everything is real except the dashboard build, which this suite must not start.
    launcher = (
        "import runpy, sys; demo = runpy.run_path(sys.argv[1]); main = demo['main'];"
        "main.__globals__['ensure_dashboard'] = lambda **_: None;"
        "raise SystemExit(main(sys.argv[2:]))"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", launcher, demo.__file__, "--no-browser", "--port", str(port)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        url = f"http://127.0.0.1:{port}"
        greeting = ""
        while "Ctrl+C" not in greeting:
            line = process.stdout.readline()
            assert line, f"the demo did not start: {greeting}"
            greeting += line
        assert url in greeting and "simulated" in greeting
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"{url}/devices", timeout=10) as reply:
            devices = json.loads(reply.read())
        assert {d["discovery_sources"][0] if isinstance(d["discovery_sources"], list)
                else json.loads(d["discovery_sources"])[0] for d in devices} == {"demo"}
        assert list(tmp_path.glob("homeradar-demo-*"))
        process.send_signal(signal.SIGTERM)
        output, _ = process.communicate(timeout=20)
        assert process.returncode == 0, output
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    assert not list(tmp_path.glob("homeradar-demo-*"))
