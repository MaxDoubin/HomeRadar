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
    assert result.factor_list[0] == {"label": "Starting point", "points": 50}
    assert result.score == max(0, min(100, sum(f["points"] for f in result.factor_list)))


def test_new_device_scored_at_discovery(db_path):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        trust = _stored(conn, did)["trust"]
    assert trust["factors"] and trust["computed_at"]
    assert trust["score"] == 70  # 50 + vendor 8 + type 7 + fingerprint 5
    assert _trust_sum(trust) == trust["score"]


def test_authorization_change_updates_immediately(client, db_path, auth_headers):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        before = _stored(conn, did)["trust"]["score"]
    res = client.patch(f"/devices/{did}/authorization", json={"state": 1}, headers=auth_headers)
    body = res.json()
    assert body["trust"]["score"] > before
    assert body["trust_score"] == body["trust"]["score"]
    assert _trust_sum(body["trust"]) == body["trust"]["score"]
    blocked = client.patch(f"/devices/{did}/authorization", json={"state": 2}, headers=auth_headers).json()
    assert blocked["trust"]["score"] < before


def test_resolving_alert_updates_score(client, db_path, auth_headers):
    with models.get_conn(db_path) as conn:
        did = _device(conn)
        models.create_alert(conn, did, "critical", "bad", "x")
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
