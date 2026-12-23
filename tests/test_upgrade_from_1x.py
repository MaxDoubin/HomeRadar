"""A family's 1.x database, and a backup 1.x made, must open in 2.0 with nothing lost.

``fixtures/schema_1x.sql`` is the schema release 1.x shipped. The tests fill every one
of its tables the way 1.x wrote them, start the real program on the file, and then ask
every read route for its answer.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend import maintenance
from backend.db import init_db

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_1X = ROOT / "tests" / "fixtures" / "schema_1x.sql"
TOKEN = "one-x-token-that-paired-phones-still-hold"
NOW = datetime.now(timezone.utc)
SETTINGS = {
    "household_name": "La familia Muñoz",
    "digest_email": "parent@example.com",
    "dns_upstream": "9.9.9.9,1.1.1.1",
    "notifications_enabled": "true",
    "custom_dns_records": '{"printer.home": "198.51.100.20"}',
    "setup_complete": "true",
    "household_timezone": "America/Los_Angeles",
    "pairing_token": TOKEN,
    "pairing_code": "",
    "pairing_code_expires_at": "",
    "pairing_fail_count": "0",
    "pairing_locked_until": "",
}
# What a running 2.0 is supposed to refresh in a row 1.x wrote. Everything else must
# come out exactly as it went in.
REFRESHED = {
    "devices": {"trust_score", "vendor"},
    "alerts": {"is_resolved"},
    "exposure_findings": {"last_seen", "is_resolved"},
    "behavior_baselines": {"mean", "variance", "samples", "updated_at"},
    "settings": {"updated_at"},
}
# The latest habit score only: 2.0 works it out again, by the household's own clock, from
# the traffic history (which is compared row by row).
RECOMPUTED = {"device_habits"}


def _ago(**delta) -> str:
    return (NOW - timedelta(**delta)).isoformat()


def _insert(conn, table: str, **row) -> None:
    marks = ", ".join("?" * len(row))
    conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})", tuple(row.values()))


# mac, ip, hostname, vendor, model, type, confidence, ports, 1.x score, authorization
DEVICES = [
    ("A0:40:A0:4C:21:01", "198.51.100.1", "router", "NETGEAR", None, "router", 0.9, [53, 80, 443], 88, 1),
    ("8C:79:F5:5E:71:20", "198.51.100.60", "Living-Room-TV", "Samsung Electronics Co.,Ltd", "QN65", "smart_tv", 0.8, [8001], 95, 1),
    ("FC:A1:83:2B:9C:41", "198.51.100.61", "Kids' tablet", "Amazon Technologies Inc.", None, "tablet", 0.7, [], 60, 1),
    ("00:17:88:01:02:03", "198.51.100.62", None, "Philips Lighting BV", None, "iot", 0.6, [80], 71, 0),
    ("DA:A1:19:00:00:01", "198.51.100.63", None, "Private / randomized MAC", None, "unknown", 0.0, [], 43, 0),
    ("44:19:B6:00:00:09", "198.51.100.64", "cámara-patio", "Hikvision", None, "camera", 0.8, [554, 80], 31, 2),
]


def build_1x_database(path: Path) -> None:
    """Every 1.x table, filled with the kinds of rows 1.x wrote."""
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA journal_mode = WAL")  # as 1.x ran
        conn.executescript(SCHEMA_1X.read_text(encoding="utf-8"))
        for number, (mac, ip, host, vendor, model, kind, sure, ports, score, state) in enumerate(DEVICES, 1):
            _insert(
                conn, "devices", id=number, mac=mac, ip=ip, hostname=host, vendor=vendor, model=model,
                device_type=kind, fingerprint_confidence=sure, open_ports=json.dumps(ports), services="[]",
                discovery_sources='["arp"]', fingerprint='{"evidence": [], "scores": {}}', trust_score=score,
                is_authorized=state, first_seen=_ago(days=120), last_seen=_ago(minutes=5),
            )
            _insert(conn, "events", device_id=number, event_type="new_device",
                    detail=f"First seen at {ip}", created_at=_ago(days=60))
            _insert(conn, "trust_scores", device_id=number, score=score,
                    reason="recognized manufacturer: +8; unresolved alerts: -4", created_at=_ago(days=2))
            _insert(conn, "exposure_findings", device_id=number, finding_key="pending-authorization",
                    severity="info", title="Device awaiting household review",
                    description="No household member has authorized or blocked this device.",
                    recommendation="Review its identity and choose an authorization state.", evidence='["authorization state is pending"]',
                    first_seen=_ago(days=9), last_seen=_ago(hours=1))
            for metric in ("queries", "unique_domains", "bytes"):
                _insert(conn, "behavior_baselines", device_id=number, metric=metric, mean=12.5, variance=3.0,
                        samples=40, updated_at=_ago(hours=1))
            _insert(conn, "device_habits", device_id=number, last_bucket=_ago(hours=2), last_scored_at=_ago(hours=1),
                    last_score=0.4, last_explanation="Nothing out of the ordinary in the hour checked.")
        _insert(conn, "events", device_id=2, event_type="ip_changed", detail="198.51.100.9 -> 198.51.100.60",
                created_at=_ago(days=3))
        for i in range(1200):
            blocked = i % 6 == 0
            _insert(
                conn, "traffic_logs", device_id=None if i % 97 == 0 else 2 + i % 3,
                domain=("ads.doubleclick.net", "tracker.example")[i % 12 == 0] if blocked else "www.netflix.com",
                bytes_sent=60, bytes_received=300, was_blocked=int(blocked),
                threat_level="warning" if blocked else "none",
                threat_reason="domain is present in the blocklist" if blocked else None,
                query_type="A", created_at=_ago(minutes=20 * i + 1),
            )
        # 1.x opened one of these for every blocked advert, tracker or threat.
        for i in range(40):
            _insert(conn, "alerts", device_id=2, severity="warning", title=f"Blocked DNS request: ad{i}.example",
                    description=f"198.51.100.60 requested ad{i}.example", created_at=_ago(hours=3 * i + 1))
        _insert(conn, "alerts", device_id=6, severity="critical", title="Suspicious connection: 203.0.113.9",
                description="198.51.100.64 contacted 203.0.113.9; confidence 98%.", created_at=_ago(days=1))
        _insert(conn, "alerts", device_id=5, severity="warning", title="New device connected",
                description="A device joined the network.", is_resolved=1, created_at=_ago(days=4))
        _insert(conn, "device_policies", device_id=3, internet_enabled=1, block_start="21:00", block_end="07:00",
                blocked_domains='["tiktok.com"]', allowed_domains='["khanacademy.org"]', updated_at=_ago(days=5))
        _insert(conn, "threat_cache", indicator="203.0.113.9", indicator_type="ip", is_malicious=1, confidence=98,
                source="abuseipdb", detail="{}", expires_at=(NOW + timedelta(days=1)).isoformat(), updated_at=_ago(hours=1))
        _insert(conn, "blocklist_metadata", source="https://lists.example/hosts", domain_count=1000, status="ok",
                updated_at=_ago(hours=6))
        _insert(conn, "cisa_kev", cve_id="CVE-2017-5521", vendor_project="NETGEAR", product="Multiple Devices",
                vulnerability_name="NETGEAR exposure", date_added="2022-09-08", due_date="2022-09-29",
                ransomware_use="Unknown", required_action="Apply updates.", updated_at=_ago(days=1))
        for key, value in SETTINGS.items():
            _insert(conn, "settings", key=key, value=value, updated_at=_ago(days=100))
        conn.commit()


def _dump(path: Path) -> dict[str, dict[int, dict]]:
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        return {
            table: {row["_row"]: dict(row) for row in conn.execute(f"SELECT rowid AS _row, * FROM {table}")}
            for table in tables
        }


def _assert_nothing_lost(before: dict, after: dict) -> None:
    for table, rows in before.items():
        if table in RECOMPUTED:
            assert table in after
            continue
        for key, row in rows.items():
            assert key in after[table], f"{table} row {key} is gone: {row}"
            changed = {
                column: (value, after[table][key][column])
                for column, value in row.items()
                if after[table][key][column] != value and column not in REFRESHED.get(table, set())
            }
            assert not changed, f"{table} row {key} changed: {changed}"


class Running:
    """The real program, on loopback, on a given data folder, without any outside connection."""

    def __init__(self, data: Path) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.log_path = data / "server.log"
        environment = {k: v for k, v in os.environ.items() if not k.startswith("HOMERADAR_")} | {
            "HOMERADAR_DATA_DIR": str(data),
            "HOMERADAR_DB_PATH": str(data / "homeradar.db"),
            "HOMERADAR_BACKUP_DIR": str(data / "backups"),
            "HOMERADAR_API_PORT": str(port),
            "HOMERADAR_MDNS_ADVERTISE": "false",
            "HOMERADAR_HEALTH_CHECK_ENABLED": "false",
            "HOMERADAR_BLOCKLIST_URLS": "",
            # Two addresses to scan, in a range no computer that runs this is really in: a device
            # that answers at an address of the test home would rightly take it over.
            "HOMERADAR_LAN_SUBNET": "198.51.100.0/30",
            "HOMERADAR_PORT_SCAN": "false",
        }
        self._log = open(self.log_path, "w", encoding="utf-8")
        self.process = subprocess.Popen(
            [sys.executable, "-m", "backend.main"], cwd=ROOT, env=environment, stdout=self._log, stderr=self._log,
        )
        self.base = f"http://127.0.0.1:{port}"
        self.http = httpx.Client(base_url=self.base, timeout=30, trust_env=False, headers={"X-HomeRadar-Local": "1"})
        deadline = time.monotonic() + 60
        while True:
            try:
                if self.http.get("/health").status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            if self.process.poll() is not None or time.monotonic() > deadline:
                self.stop()
                raise AssertionError("2.0 did not start:\n" + self.log())
            time.sleep(0.1)

    def log(self) -> str:
        return self.log_path.read_text(encoding="utf-8")

    def wait_for_trust_pass(self) -> None:
        """The first scoring pass rewrites the 1.x scores; let it land before comparing."""
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if all(d["trust_computed_at"] for d in self.http.get("/devices").json()):
                return
            time.sleep(0.1)
        raise AssertionError("devices were never scored:\n" + self.log())

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(5)
        self.http.close()
        self._log.close()


def _read_routes() -> list[str]:
    from backend.main import app

    return sorted(path for path, methods in app.openapi()["paths"].items() if "get" in methods)


def _assert_every_page_answers(running: Running) -> None:
    headers = {"X-HomeRadar-Token": TOKEN}
    routes = _read_routes()
    assert len(routes) > 50
    failures = []
    for route in routes:
        path = route.replace("{device_id}", "3").replace("{person_id}", "1").replace("{name}", "none.db")
        response = running.http.get(path, headers=headers, params={"domain": "example.com"} if route == "/dns/check" else None)
        # 1.x had no people, and no backup goes by that name.
        expected = 404 if "{person_id}" in route or "{name}" in route else 200
        if response.status_code != expected:
            failures.append((path, response.status_code, response.text[:200]))
    assert failures == []


def _assert_clean_log(running: Running) -> None:
    problems = [line for line in running.log().splitlines() if re.search(r"Traceback|ERROR|CRITICAL", line)]
    assert problems == [], running.log()


@pytest.fixture(scope="module")
def upgraded(tmp_path_factory):
    """1.x data, 2.0 started on it twice; what was there before, between and after."""
    data = tmp_path_factory.mktemp("upgrade")
    build_1x_database(data / "homeradar.db")
    before = _dump(data / "homeradar.db")
    running = Running(data)
    try:
        yield data, before, running
    finally:
        running.stop()


def test_the_fixture_fills_every_1x_table(upgraded):
    _data, before, _running = upgraded
    assert len(before) == 13
    assert [table for table, rows in before.items() if not rows] == []


def test_every_page_answers_after_the_upgrade(upgraded):
    _data, _before, running = upgraded
    _assert_every_page_answers(running)
    _assert_clean_log(running)


def test_the_household_is_still_itself(upgraded):
    _data, _before, running = upgraded
    headers = {"X-HomeRadar-Token": TOKEN}
    settings = running.http.get("/settings", headers=headers).json()
    assert settings["household_name"] == "La familia Muñoz"
    assert settings["digest_email"] == "parent@example.com"
    assert settings["dns_upstream"] == "9.9.9.9,1.1.1.1"
    assert running.http.get("/setup", headers=headers).json()["complete"] is True
    assert running.http.get("/bedtime", headers=headers).json()["timezone"] == "America/Los_Angeles"

    devices = {d["mac"]: d for d in running.http.get("/devices", headers=headers).json()}
    assert set(devices) >= {row[0] for row in DEVICES}
    assert devices["44:19:B6:00:00:09"]["hostname"] == "cámara-patio"
    assert [devices[row[0]]["is_authorized"] for row in DEVICES] == [row[9] for row in DEVICES]

    policy = running.http.get("/devices/3/policy", headers=headers).json()
    assert (policy["block_start"], policy["block_end"]) == ("21:00", "07:00")
    assert policy["blocked_domains"] == ["tiktok.com"]
    assert policy["allowed_domains"] == ["khanacademy.org"]


def test_a_phone_paired_with_1x_stays_paired(upgraded):
    _data, _before, running = upgraded
    # A forwarded request is never trusted as the appliance itself, so only the token counts.
    remote = {"X-Forwarded-For": "198.51.100.77"}
    assert running.http.get("/devices", headers={**remote, "X-HomeRadar-Token": TOKEN}).status_code == 200
    assert running.http.get("/devices", headers={**remote, "X-HomeRadar-Token": "wrong"}).status_code == 401
    assert "PAIRING CODE" not in running.log()


def test_old_block_notices_do_not_flood_the_alerts_page(upgraded):
    _data, _before, running = upgraded
    headers = {"X-HomeRadar-Token": TOKEN}
    open_alerts = running.http.get("/alerts?unresolved_only=true", headers=headers).json()
    titles = [alert["title"] for alert in open_alerts]
    assert "Suspicious connection: 203.0.113.9" in titles
    assert not [title for title in titles if title.startswith("Blocked DNS request")]
    everything = running.http.get("/alerts?unresolved_only=false", headers=headers).json()
    assert sum(a["title"].startswith("Blocked DNS request") for a in everything) == 40


def test_nothing_is_lost_and_the_second_start_is_clean(upgraded):
    data, before, running = upgraded
    database = data / "homeradar.db"
    running.wait_for_trust_pass()
    running.stop()
    assert running.process.returncode in (0, -signal.SIGTERM)
    first = _dump(database)
    _assert_nothing_lost(before, first)

    again = Running(data)
    try:
        again.wait_for_trust_pass()
        _assert_every_page_answers(again)
        _assert_clean_log(again)
    finally:
        again.stop()
    second = _dump(database)
    _assert_nothing_lost(before, second)
    assert [a["is_resolved"] for a in second["alerts"].values()] == [a["is_resolved"] for a in first["alerts"].values()]
    with closing(sqlite3.connect(database)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_an_alert_the_family_reopens_stays_open(tmp_path):
    database = str(tmp_path / "homeradar.db")
    build_1x_database(Path(database))
    init_db(database)
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("UPDATE alerts SET is_resolved = 0 WHERE title = 'Blocked DNS request: ad3.example'")
        conn.commit()
    init_db(database)
    with closing(sqlite3.connect(database)) as conn:
        still_open = conn.execute(
            "SELECT title FROM alerts WHERE is_resolved = 0 AND title LIKE 'Blocked DNS%'").fetchall()
    assert still_open == [("Blocked DNS request: ad3.example",)]


# --- a backup file 1.x wrote -------------------------------------------------


def make_1x_backup(folder: Path) -> Path:
    """A copy as 1.x made it: WAL mode, and with the clean-up of the pairing keys still
    waiting in a side file that a browser download leaves behind."""
    source = folder / "source.db"
    build_1x_database(source)
    backup = folder / "homeradar-20260301T080000000000Z.db"
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(backup)) as dst:
        src.backup(dst)
    return backup


def _restore_cli():
    spec = importlib.util.spec_from_file_location("restore_backup_cli", ROOT / "scripts" / "restore_backup.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_1x_backup_restored_into_2x_keeps_everything_but_the_pairing(tmp_path, capsys):
    backup = make_1x_backup(tmp_path)
    before = _dump(backup)
    data = tmp_path / "data"
    data.mkdir()
    assert _restore_cli().main([str(backup), "--db", str(data / "homeradar.db"), "--yes"]) == 0
    assert "must pair once more" in capsys.readouterr().out

    running = Running(data)
    try:
        log = running.log()
        code = re.search(r"HOME RADAR PAIRING CODE: (\d{6})", log)
        assert code, "a restored box without a screen must offer a way back in:\n" + log
        remote = {"X-Forwarded-For": "198.51.100.77"}
        old = running.http.get("/devices", headers={**remote, "X-HomeRadar-Token": TOKEN})
        assert old.status_code == 401
        claimed = running.http.post("/pair/claim", json={"code": code[1]}, headers=remote)
        token = {**remote, "X-HomeRadar-Token": claimed.json()["token"]}
        assert running.http.get("/settings", headers=token).json()["household_name"] == "La familia Muñoz"
        assert len(running.http.get("/devices", headers=token).json()) >= len(DEVICES)
        running.wait_for_trust_pass()
        _assert_clean_log(running)
    finally:
        running.stop()
    after = _dump(data / "homeradar.db")
    secrets = set(maintenance._SECRET_SETTING_KEYS)
    before["settings"] = {k: r for k, r in before["settings"].items() if r["key"] not in secrets}
    _assert_nothing_lost(before, after)

    # Paired again: the next start is a normal one.
    again = Running(data)
    try:
        assert "PAIRING CODE" not in again.log()
    finally:
        again.stop()


def test_restore_reads_a_backup_on_a_read_only_disk(tmp_path):
    backup = make_1x_backup(tmp_path)
    sealed = tmp_path / "usb stick #1"
    sealed.mkdir()
    copy = sealed / "homeradar (1).db"
    shutil.copy(backup, copy)
    maintenance.restore_backup(copy, str(tmp_path / "live.db"))
    # Nothing was written next to it, which a read-only disk would have refused.
    assert [p.name for p in sealed.iterdir()] == [copy.name]
    assert len(_dump(tmp_path / "live.db")["devices"]) == len(DEVICES)


def test_restore_replaces_a_damaged_database_and_keeps_a_copy(tmp_path):
    backup = make_1x_backup(tmp_path)
    live = tmp_path / "homeradar.db"
    live.write_bytes(b"this is no longer a database" * 500)
    Path(f"{live}-wal").write_bytes(b"old log")
    result = maintenance.restore_backup(backup, str(live))
    assert Path(result["pre_restore_copy"]).read_bytes().startswith(b"this is no longer")
    assert not Path(f"{live}-wal").exists()
    assert len(_dump(live)["traffic_logs"]) == 1200


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_restored_files_are_private_and_belong_to_the_service_user(tmp_path):
    backup = make_1x_backup(tmp_path)
    live = tmp_path / "data" / "homeradar.db"
    live.parent.mkdir()
    init_db(str(live))
    as_root = os.geteuid() == 0
    if as_root:  # what "sudo restore_backup.py" meets on a native install
        os.chown(live, 4321, 4322)
    result = maintenance.restore_backup(backup, str(live))
    copy = Path(result["pre_restore_copy"])
    for path, mode in ((live, 0o600), (copy, 0o600), (copy.parent, 0o700)):
        info = path.stat()
        assert stat.S_IMODE(info.st_mode) == mode, path
        if as_root:
            assert (info.st_uid, info.st_gid) == (4321, 4322), path


def _restore_as_a_command(*words: object, **options: Any) -> subprocess.CompletedProcess[str]:
    """In its own process, because it may stop being root for good."""
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts/restore_backup.py"), *map(str, words), "--yes"],
        capture_output=True, text=True, timeout=120, check=False, **options,
    )


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file size limits")
def test_a_restore_that_sqlite_cannot_finish_says_so_and_changes_nothing(tmp_path):
    """Writing fails half way through, as on a failing or full disk."""
    import resource

    backup = make_1x_backup(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    live = data / "homeradar.db"
    with closing(sqlite3.connect(live)) as conn:
        conn.execute("CREATE TABLE ours (note TEXT)")
    before, limit = live.read_bytes(), 64 * 1024
    assert len(before) < limit < backup.stat().st_size
    result = _restore_as_a_command(
        backup, "--db", live, "--ignore-running",
        preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit)),
        # A coverage tool would write its own file under the same limit, and complain.
        env={name: value for name, value in os.environ.items() if not name.startswith("COV_")},
    )
    assert result.returncode == 3, result
    assert "Restore failed: " in result.stderr and "Traceback" not in result.stderr
    assert live.read_bytes() == before
    assert [path.name for path in data.rglob("*") if path.is_file()] == ["homeradar.db"]  # no half copies


def test_a_full_disk_is_named_and_is_not_called_a_damaged_database(tmp_path, monkeypatch, capsys, caplog):
    backup = make_1x_backup(tmp_path)
    live = tmp_path / "data" / "homeradar.db"
    live.parent.mkdir()
    init_db(str(live))
    connect = sqlite3.connect

    def on_a_full_disk(path, *args, **kwargs):
        conn = connect(path, *args, **kwargs)
        if "pre-restore" in str(path):
            conn.execute("PRAGMA max_page_count = 1")  # the same error as on a full disk
        return conn

    monkeypatch.setattr(maintenance.sqlite3, "connect", on_a_full_disk)
    assert _restore_cli().main([str(backup), "--db", str(live), "--yes", "--ignore-running"]) == 3
    said = capsys.readouterr().err
    assert "disk is full" in said and "Your current data was not changed." in said and "make room" in said
    assert "cannot read" not in caplog.text
    assert not list((live.parent / "pre-restore").iterdir())


@pytest.fixture
def service_folder(tmp_path):
    """A data folder as on a native install: owned by a service user, reachable by it."""
    if sys.platform == "win32" or os.geteuid() != 0:
        pytest.skip("only root can hand a folder to another user")
    for folder in (tmp_path, *tmp_path.parents):
        if folder.stat().st_mode & 0o001 == 0:
            folder.chmod(folder.stat().st_mode | 0o011)
    data = tmp_path / "data"
    data.mkdir(mode=0o750)
    init_db(str(data / "homeradar.db"))
    for path in (data, *data.iterdir()):
        os.chown(path, 4321, 4322)
    return data


def test_a_restore_with_sudo_follows_no_link_in_the_services_folder(tmp_path, service_folder):
    """A service that was broken into must not become root through the next restore."""
    backup = make_1x_backup(tmp_path)
    etc = tmp_path / "etc"
    etc.mkdir(mode=0o755)
    root_only = tmp_path / "root-only.conf"
    root_only.write_text("secret")
    root_only.chmod(0o600)
    (service_folder / "pre-restore").symlink_to(etc)
    (service_folder / "homeradar.db.restoring").symlink_to(root_only)
    result = _restore_as_a_command(backup, "--db", service_folder / "homeradar.db")
    assert result.returncode == 3 and "Restore failed" in result.stderr, result
    assert (etc.stat().st_uid, stat.S_IMODE(etc.stat().st_mode), list(etc.iterdir())) == (0, 0o755, [])
    assert (root_only.stat().st_uid, root_only.read_text()) == (0, "secret")

    # Nor does a "backup" in that folder lend out root's eyes.
    (service_folder / "pre-restore").unlink()
    (service_folder / "homeradar.db.restoring").unlink()
    planted = service_folder / "homeradar-20260301T080000000000Z.db"
    planted.symlink_to(backup)
    backup.chmod(0o600)
    assert _restore_as_a_command(planted, "--db", service_folder / "homeradar.db").returncode == 3
    assert not list(service_folder.glob(".restore-*"))


def test_a_restore_with_sudo_reads_a_backup_from_a_private_home_folder(tmp_path, service_folder):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    backup = make_1x_backup(home)
    result = _restore_as_a_command(backup, "--db", service_folder / "homeradar.db")
    assert result.returncode == 0, result
    assert len(_dump(service_folder / "homeradar.db")["devices"]) == len(DEVICES)
    for path in (service_folder, *service_folder.rglob("*")):
        assert (path.stat().st_uid, path.stat().st_gid) == (4321, 4322), path
    assert sorted(p.name for p in service_folder.iterdir()) == ["homeradar.db", "pre-restore"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no root")
def test_root_is_given_up_before_the_folder_is_touched(tmp_path, monkeypatch):
    """The same promise as above, where the tests themselves do not run as root."""
    cli = _restore_cli()
    data = tmp_path / "data"
    data.mkdir()
    backup = tmp_path / "backup.db"
    backup.write_text("x")
    calls = []
    real = Path.stat
    owned = os.stat_result((0o40750, 0, 0, 2, 4321, 4322, 0, 0, 0, 0))
    monkeypatch.setattr(Path, "stat", lambda self, **kw: owned if self == data else real(self, **kw))
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    for name in ("setgroups", "setgid", "setuid"):
        monkeypatch.setattr(os, name, lambda value, name=name: calls.append((name, value, list(data.iterdir()))))
    before = os.umask(0o022)
    try:
        with cli.as_owner_of(data / "not" / "yet", backup) as readable:
            assert readable == backup
            assert calls == [("setgroups", [], []), ("setgid", 4322, []), ("setuid", 4321, [])]
    finally:
        os.umask(before)


def test_restore_finds_the_database_of_a_native_install(tmp_path, monkeypatch):
    cli = _restore_cli()
    monkeypatch.delenv("HOMERADAR_DB_PATH", raising=False)
    env_file = tmp_path / "homeradar.env"
    assert cli.live_database(env_file) == cli.config.DB_PATH
    env_file.write_text("# HOMERADAR_DB_PATH=/old\nHOMERADAR_DB_PATH=/var/lib/homeradar/homeradar.db\nHOMERADAR_HOUSEHOLD_NAME=My Home\n")
    assert cli.live_database(env_file) == "/var/lib/homeradar/homeradar.db"
    monkeypatch.setenv("HOMERADAR_DB_PATH", "/data/homeradar.db")
    assert cli.live_database(env_file) == cli.config.DB_PATH


def test_restore_refuses_while_home_radar_is_running(tmp_path, monkeypatch, capsys):
    backup = make_1x_backup(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    running = Running(data)
    try:
        cli = _restore_cli()
        monkeypatch.setenv("HOMERADAR_API_PORT", running.base.rsplit(":", 1)[1])
        monkeypatch.setattr(cli, "live_database", lambda: str(data / "homeradar.db"))
        assert cli.main([str(backup), "--yes"]) == 4
        assert "still running" in capsys.readouterr().err
        # Naming the file does not make it safe either.
        assert cli.main([str(backup), "--db", str(data / "homeradar.db"), "--yes"]) == 4
        assert "still running" in capsys.readouterr().err
        # A copy somewhere else is nobody's business.
        assert cli.main([str(backup), "--db", str(tmp_path / "other.db"), "--yes", "--ignore-running"]) == 0
        assert len(_dump(tmp_path / "other.db")["devices"]) == len(DEVICES)
        assert "Muñoz" not in running.http.get("/settings").json()["household_name"]
    finally:
        running.stop()


def test_pruning_takes_the_side_files_1x_left_behind(tmp_path):
    for day in range(1, 5):
        name = tmp_path / f"homeradar-2026030{day}T080000Z.db"
        for suffix in ("", "-wal", "-shm"):
            Path(f"{name}{suffix}").write_bytes(b"x")
    assert maintenance.prune_backups(tmp_path, keep=1) == 3
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "homeradar-20260304T080000Z.db", "homeradar-20260304T080000Z.db-shm", "homeradar-20260304T080000Z.db-wal",
    ]
