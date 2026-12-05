"""Property-style tests for trust scores and the household grade (TST-06).

Plain loops over many seeded ``random.Random`` scenarios; no extra dependencies.
"""
from __future__ import annotations

import json
import random

import pytest

from backend import config, protection, services
from backend.db import models
from backend.discovery import scan_runner
from backend.monitor import habits
from backend.monitor.household_grade import MAX_POINTS, household_grade
from backend.monitor.trust_scoring import recalculate_all, refresh_device_trust, score_device

SEEDS = range(40)
NON_THREAT_CATEGORIES = ["ads_trackers", "policy", "quarantine", "bypass", "adult", "social"]
TRACKER_DOMAINS = ["doubleclick.net", "googlesyndication.com", "admob.com"]


@pytest.fixture
def conn(db_path):
    with models.get_conn(db_path) as c:
        yield c


@pytest.fixture(autouse=True)
def fixed_environment(monkeypatch):
    """DNS protection level and blocklist fixed, so only the data under test moves."""
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(services, "dns_proxy", object())
    monkeypatch.setattr(
        protection, "protection_status",
        lambda conn, proxy, now=None: {"level": "protected", "headline": "ok"},
    )
    monkeypatch.setattr(type(services.blocklists), "count", property(lambda self: 1000))


def _fresh_blocklist(conn):
    conn.execute(
        "INSERT INTO blocklist_metadata (source, domain_count, status, updated_at) VALUES ('x', 1000, 'ok', ?)",
        (models._now(),),
    )


def _device(conn, n, authorized=1):
    did = models.upsert_device(conn, mac=f"AA:BB:CC:01:{n // 256:02X}:{n % 256:02X}",
                               ip=f"10.0.{n // 250}.{n % 250 + 1}", hostname=f"dev{n}", vendor=None)
    models.set_device_authorization(conn, did, authorized)
    return did


def _finding(conn, device_id, severity, key):
    conn.execute(
        """INSERT INTO exposure_findings (device_id, finding_key, severity, title, description,
           recommendation, first_seen, last_seen) VALUES (?, ?, ?, 'Open port', 'd', 'close it', 'n', 'n')""",
        (device_id, key, severity),
    )


def _random_scenario(conn, rng: random.Random, devices: int) -> list[int]:
    ids = []
    for n in range(devices):
        ids.append(_device(conn, n, rng.choice([0, 1, 1, 1, 2])))
    for did in ids:
        for _ in range(rng.randint(0, 6)):
            severity = rng.choice(["info", "warning", "warning", "critical"])
            title = rng.choice(["Odd traffic", "Suspicious connection", habits.ALERT_TITLE_PREFIX + " late night",
                                "New device connected"])
            description = rng.choice(["x", "Simulated for demonstration", ""])
            alert_id = models.create_alert(conn, did, severity, title, description)
            if rng.random() < 0.2:
                conn.execute("UPDATE alerts SET is_resolved = 1 WHERE id = ?", (alert_id,))
        for i in range(rng.randint(0, 4)):
            _finding(conn, did, rng.choice(["info", "warning", "critical"]), f"k{did}-{i}")
        for _ in range(rng.randint(0, 12)):
            blocked = rng.random() < 0.5
            models.log_traffic(
                conn, device_id=did, domain=f"d{rng.randint(0, 40)}.example", was_blocked=blocked,
                block_category=rng.choice([None, "threat", "ads_trackers", "policy"]) if blocked else None,
                threat_level=rng.choice(["none", "warning", "critical"]),
            )
        for _ in range(rng.randint(0, 3)):
            models.log_traffic(conn, device_id=did, domain=rng.choice(TRACKER_DOMAINS), was_blocked=True)
    return ids


# (a) factors always sum to the stored score
@pytest.mark.parametrize("seed", SEEDS)
def test_trust_factors_sum_to_stored_score(conn, seed):
    rng = random.Random(seed)
    ids = _random_scenario(conn, rng, rng.randint(1, 4))
    for did in ids:
        result = refresh_device_trust(conn, did)
        stored = models.get_device(conn, did)
        total = sum(item["points"] for item in result.factor_list)
        assert result.factor_list[0]["kind"] == "base"
        assert result.score == max(0, min(100, total))
        assert result.score == stored["trust_score"]
        assert result.score == max(0, min(100, 100 + sum(result.factors.values())))
        assert json.loads(conn.execute("SELECT trust_factors FROM devices WHERE id = ?", (did,)).fetchone()[0]) \
            == result.factor_list
        assert all(item["points"] < 0 for item in result.factor_list[1:])
        assert len(result.reasons) == len(result.factors)
        assert 0 <= result.score <= 100


# (b) list vs detail parity
@pytest.mark.parametrize("seed", range(10))
def test_list_and_detail_scores_agree(client, db_path, seed):
    rng = random.Random(seed)
    with models.get_conn(db_path) as conn:
        ids = _random_scenario(conn, rng, rng.randint(1, 4))
        for did in ids:
            refresh_device_trust(conn, did)
        # more data arriving after the last refresh must not split the two views
        for did in ids:
            models.create_alert(conn, did, "critical", "Late alert", "x")
            refresh_device_trust(conn, did)
    listed = {d["id"]: d["trust_score"] for d in client.get("/devices").json()}
    for did in ids:
        detail = client.get(f"/devices/{did}/trust").json()
        assert listed[did] == detail["score"] == detail["trust"]["score"]
        with models.get_conn(db_path) as conn:
            assert models.get_device(conn, did)["trust_score"] == detail["score"]


def test_new_device_has_computed_score_immediately(conn):
    models.upsert_device(conn, mac="AA:BB:CC:09:00:01", ip="10.1.1.1", hostname=None, vendor=None)
    row = conn.execute("SELECT trust_score, trust_factors, trust_status, trust_computed_at FROM devices").fetchone()
    assert row["trust_score"] == 100
    assert row["trust_status"] == "unreviewed" and row["trust_computed_at"]
    assert json.loads(row["trust_factors"])[0]["kind"] == "base"
    assert conn.execute("SELECT COUNT(*) FROM trust_scores").fetchone()[0] == 1


def test_discovery_scan_scores_new_devices(monkeypatch, patched_db, db_path):
    def fake(ip, mac, observation):
        return {"ip": ip, "mac": mac.upper(), "vendor": "V", "hostname": "h", "model": None, "open_ports": [80],
                "services": [], "discovery_sources": ["arp"], "device_type": "router", "confidence": 0.5,
                "fingerprint": {"evidence": [], "scores": {}}}

    monkeypatch.setattr(scan_runner, "_lan_networks", lambda: [])
    monkeypatch.setattr(scan_runner, "arp_scan", lambda subnet=None, **kw: [
        {"ip": f"192.168.1.{i}", "mac": f"AA:BB:CC:DD:EE:{i:02X}"} for i in range(2, 6)])
    monkeypatch.setattr(scan_runner, "neighbor_scan", lambda: [])
    monkeypatch.setattr(scan_runner, "mdns_discover", lambda: {})
    monkeypatch.setattr(scan_runner, "ssdp_discover", lambda: {})
    monkeypatch.setattr(scan_runner, "fingerprint_device", fake)
    with models.get_conn(db_path) as conn:
        results = scan_runner.run_discovery_scan(conn)
        assert len(results) == 4
        for device in models.list_devices(conn):
            assert device["trust_computed_at"] and device["trust_status"]
            assert device["trust_score"] == score_device(conn, device).score


# (c) non-threat blocks never move any score
@pytest.mark.parametrize("seed", range(15))
def test_non_threat_blocks_never_change_scores(conn, seed):
    rng = random.Random(seed)
    _fresh_blocklist(conn)
    ids = _random_scenario(conn, rng, rng.randint(1, 3))
    for did in ids:
        refresh_device_trust(conn, did)
    before_scores = {d: models.get_device(conn, d)["trust_score"] for d in ids}
    before_grade = household_grade(conn)["score"]
    for did in ids:
        for _ in range(rng.randint(160, 260)):
            models.log_traffic(
                conn, device_id=did, domain=f"x{rng.randint(0, 100000)}.blocked.example", was_blocked=True,
                block_category=rng.choice(NON_THREAT_CATEGORIES), threat_level="none",
            )
        for _ in range(rng.randint(5, 40)):
            # old rows without a category: a known tracker domain is not a threat
            models.log_traffic(conn, device_id=did, domain=rng.choice(TRACKER_DOMAINS), was_blocked=True)
    for did in ids:
        assert refresh_device_trust(conn, did).score == before_scores[did]
    assert household_grade(conn)["score"] == before_grade




def test_many_distinct_tracker_domains_are_not_broad_activity(conn):
    did = _device(conn, 1)
    for i in range(300):
        models.log_traffic(conn, device_id=did, domain=f"t{i}.ads.example", was_blocked=True,
                           block_category="ads_trackers")
    result = refresh_device_trust(conn, did)
    assert result.score == 100 and result.factors == {}


# (d) simulated alerts never change the grade (or device score)
@pytest.mark.parametrize("seed", range(15))
def test_simulated_alerts_never_change_grade(conn, seed):
    rng = random.Random(seed)
    _fresh_blocklist(conn)
    ids = _random_scenario(conn, rng, rng.randint(1, 3))
    for did in ids:
        refresh_device_trust(conn, did)
    grade = household_grade(conn)["score"]
    scores = {d: models.get_device(conn, d)["trust_score"] for d in ids}
    for _ in range(rng.randint(1, 30)):
        models.create_alert(conn, rng.choice(ids + [None]), rng.choice(["critical", "warning"]),
                            rng.choice(["Simulated attack", "Port scan", "Odd traffic"]),
                            "Simulated for demonstration")
    assert household_grade(conn)["score"] == grade
    for did in ids:
        assert refresh_device_trust(conn, did).score == scores[did]


# (e) blocking an intruder never lowers the grade
@pytest.mark.parametrize("seed", SEEDS)
def test_blocking_a_device_never_lowers_grade(conn, seed):
    rng = random.Random(seed)
    _fresh_blocklist(conn)
    ids = _random_scenario(conn, rng, rng.randint(1, 5))
    for did in ids:
        refresh_device_trust(conn, did)
    victim = rng.choice(ids)
    before = household_grade(conn)
    models.set_device_authorization(conn, victim, 2)
    after = household_grade(conn)
    assert after["score"] >= before["score"]
    assert after["score"] == sum(c["points"] for c in after["components"])


# (f) clamping with extreme inputs
def test_scores_clamped_with_extreme_inputs(conn):
    _fresh_blocklist(conn)
    did = _device(conn, 1)
    other = _device(conn, 2, authorized=0)
    for i in range(500):
        models.create_alert(conn, did, "critical", f"Bad {i}", "x")
        _finding(conn, did, "critical", f"k{i}")
        models.log_traffic(conn, device_id=did, domain=f"evil{i}.example", was_blocked=True,
                           block_category="threat", threat_level="critical")
        models.log_traffic(conn, device_id=did, domain=f"hit{i}.example", threat_level="critical")
    result = refresh_device_trust(conn, did)
    assert 0 <= result.score <= 100
    assert result.score == max(0, min(100, 100 + sum(result.factors.values())))
    assert result.score == 0
    assert refresh_device_trust(conn, other).score == 100
    grade = household_grade(conn)
    assert 0 <= grade["score"] <= 100
    for c in grade["components"]:
        assert 0 <= c["points"] <= MAX_POINTS[c["key"]]
    assert grade["score"] == sum(c["points"] for c in grade["components"])


def test_empty_database_grade_in_range(conn):
    grade = household_grade(conn)
    assert 0 <= grade["score"] <= 100 and grade["score"] == sum(c["points"] for c in grade["components"])


# (g) a fully clean, reviewed, protected home reaches the top grade
@pytest.mark.parametrize("count", [1, 2, 7, 25])
def test_clean_protected_home_is_top_grade(conn, count):
    _fresh_blocklist(conn)
    for n in range(count):
        _device(conn, n)
    grade = household_grade(conn)
    assert grade["score"] == 100 and grade["letter"] == "A+" and grade["deductions"] == []
    assert grade["actions"] == []


def test_clean_home_with_real_protection_status_is_top_grade(monkeypatch, conn):
    monkeypatch.undo()  # drop the patched protection level; use the real one
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(services, "dns_proxy", object())
    monkeypatch.setattr(type(services.blocklists), "count", property(lambda self: 1000))
    _fresh_blocklist(conn)
    ids = [_device(conn, n) for n in range(3)]
    conn.execute("UPDATE devices SET first_seen = '2020-01-01T00:00:00+00:00', last_seen = ?", (models._now(),))
    for did in ids:
        models.log_traffic(conn, device_id=did, domain="example.com")
    grade = household_grade(conn)
    assert grade["score"] == 100 and grade["letter"] == "A+"


# (h) recalculate_all is idempotent
@pytest.mark.parametrize("seed", range(15))
def test_recalculate_all_idempotent(conn, seed):
    rng = random.Random(seed)
    _random_scenario(conn, rng, rng.randint(1, 4))
    first = recalculate_all(conn)
    snapshot = [(d["id"], d["trust_score"], d["trust_status"], d["trust_factors"]) for d in models.list_devices(conn)]
    history = conn.execute("SELECT COUNT(*) FROM trust_scores").fetchone()[0]
    grade = household_grade(conn)["score"]
    second = recalculate_all(conn)
    assert [(u["device_id"], u["score"], u["status"], u["factors"]) for u in first] == \
           [(u["device_id"], u["score"], u["status"], u["factors"]) for u in second]
    assert snapshot == [(d["id"], d["trust_score"], d["trust_status"], d["trust_factors"])
                        for d in models.list_devices(conn)]
    assert conn.execute("SELECT COUNT(*) FROM trust_scores").fetchone()[0] == history
    assert household_grade(conn)["score"] == grade
