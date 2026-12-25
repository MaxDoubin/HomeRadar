"""Trust score correctness: one computation, factors add up, immediate refresh."""
from __future__ import annotations

import pytest

from backend.db import models
from backend.monitor.trust_scoring import refresh_device_trust, score_device


def _device(conn, mac="AA:BB:CC:00:10:01", **kw):
    kw.setdefault("vendor", "Brother")
    kw.setdefault("device_type", "printer")
    kw.setdefault("confidence", 0.9)
    return models.upsert_device(conn, mac=mac, ip="192.168.1.50", hostname="dev", **kw)


def _stored(conn, device_id):
    return models.get_device(conn, device_id)


def _trust_sum(trust):
    return sum(f["points"] for f in trust["factors"])


def _log(conn, device_id, n, **kw):
    for _ in range(n):
        models.log_traffic(conn, device_id=device_id, was_blocked=True, **kw)


def test_score_equals_sum_of_factors_with_starting_point(db_path):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        device = models.get_device(conn, did)
        result = score_device(conn, device)
    assert result.factor_list[0]["label"] == "Starting point" and result.factor_list[0]["points"] == 100
    assert result.score == max(0, min(100, sum(f["points"] for f in result.factor_list)))


def test_new_device_scored_at_discovery(db_path):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        trust = _stored(conn, did)["trust"]
    assert trust["factors"] and trust["computed_at"]
    assert trust["score"] == 100 and trust["status"] == "unreviewed"
    assert trust["identification"]["label"] == "well identified"
    with models.get_conn(db_path) as conn:
        assert len(models.trust_history(conn, did)) == 1
    assert _trust_sum(trust) == trust["score"]


def test_authorization_change_updates_status_immediately(client, db_path, auth_headers):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
    body = client.patch(f"/devices/{did}/authorization", json={"state": 1}, headers=auth_headers).json()
    assert body["trust"]["status"] == "trusted" and body["trust"]["score"] == 100
    assert _trust_sum(body["trust"]) == body["trust"]["score"]
    blocked = client.patch(f"/devices/{did}/authorization", json={"state": 2}, headers=auth_headers).json()
    assert blocked["trust"]["status"] == "blocked" and blocked["trust"]["score"] == 100


def test_resolving_alert_updates_score(client, db_path, auth_headers):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        models.create_alert(conn, did, "critical", "bad", "x")
        models.create_alert(conn, did, "critical", "sim", "Simulated for demonstration.")
        refresh_device_trust(conn, did)
        low = _stored(conn, did)["trust"]["score"]
        alert = conn.execute("SELECT id FROM alerts").fetchone()["id"]
    res = client.patch(f"/alerts/{alert}", json={"resolved": True}, headers=auth_headers).json()
    assert res["device"]["trust"]["score"] > low


def test_tracker_blocks_do_not_lower_trust(db_path):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        base = refresh_device_trust(conn, did).score
        _log(conn, did, 15, domain="ads.example", block_category="ads_trackers")
        _log(conn, did, 15, domain="doubleclick.net")  # NULL category, known tracker
        assert refresh_device_trust(conn, did).score == base
        _log(conn, did, 3, domain="malware.example", block_category="threat")
        assert refresh_device_trust(conn, did).score < base


def test_policy_blocks_do_not_lower_trust(db_path):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        base = refresh_device_trust(conn, did).score
        for cat in ("policy", "quarantine", "bypass"):
            _log(conn, did, 5, domain=f"{cat}.example", block_category=cat)
        assert refresh_device_trust(conn, did).score == base


def test_devices_payload_and_trust_endpoint_agree(client, db_path, auth_headers):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
    listed = next(d for d in client.get("/devices").json() if d["id"] == did)
    assert listed["trust"]["factors"][0]["label"] == "Starting point"
    assert _trust_sum(listed["trust"]) == listed["trust"]["score"]
    detail = client.get(f"/devices/{did}/trust").json()
    assert detail["score"] == detail["trust"]["score"] == listed["trust_score"]
    assert detail["factor_list"] == detail["trust"]["factors"]
    assert {"reasons", "factors", "history"} <= detail.keys()
    policy = client.put(
        f"/devices/{did}/policy", json={"internet_enabled": False}, headers=auth_headers
    ).json()
    assert policy["device"]["trust"]["score"] == detail["score"]


def test_factor_structure_and_no_placeholder_reason(db_path):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        clean = refresh_device_trust(conn, did)
        assert clean.reasons == []
        _log(conn, did, 7, domain="malware.example", block_category="threat")
        result = refresh_device_trust(conn, did)
    ded = result.factor_list[1]
    assert ded["label"] == "Blocked from known malware sites 7 times"
    assert ded["kind"] == "deduction" and ded["detail"] and ded["action"]
    assert result.factor_list[0]["kind"] == "base"


def test_info_findings_and_simulated_alerts_ignored(db_path):
    with models.get_conn(db_path) as conn:
        did = _device(conn, mac="AA:BB:CC:00:10:09")
        conn.execute(
            """INSERT INTO exposure_findings (device_id, finding_key, severity, title, description,
               recommendation, first_seen, last_seen) VALUES (?, 'k', 'info', 'Unencrypted web service',
               'd', 'r', 'now', 'now')""", (did,))
        models.create_alert(conn, did, "warning", "sim", "Simulated for demonstration.")
        assert refresh_device_trust(conn, did).score == 100
        conn.execute(
            """INSERT INTO exposure_findings (device_id, finding_key, severity, title, description,
               recommendation, first_seen, last_seen) VALUES (?, 'k2', 'critical', 'Remote admin port open',
               'd', 'Close it', 'now', 'now')""", (did,))
        result = refresh_device_trust(conn, did)
    assert result.score == 88 and result.status == "needs_attention"
    assert result.factor_list[1]["label"] == "Network exposure: remote admin port open"


@pytest.mark.parametrize(("title", "shown"), [
    ("Telnet management exposed", "telnet management exposed"),
    ("SMB file sharing exposed", "SMB file sharing exposed"),
])
def test_exposure_reason_keeps_abbreviations_whole(db_path, title, shown):
    with models.get_conn(db_path) as conn:
        did = _device(conn, mac="AA:BB:CC:00:10:0A")
        conn.execute(
            """INSERT INTO exposure_findings (device_id, finding_key, severity, title, description,
               recommendation, first_seen, last_seen) VALUES (?, 'k', 'warning', ?, 'd', 'r', 'now', 'now')""",
            (did, title))
        assert refresh_device_trust(conn, did).factor_list[1]["label"] == f"Network exposure: {shown}"


def test_score_is_clamped_sum_and_recalculate_idempotent(db_path):
    from backend.monitor.trust_scoring import recalculate_all

    with models.get_conn(db_path) as conn:
        did = _device(conn)
        _log(conn, did, 40, domain="evil.example", block_category="threat", threat_level="critical")
        for i in range(6):
            models.create_alert(conn, did, "critical", f"a{i}", "x")
        first = recalculate_all(conn)
        second = recalculate_all(conn)
        result = score_device(conn, models.get_device(conn, did))
    assert [u["score"] for u in first] == [u["score"] for u in second]
    assert 0 <= result.score == max(0, min(100, sum(f["points"] for f in result.factor_list)))


def test_blocking_an_intruder_does_not_lower_anything(db_path):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        before = refresh_device_trust(conn, did)
        models.set_device_authorization(conn, did, 2)
        after = _stored(conn, did)
    assert after["trust"]["score"] == before.score == 100
    assert after["trust"]["status"] == "blocked"
    assert [f["label"] for f in after["trust"]["factors"]] == ["Starting point"]


def test_new_device_alert_and_quarantine_blocks_never_reduce(db_path):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        models.create_alert(conn, did, "warning", "New device connected", "joined the network")
        _log(conn, did, 10, domain="x.example", block_category="quarantine")
        _log(conn, did, 10, domain="y.example", block_category="bypass")
        result = refresh_device_trust(conn, did)
    assert result.score == 100 and result.status == "unreviewed"


def test_factors_sorted_biggest_deduction_first_and_history_row_once(db_path):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        _log(conn, did, 2, domain="m.example", block_category="threat")
        models.create_alert(conn, did, "critical", "Real problem", "x")
        result = refresh_device_trust(conn, did)
        refresh_device_trust(conn, did)
        rows = models.trust_history(conn, did)
    pts = [f["points"] for f in result.factor_list[1:]]
    assert pts == sorted(pts) and result.factor_list[0]["kind"] == "base"
    assert len([r for r in rows if r["score"] == result.score]) == 1


def test_list_devices_does_not_recompute(db_path, monkeypatch):
    from backend.monitor import trust_scoring

    with models.get_conn(db_path) as conn:
        for i in range(3):
            _device(conn, mac=f"AA:BB:CC:00:20:0{i}")
        calls = []
        monkeypatch.setattr(trust_scoring, "score_device", lambda *a, **k: calls.append(1))
        devices = models.list_devices(conn)
    assert calls == [] and all(d["trust"]["score"] == 100 for d in devices)
