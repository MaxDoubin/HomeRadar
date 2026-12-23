"""The one-command demo: a visitor lands on a full, labelled home, never in a dead end."""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import signal
import socket
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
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
                 "_kev_loop", "_digest_loop", "_health_loop", "_demo_loop"):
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


# --- a demo that stays open --------------------------------------------------


@pytest.fixture
def demo_home(quiet_app, monkeypatch):
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    monkeypatch.setattr(config, "DEMO_SEED_ON_START", True)
    monkeypatch.setattr(config, "DNS_ENABLED", True)  # the page says "off" otherwise
    monkeypatch.setattr(main.DNSProxy, "serve_forever", lambda self: None)
    with TestClient(quiet_app, client=APPLIANCE, base_url="http://127.0.0.1") as owner:
        yield owner


def _age(db_path, **by):
    """Everything the household did happened longer ago."""
    with models.get_conn(db_path) as conn:
        for table, column in (("traffic_logs", "created_at"), ("devices", "last_seen"), ("devices", "first_seen")):
            for row in conn.execute(f"SELECT id, {column} AS at FROM {table}").fetchall():
                earlier = (datetime.fromisoformat(row["at"]) - timedelta(**by)).isoformat()
                conn.execute(f"UPDATE {table} SET {column} = ? WHERE id = ?", (earlier, row["id"]))


def _coverage(db_path):
    from backend.protection import compute_devices

    with models.get_conn(db_path) as conn:
        return {item["name"]: item["coverage"] for item in compute_devices(conn)}


def test_a_demo_left_open_still_shows_protected_devices(demo_home, db_path):
    seeded_at = datetime.now(timezone.utc)
    fresh = _coverage(db_path)
    _age(db_path, hours=2)
    assert "covered" not in _coverage(db_path).values()  # what a late audience used to see
    assert main._keep_demo_current(seeded_at) == seeded_at
    later = _coverage(db_path)
    phones = [name for name in fresh if name != "Wi-Fi router"]
    assert len(phones) == 4 and {later[name] for name in phones} == {"covered"}
    assert later["Wi-Fi router"] == "not_covered"  # seen on the network, asks for nothing: still a real gap
    with models.get_conn(db_path) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM traffic_logs WHERE threat_reason IS NOT ?", (DEMO_MARKER,)
        ).fetchone()[0] == 0


def test_the_demo_adds_lookups_at_the_households_own_pace(demo_home, db_path):
    def count():
        with models.get_conn(db_path) as conn:
            return conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0]

    seeded_at = datetime.now(timezone.utc)
    main._keep_demo_current(seeded_at, seeded_at + timedelta(hours=1))
    before = count()
    main._keep_demo_current(seeded_at, seeded_at + timedelta(hours=1, minutes=1))
    assert count() == before  # looking every minute does not add something every minute
    main._keep_demo_current(seeded_at, seeded_at + timedelta(hours=7))
    # 970 lookups a day for the four devices: about 243 in six hours.
    assert 235 <= count() - before <= 250


def test_a_paused_device_does_not_go_on_browsing_in_the_demo(demo_home, db_path, auth_headers):
    people = {person["name"]: person["id"] for person in demo_home.get("/people").json()}
    assert demo_home.post(f"/people/{people['Leo']}/pause", json={"duration": "1h"}, headers=auth_headers).status_code == 200
    now = datetime.now(timezone.utc)
    main._keep_demo_current(now, now + timedelta(hours=2))
    with models.get_conn(db_path) as conn:
        rows = conn.execute(
            """SELECT d.hostname, l.was_blocked, l.block_category, l.threat_level FROM traffic_logs l
               JOIN devices d ON d.id = l.device_id WHERE l.created_at > ?""", (now.isoformat(),),
        ).fetchall()
    tablet = [row for row in rows if row["hostname"] == "Kids' tablet"]
    assert tablet and all(row["was_blocked"] and row["block_category"] == "policy" for row in tablet)
    assert all(row["threat_level"] == "none" for row in tablet)  # a pause is not a danger
    assert any(not row["was_blocked"] for row in rows)


def test_a_device_removed_from_the_demo_stays_removed(demo_home, db_path):
    with models.get_conn(db_path) as conn:
        conn.execute("DELETE FROM devices WHERE hostname = 'Living room TV'")
    now = datetime.now(timezone.utc)
    main._keep_demo_current(now, now + timedelta(hours=2))
    assert "Living room TV" not in _coverage(db_path)


def test_the_demo_is_filled_again_once_a_day(demo_home, db_path):
    now = datetime.now(timezone.utc)
    _age(db_path, hours=25)
    refilled = main._keep_demo_current(now - timedelta(hours=25), now)
    assert refilled == now
    assert demo_home.get("/dashboard").json()["status"]["threats_blocked"] == 3


def test_a_real_home_never_gets_the_demo_loop(quiet_app, monkeypatch):
    started = []

    async def loop():
        started.append(True)

    monkeypatch.setattr(main, "_demo_loop", loop)
    for mode, seed in ((False, False), (False, True), (True, False)):
        monkeypatch.setattr(config, "DEMO_MODE_ENABLED", mode)
        monkeypatch.setattr(config, "DEMO_SEED_ON_START", seed)
        with TestClient(quiet_app, client=APPLIANCE, base_url="http://127.0.0.1"):
            pass
    assert started == []
    monkeypatch.setattr(config, "DEMO_SEED_ON_START", True)
    with TestClient(quiet_app, client=APPLIANCE, base_url="http://127.0.0.1"):
        pass
    assert started == [True]


def test_the_dashboard_is_told_when_what_it_shows_is_simulated(quiet_app, monkeypatch):
    def status():
        with TestClient(quiet_app, client=APPLIANCE, base_url="http://127.0.0.1") as owner:
            return owner.get("/dashboard").json()["status"]

    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    assert status()["demo_mode"] is True
    assert status()["simulated_household"] is False  # demo buttons on, but the devices are real
    monkeypatch.setattr(config, "DEMO_SEED_ON_START", True)
    assert status()["simulated_household"] is True
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", False)
    assert status()["demo_mode"] is False and status()["simulated_household"] is False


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
    # Every setting it uses is one the appliance really reads.
    known = Path(config.__file__).read_text(encoding="utf-8")
    assert [key for key in env if key.startswith("HOMERADAR_") and f'"{key}"' not in known] == []


# Everything a running demo does that could reach out, with every address it tries written
# down and refused. Runs in its own process because an audit hook cannot be taken back.
_WATCHED_DEMO = r"""
import json, sys
tried = []
def watch(event, args):
    if event in ("socket.connect", "socket.sendto"):
        address = args[1]
        if isinstance(address, tuple) and str(address[0]) not in ("127.0.0.1", "::1"):
            tried.append([str(address[0]), address[1]])
            raise OSError("refused by the test")
    elif event == "socket.getaddrinfo" and args[0] not in ("127.0.0.1", "localhost", None):
        tried.append([str(args[0]), args[1]])
        raise OSError("refused by the test")
    elif event == "subprocess.Popen" and "ldconfig" not in str(args[1]):  # finding a library file
        tried.append(["run", " ".join(map(str, args[1]))])
sys.addaudithook(watch)

from fastapi.testclient import TestClient
from backend import config, main
from backend.api import scan_routes
import zeroconf
class Announced:
    def __init__(self, *args, **kwargs):
        tried.append(["mdns", 5353])
        raise OSError("refused by the test")
zeroconf.Zeroconf = Announced
config.DNS_ENABLED = False
main.PassiveTrafficMonitor = lambda: tried.append(["capture", 0])
config.TRAFFIC_MONITOR_ENABLED = True
from backend import pairing
from backend.db import get_conn
with TestClient(main.app, client=("127.0.0.1", 5000), base_url="http://127.0.0.1") as owner:
    with get_conn() as conn:
        owner.headers["X-HomeRadar-Token"] = pairing.get_or_create_token(conn)
    main._run_discovery()
    main._run_health()
    answers = {
        "scan": owner.post("/scan").json(),
        "health": owner.post("/internet-health/check").json(),
        "router": owner.post("/router-checkup").json(),
        "devices": len(owner.get("/devices").json()),
    }
print(json.dumps({"tried": tried, "answers": answers}))
"""


def test_the_demo_leaves_the_network_it_runs_on_alone(demo, tmp_path):
    env = demo.demo_environment(
        {**os.environ, "NO_PROXY": "*", "no_proxy": "*"}, tmp_path, 8123, 5455
    )
    result = subprocess.run(
        [sys.executable, "-c", _WATCHED_DEMO], env=env, capture_output=True, text=True,
        cwd=Path(demo.__file__).resolve().parent.parent, timeout=120,
    )
    assert result.returncode == 0, result.stderr[-3000:]
    seen = json.loads(result.stdout.splitlines()[-1])
    # Only the internet itself is checked, never the router, a neighbour or a multicast group.
    # (The block lists are downloaded later; those addresses are on the Privacy page.)
    upstream = [config.DNS_UPSTREAMS[0], config.DNS_UPSTREAM_PORT]
    allowed = [upstream, ["www.gstatic.com", 443]]
    assert [item for item in seen["tried"] if item not in allowed] == []
    assert upstream in seen["tried"]  # the test does see traffic when there is any
    assert seen["answers"]["scan"] == {"devices_found": 0, "devices": [], "simulated": True, "lan_access": "unknown"}
    assert seen["answers"]["health"]["gateway"] == {"ip": None, "ok": None, "ms": None}
    assert "your real router was not checked" in seen["answers"]["router"]["summary"]
    assert seen["answers"]["router"]["all_clear"] is False
    assert seen["answers"]["devices"] == 5


def test_demo_moves_to_a_free_port_when_the_usual_one_is_taken(demo):
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        taken = busy.getsockname()[1]
        assert demo.free_port(taken) != taken
        busy.listen()
        assert demo.free_port(taken) != taken
    assert demo.free_port(taken) == taken


@pytest.mark.skipif(os.name == "nt", reason="Windows does not hold a closed port back")
def test_demo_keeps_its_address_when_started_again_right_away(demo):
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as the demo's own server does
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        with socket.create_connection(("127.0.0.1", port)) as browser:
            connection, _ = server.accept()
            connection.close()  # the server closes first, so its side waits (TIME_WAIT)
            assert browser.recv(1) == b""
    with socket.socket() as plain, pytest.raises(OSError):
        plain.bind(("127.0.0.1", port))
    assert demo.free_port(port) == port


@pytest.mark.parametrize("port", ["99999", "0", "-1", "http"])
def test_demo_explains_a_port_that_cannot_exist(demo, capsys, port):
    with pytest.raises(SystemExit) as stopped:
        demo.main([f"--port={port}"])
    assert stopped.value.code == 2
    assert "is not a port. Use a number from 1 to 65535." in capsys.readouterr().err


def test_demo_says_what_to_do_without_node_before_installing_anything(demo, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(demo.shutil, "which", lambda name: None)
    with pytest.raises(demo.DemoError, match="Node.js 20"):
        demo.npm_for_build(tmp_path)
    monkeypatch.setattr(demo, "ensure_python", lambda: pytest.fail("installed packages first"))
    assert demo.main(["--rebuild", "--no-browser"]) == 1
    assert "Node.js 20" in capsys.readouterr().err
    (tmp_path / "frontend/dist").mkdir(parents=True)
    (tmp_path / "frontend/dist/index.html").write_text("<!doctype html>")
    assert demo.npm_for_build(tmp_path) is None  # an already built dashboard needs no Node.js


@pytest.mark.skipif(os.name == "nt", reason="stops the demo with a POSIX signal")
def test_demo_starts_a_filled_home_and_leaves_nothing_behind(demo, tmp_path):
    port = demo.free_port(0)
    env = {**os.environ, "TMPDIR": str(tmp_path), "PYTHONUNBUFFERED": "1"}
    # Everything is real except the dashboard build, which this suite must not start.
    launcher = (
        "import runpy, sys; demo = runpy.run_path(sys.argv[1]); main = demo['main'];"
        "main.__globals__['npm_for_build'] = lambda **_: None;"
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
