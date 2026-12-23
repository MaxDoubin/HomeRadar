from __future__ import annotations

import pytest

from backend import config, protection, services
from backend.db import models
from backend.monitor.household_grade import household_grade
from backend.monitor.trust_scoring import household_score


@pytest.fixture
def conn(db_path):
    with models.get_conn(db_path) as c:
        yield c


@pytest.fixture
def protected(monkeypatch, conn):
    """DNS on and protecting every device, blocklist loaded and fresh."""
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(services, "dns_proxy", object())
    _set_level(monkeypatch, "protected")
    monkeypatch.setattr(type(services.blocklists), "count", property(lambda self: 1000))
    conn.execute(
        "INSERT INTO blocklist_metadata (source, domain_count, status, updated_at) "
        "VALUES ('x', 1000, 'ok', ?)",
        (models._now(),),
    )


def _set_level(monkeypatch, level):
    monkeypatch.setattr(protection, "protection_status",
                        lambda conn, proxy, now=None: {"level": level, "headline": f"level {level}"})


@pytest.fixture(autouse=True)
def unprotected(monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    monkeypatch.setattr(services, "dns_proxy", None)
    monkeypatch.setattr(type(services.blocklists), "count", property(lambda self: 0))


def _dev(conn, n, authorized=1, hostname=None, vendor=None, device_type="unknown"):
    did = models.upsert_device(conn, mac=f"AA:BB:CC:00:00:{n:02d}", ip=f"192.168.1.{n}",
                               hostname=hostname, vendor=vendor, device_type=device_type)
    models.set_device_authorization(conn, did, authorized)
    return did


def _comp(grade, key):
    return next(c for c in grade["components"] if c["key"] == key)


def test_no_devices_is_getting_started(conn):
    grade = household_grade(conn)
    assert grade["state"] == "getting_started"
    assert grade["letter"] is None
    assert grade["headline"] == "Getting started: review your devices"
    assert grade["score"] == sum(c["points"] for c in grade["components"])


def test_one_pending_device_is_not_an_f(conn):
    _dev(conn, 1, authorized=0, hostname="tv")
    models.create_alert(conn, None, "warning", "New device connected", "tv joined")
    grade = household_grade(conn)
    assert grade["state"] == "getting_started" and grade["letter"] is None
    assert _comp(grade, "threat_alerts")["points"] == 25
    assert _comp(grade, "devices_reviewed")["points"] == 0
    assert grade["actions"][0]["title"] == "Review tv"
    assert grade["actions"][0]["target"]["screen"] == "devices"


def test_all_authorized_and_protected_is_a(conn, protected):
    _dev(conn, 1)
    _dev(conn, 2)
    grade = household_grade(conn)
    assert grade["state"] == "graded" and grade["letter"] == "A+"
    assert grade["score"] == 100
    assert grade["deductions"] == []
    assert all(c["points"] <= c["max_points"] for c in grade["components"])


def test_pending_costs_proportionally(conn, protected):
    for n in (1, 2, 3):
        _dev(conn, n)
    _dev(conn, 4, authorized=0)
    assert _comp(household_grade(conn), "devices_reviewed")["points"] == 22


def test_blocked_counts_as_reviewed(conn):
    _dev(conn, 1, authorized=2)
    assert _comp(household_grade(conn), "devices_reviewed")["points"] == 30


def test_ad_blocks_do_not_change_grade(conn, protected):
    did = _dev(conn, 1)
    before = household_grade(conn)["score"]
    for i in range(200):
        models.log_traffic(conn, device_id=did, domain=f"ads{i}.example", was_blocked=True)
    assert household_grade(conn)["score"] == before


def test_simulated_and_info_alerts_ignored(conn):
    _dev(conn, 1)
    models.create_alert(conn, None, "critical", "Odd", "Simulated for demonstration")
    models.create_alert(conn, None, "critical", "Simulated household activity", "x")
    for i in range(30):
        models.create_alert(conn, None, "info", f"FYI {i}", "")
    assert _comp(household_grade(conn), "threat_alerts")["points"] == 25


def test_ad_alert_flood_cheaper_than_one_critical(conn):
    tv = _dev(conn, 1, hostname="tv")
    for i in range(15):
        models.create_alert(conn, tv, "warning", f"Blocked DNS request: ads{i}.example", "x")
    flood = _comp(household_grade(conn), "threat_alerts")["points"]
    assert flood == 15  # capped at 10 points
    conn.execute("DELETE FROM alerts")
    models.create_alert(conn, tv, "critical", "Suspicious connection: 6.6.6.6", "bad")
    crit = _comp(household_grade(conn), "threat_alerts")["points"]
    assert crit < flood
    assert household_score(conn)["alert_penalty"] == 12


def test_known_tracker_block_alerts_ignored(conn):
    tv = _dev(conn, 1)
    models.create_alert(conn, tv, "warning", "Blocked DNS request: doubleclick.net", "x")
    assert _comp(household_grade(conn), "threat_alerts")["points"] == 25


def test_exposure_findings(conn):
    did = _dev(conn, 1)
    conn.execute(
        """INSERT INTO exposure_findings (device_id, finding_key, severity, title, description,
           recommendation, first_seen, last_seen) VALUES (?, 'rdp', 'critical', 'RDP', 'd', 'Close it', 'n', 'n')""",
        (did,),
    )
    conn.execute(
        """INSERT INTO exposure_findings (device_id, finding_key, severity, title, description,
           recommendation, first_seen, last_seen) VALUES (?, 'pending-authorization', 'warning', 'P', 'd', 'r', 'n', 'n')""",
        (did,),
    )
    grade = household_grade(conn)
    assert _comp(grade, "exposure_findings")["points"] == 9  # only the real one counts
    action = next(a for a in grade["actions"] if a["id"] == "fix-critical-findings")
    assert action["target"] == {"screen": "findings", "device_id": did}
    assert action["points_gain"] == 6


def test_kev_matches(conn):
    _dev(conn, 1, vendor="TP-Link Technologies", device_type="router")
    conn.execute(
        """INSERT INTO cisa_kev (cve_id, vendor_project, product, vulnerability_name, date_added, ransomware_use, updated_at)
           VALUES ('CVE-1', 'TP-Link', 'Router', 'Bug', date('now', '-30 days'), 'Unknown', 'n')"""
    )
    grade = household_grade(conn)
    assert _comp(grade, "vulnerabilities")["points"] == 7
    assert any(a["target"]["screen"] == "vulnerabilities" for a in grade["actions"])


def test_kev_empty_catalog_not_penalized(conn):
    _dev(conn, 1, vendor="TP-Link")
    comp = _comp(household_grade(conn), "vulnerabilities")
    assert comp["points"] == 10 and comp["status"] == "unknown"


def test_dns_disabled_costs_points(conn):
    _dev(conn, 1)
    grade = household_grade(conn)
    assert _comp(grade, "dns_filtering")["points"] == 0
    action = next(a for a in grade["actions"] if a["id"] == "enable-dns")
    assert action["points_gain"] == 12 and action["target"]["screen"] == "dns"  # explained on the Protection page


def test_dns_enabled_but_silent(conn, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    assert _comp(household_grade(conn), "dns_filtering")["points"] == 4


def test_blocklist_missing_and_stale(conn, monkeypatch):
    assert _comp(household_grade(conn), "blocklists")["points"] == 0
    monkeypatch.setattr(type(services.blocklists), "count", property(lambda self: 5))
    conn.execute(
        "INSERT INTO blocklist_metadata (source, domain_count, status, updated_at) "
        "VALUES ('x', 5, 'ok', '2020-01-01T00:00:00+00:00')"
    )
    grade = household_grade(conn)
    assert _comp(grade, "blocklists")["points"] == 4
    assert any(a["id"] == "update-blocklists" and a["target"]["screen"] == "blocklists" for a in grade["actions"])


def test_actions_ranked_and_capped(conn):
    for n in range(1, 13):
        _dev(conn, n, authorized=0, hostname=f"dev{n}")
    models.create_alert(conn, None, "critical", "Bad thing", "x")
    actions = household_grade(conn)["actions"]
    gains = [a["points_gain"] for a in actions if a["id"] != "more-improvements"]
    assert gains == sorted(gains, reverse=True)
    assert len(actions) <= 8
    assert actions[0]["id"] == "resolve-critical-alerts"
    assert actions[0]["target"]["screen"] == "alerts"


def test_household_score_keeps_legacy_fields(conn):
    _dev(conn, 1)
    result = household_score(conn)
    assert {"score", "device_average", "alert_penalty", "letter", "state", "headline", "grade"} <= set(result)
    assert result["score"] == result["grade"]["score"]


def test_scores_endpoint(client):
    body = client.get("/scores/household").json()
    assert set(body) == {"state", "letter", "score", "headline", "components", "deductions", "actions"}
    assert body["components"] and body["components"][0]["key"] == "devices_reviewed"
    assert "security_grade" in client.get("/dashboard").json()["status"]


def test_blocking_intruder_never_lowers_grade(conn):
    _dev(conn, 1)
    intruder = _dev(conn, 2, authorized=0, hostname="intruder")
    models.create_alert(conn, intruder, "critical", "Suspicious connection: 6.6.6.6", "bad")
    before = household_grade(conn)["score"]
    models.set_device_authorization(conn, intruder, 2)
    after = household_grade(conn)
    assert after["score"] >= before
    assert _comp(after, "threat_alerts")["points"] == 25


def test_needs_attention_device_costs_once(conn, monkeypatch):
    a = _dev(conn, 1)
    real = models.list_devices

    def fake(c):
        out = real(c)
        for d in out:
            d["trust"] = {"status": "needs_attention"}
        return out

    monkeypatch.setattr(models, "list_devices", fake)
    assert _comp(household_grade(conn), "devices_reviewed")["points"] == 28
    models.create_alert(conn, a, "warning", "Unusual queries", "x")
    assert _comp(household_grade(conn), "devices_reviewed")["points"] == 30


def test_deductions_list(conn):
    _dev(conn, 1, authorized=0)
    ded = household_grade(conn)["deductions"]
    assert {"label": "Devices reviewed", "points": -30, "count": 1} in ded
    assert any(d["label"] == "DNS filtering" for d in ded)


def test_stale_kev_catalog_small_penalty(conn):
    _dev(conn, 1)
    conn.execute(
        """INSERT INTO cisa_kev (cve_id, vendor_project, product, vulnerability_name, date_added, ransomware_use, updated_at)
           VALUES ('CVE-9', 'Nobody', 'X', 'Bug', '2020-01-01', 'Unknown', '2020-01-01T00:00:00+00:00')"""
    )
    assert _comp(household_grade(conn), "vulnerabilities")["points"] == 8


def _apply_all_gains(grade):
    return grade["score"] + sum(a["points_gain"] for a in grade["actions"])


def test_applying_all_actions_reaches_100(conn):
    for n in range(1, 15):
        _dev(conn, n, authorized=0, hostname=f"dev{n}")
    _dev(conn, 20, vendor="TP-Link")
    for i in range(3):
        models.create_alert(conn, None, "critical", f"Bad {i}", "x")
    for i in range(6):
        models.create_alert(conn, None, "warning", f"Odd {i}", "x")
    for i in range(3):
        conn.execute(
            """INSERT INTO exposure_findings (device_id, finding_key, severity, title, description,
               recommendation, first_seen, last_seen) VALUES (?, ?, 'critical', 'T', 'd', 'fix', 'n', 'n')""",
            (20, f"k{i}"),
        )
    grade = household_grade(conn)
    assert len(grade["actions"]) <= 8
    assert grade["actions"][-1]["id"] == "more-improvements"
    assert _apply_all_gains(grade) == 100


def test_gains_exact_with_awkward_device_counts(conn):
    for n in range(1, 8):
        _dev(conn, n, authorized=0)
    grade = household_grade(conn)
    assert _apply_all_gains(grade) == 100


def test_gains_exact_with_vulnerable_devices_and_stale_catalog(conn, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    for n in range(1, 6):
        _dev(conn, n, vendor="TP-Link Technologies", device_type="router")
    conn.execute(
        """INSERT INTO cisa_kev (cve_id, vendor_project, product, vulnerability_name, date_added, ransomware_use, updated_at)
           VALUES ('CVE-1', 'TP-Link', 'Router', 'Bug', date('now', '-30 days'), 'Unknown', '2020-01-01T00:00:00+00:00')"""
    )
    grade = household_grade(conn)
    assert _comp(grade, "vulnerabilities")["points"] == 0
    assert _apply_all_gains(grade) == 100


def test_all_devices_blocked(conn, protected):
    for n in (1, 2, 3):
        _dev(conn, n, authorized=2)
        models.create_alert(conn, n, "critical", "Suspicious connection: 6.6.6.6", "bad")
    grade = household_grade(conn)
    assert grade["state"] == "graded" and grade["score"] == 100


def test_only_simulated_alerts_is_still_getting_started(conn):
    models.create_alert(conn, None, "critical", "Simulated attack", "Simulated for demonstration")
    grade = household_grade(conn)
    assert grade["state"] == "getting_started"
    assert _comp(grade, "threat_alerts")["points"] == 25


def test_many_info_alerts_do_not_matter(conn, protected):
    _dev(conn, 1)
    for i in range(200):
        models.create_alert(conn, None, "info", f"FYI {i}", "")
    assert household_grade(conn)["score"] == 100


def test_ad_block_alerts_by_logged_category_are_ignored(conn, protected):
    did = _dev(conn, 1)
    for i in range(20):
        domain = f"ads{i}.example"
        models.log_traffic(conn, device_id=did, domain=domain, was_blocked=True, block_category="ads_trackers")
        models.create_alert(conn, did, "warning", f"Blocked DNS request: {domain}", "x")
    assert household_grade(conn)["score"] == 100


def test_logged_threat_block_alert_counts(conn, protected):
    did = _dev(conn, 1)
    models.log_traffic(conn, device_id=did, domain="evil.example", was_blocked=True, block_category="threat")
    models.create_alert(conn, did, "warning", "Blocked DNS request: evil.example", "x")
    assert _comp(household_grade(conn), "threat_alerts")["points"] == 22


def test_failed_dns_proxy_is_not_answering(conn, monkeypatch):
    class Failed:
        failure = "port in use"

    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(services, "dns_proxy", Failed())
    conn.execute(
        "INSERT INTO traffic_logs (domain, was_blocked, created_at) VALUES ('a.com', 0, '2020-01-01T00:00:00+00:00')"
    )
    assert _comp(household_grade(conn), "dns_filtering")["points"] == 4


@pytest.mark.parametrize("level,points", [("protected", 12), ("partial", 8), ("unprotected", 4), ("off", 0)])
def test_dns_points_follow_protection_level(conn, monkeypatch, level, points):
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    _set_level(monkeypatch, level)
    _dev(conn, 1)
    grade = household_grade(conn)
    assert _comp(grade, "dns_filtering")["points"] == points
    assert grade["score"] == sum(c["points"] for c in grade["components"])
    assert _apply_all_gains(grade) == 100


def test_dns_grade_calls_protection_once_with_proxy(conn, monkeypatch):
    calls = []
    proxy = object()
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(services, "dns_proxy", proxy)

    def fake(c, p, now=None):
        calls.append(p)
        return {"level": "protected", "headline": "ok"}

    monkeypatch.setattr(protection, "protection_status", fake)
    household_grade(conn)
    assert calls == [proxy]


def test_dns_partial_with_real_protection_status(conn, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(services, "dns_proxy", object())
    a, b = _dev(conn, 1), _dev(conn, 2)
    conn.execute("UPDATE devices SET last_seen = ?, first_seen = '2020-01-01T00:00:00+00:00'", (models._now(),))
    models.log_traffic(conn, device_id=a, domain="example.com")
    assert _comp(household_grade(conn), "dns_filtering")["points"] == 8
    models.log_traffic(conn, device_id=b, domain="example.com")
    assert _comp(household_grade(conn), "dns_filtering")["points"] == 12


@pytest.mark.parametrize("score,letter", [(100, "A+"), (97, "A+"), (96, "A"), (90, "A"), (89, "B"),
                                           (80, "B"), (79, "C"), (70, "C"), (69, "D"), (60, "D"), (59, "F"), (0, "F")])
def test_letter_thresholds(score, letter):
    from backend.monitor.household_grade import _letter

    assert _letter(score) == letter
