"""Trust score correctness: one computation, factors add up, immediate refresh."""
from __future__ import annotations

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
