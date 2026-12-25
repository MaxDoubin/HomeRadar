"""End-to-end checks that the overhaul features work together through the HTTP API.

One household story per test, driven through TestClient only (devices are
"discovered" with the same ``models.upsert_device`` call the scanner uses):
family pause fan-out, approve-before-access quarantine, the household allowlist,
the activity timeline, impact numbers, protection status and the privacy export.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from backend import config, protection, quarantine, services
from backend.db import models
from backend.dns import categories


@pytest.fixture(autouse=True)
def _stable_environment(monkeypatch):
    """No real network identity, and no DNS proxy unless a test installs one."""
    monkeypatch.setattr(quarantine, "_gateway_ips", lambda: {"10.0.0.1"})
    monkeypatch.setattr(quarantine, "_local_ips", lambda: {"10.0.0.2"})
    monkeypatch.setattr(protection, "lan_ipv4", lambda: "10.0.0.2")
    monkeypatch.setattr(services, "dns_proxy", None)


def _discover(db_path, mac, ip, hostname="gadget", device_type="unknown"):
    with models.get_conn(db_path) as conn:
        return models.upsert_device(
            conn, mac=mac, ip=ip, hostname=hostname, vendor=None, device_type=device_type
        )


def _parse(value):
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _timeline(client, **params):
    resp = client.get("/timeline", params={"limit": 200, **params})
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


def _event_types(items):
    return [item["meta"].get("event_type") for item in items]


@pytest.fixture
def household(client, auth_headers, patched_db, patched_blocklists):
    """A person with two assigned devices and one blocked ad domain."""
    patched_blocklists.replace({"ads.example.com"})
    tablet = _discover(patched_db, "AA:BB:CC:00:00:01", "10.0.0.11", "tablet")
    phone = _discover(patched_db, "AA:BB:CC:00:00:02", "10.0.0.12", "phone")
    created = client.post(
        "/people", json={"name": "Mia", "role": "kid", "emoji": "🦊"}, headers=auth_headers
    )
    assert created.status_code == 201, created.text
    person = created.json()
    assigned = client.put(
        f"/people/{person['id']}/devices", json={"device_ids": [tablet, phone]}, headers=auth_headers
    )
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["device_ids"] == sorted([tablet, phone])
    return {"person_id": person["id"], "devices": [tablet, phone]}


# ---- family pause ---------------------------------------------------------

def test_writes_require_pairing_token(client, household):
    pid = household["person_id"]
    assert client.post("/people", json={"name": "Sam"}).status_code in (401, 403)
    assert client.post(f"/people/{pid}/pause", json={"duration": "1h"}).status_code in (401, 403)
    assert client.put("/settings/quarantine", json={"mode": "block"}).status_code in (401, 403)
    assert client.post("/dns/allow", json={"domain": "ads.example.com"}).status_code in (401, 403)


def test_pausing_a_person_pauses_both_devices_and_resume_clears(client, auth_headers, household):
    pid, devices = household["person_id"], household["devices"]
    before = datetime.now(timezone.utc)
    paused = client.post(f"/people/{pid}/pause", json={"duration": "1h"}, headers=auth_headers)
    assert paused.status_code == 200, paused.text
    body = paused.json()
    assert body["paused"] is True
    assert body["device_ids"] == sorted(devices)

    for device_id in devices:
        policy = client.get(f"/devices/{device_id}/policy").json()
        assert policy["paused_until"], policy
        delta = _parse(policy["paused_until"]) - before
        assert timedelta(minutes=55) < delta < timedelta(minutes=65)
        # the pause is enforced, and no allow entry can override it
        check = client.get("/dns/check", params={"domain": "example.org", "device_id": device_id}).json()
        assert check["blocked"] is True
        assert check["overridable"] is False
        assert "paused" in check["explanation"]

    resumed = client.delete(f"/people/{pid}/pause", headers=auth_headers)
    assert resumed.status_code == 200
    assert resumed.json()["paused"] is False
    for device_id in devices:
        assert not client.get(f"/devices/{device_id}/policy").json().get("paused_until")
        check = client.get("/dns/check", params={"domain": "example.org", "device_id": device_id}).json()
        assert check["blocked"] is False


def test_device_assigned_while_person_is_paused_inherits_the_pause(
    client, auth_headers, household, patched_db
):
    pid = household["person_id"]
    client.post(f"/people/{pid}/pause", json={"duration": "1h"}, headers=auth_headers)
    console = _discover(patched_db, "AA:BB:CC:00:00:03", "10.0.0.13", "console")
    added = client.post(f"/people/{pid}/devices", json={"device_ids": [console]}, headers=auth_headers)
    assert added.status_code == 200, added.text
    assert console in added.json()["device_ids"]
    assert client.get(f"/devices/{console}/policy").json()["paused_until"]


# ---- quarantine -----------------------------------------------------------

def test_quarantine_holds_new_device_until_approved(client, auth_headers, household, patched_db):
    assert client.get("/settings/quarantine").json()["mode"] == "off"
    enabled = client.put("/settings/quarantine", json={"mode": "block"}, headers=auth_headers)
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["mode"] == "block"
    assert enabled.json()["activated_at"]

    stranger = _discover(patched_db, "AA:BB:CC:00:00:99", "10.0.0.99", "stranger")
    waiting = client.get("/quarantine/devices").json()
    assert [item["id"] for item in waiting] == [stranger]
    assert waiting[0]["status"] == "waiting"
    # devices known before quarantine was switched on are never held
    assert not set(household["devices"]) & {item["id"] for item in waiting}
    with models.get_conn(patched_db) as conn:
        assert quarantine.is_quarantined(conn, stranger) is True
        assert quarantine.dns_decision(conn, stranger, "example.org").blocked is True

    approved = client.patch(
        f"/devices/{stranger}/authorization", json={"state": 1}, headers=auth_headers
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["is_authorized"] == 1
    assert client.get("/quarantine/devices").json() == []
    with models.get_conn(patched_db) as conn:
        assert quarantine.is_quarantined(conn, stranger) is False

    types = _event_types(_timeline(client, device_id=stranger))
    assert "device_quarantined" in types
    assert "device_approved" in types
    assert "authorization_changed" in types


def test_quarantine_rejects_unknown_mode(client, auth_headers):
    resp = client.put("/settings/quarantine", json={"mode": "lockdown"}, headers=auth_headers)
    assert resp.status_code == 422
    assert client.get("/settings/quarantine").json()["mode"] == "off"


def test_dns_check_reports_quarantined_device_as_blocked(client, auth_headers, patched_db):
    client.put("/settings/quarantine", json={"mode": "block"}, headers=auth_headers)
    stranger = _discover(patched_db, "AA:BB:CC:00:00:98", "10.0.0.98", "stranger")
    check = client.get("/dns/check", params={"domain": "example.org", "device_id": stranger}).json()
    assert check["blocked"] is True
    assert check["category"] == categories.QUARANTINE
    assert check["overridable"] is False


# ---- allowlist ------------------------------------------------------------

def test_household_allowlist_entry_unblocks_domain(client, auth_headers, household):
    device_id = household["devices"][0]
    blocked = client.get("/dns/check", params={"domain": "ads.example.com"}).json()
    assert blocked["blocked"] is True
    assert blocked["overridable"] is True
    assert blocked["allowed_by"] is None

    added = client.post(
        "/dns/allow", json={"domain": "ads.example.com", "scope": "household"}, headers=auth_headers
    )
    assert added.status_code == 201, added.text
    assert added.json()["domain"] == "ads.example.com"
    listed = client.get("/dns/allow").json()
    assert [entry["domain"] for entry in listed["household"]] == ["ads.example.com"]
    assert listed["devices"] == []

    for params in ({"domain": "ads.example.com"}, {"domain": "ads.example.com", "device_id": device_id}):
        allowed = client.get("/dns/check", params=params).json()
        assert allowed["blocked"] is False
        assert allowed["reason"] is None
        assert allowed["allowed_by"]
        assert allowed["matched_rule"] == "ads.example.com"

    removed = client.delete("/dns/allow/ads.example.com", headers=auth_headers)
    assert removed.status_code == 200
    assert client.get("/dns/check", params={"domain": "ads.example.com"}).json()["blocked"] is True


def test_allowlist_does_not_override_a_person_pause(client, auth_headers, household):
    pid, device_id = household["person_id"], household["devices"][0]
    client.post("/dns/allow", json={"domain": "ads.example.com"}, headers=auth_headers)
    client.post(f"/people/{pid}/pause", json={"duration": "1h"}, headers=auth_headers)
    check = client.get("/dns/check", params={"domain": "ads.example.com", "device_id": device_id}).json()
    assert check["blocked"] is True
    assert check["overridable"] is False
    assert check["allowed_by"] is None


# ---- timeline -------------------------------------------------------------

def _run_story(client, auth_headers, household, patched_db):
    pid = household["person_id"]
    client.post(f"/people/{pid}/pause", json={"duration": "1h"}, headers=auth_headers)
    client.put("/settings/quarantine", json={"mode": "block"}, headers=auth_headers)
    stranger = _discover(patched_db, "AA:BB:CC:00:00:99", "10.0.0.99", "stranger")
    client.patch(f"/devices/{stranger}/authorization", json={"state": 1}, headers=auth_headers)
    client.post("/dns/allow", json={"domain": "ads.example.com"}, headers=auth_headers)
    return stranger


def test_timeline_shows_the_household_story(client, auth_headers, household, patched_db):
    pid = household["person_id"]
    stranger = _run_story(client, auth_headers, household, patched_db)

    body = client.get("/timeline", params={"limit": 200}).json()
    assert {"items", "limit", "next_cursor", "prev_cursor", "has_more"} <= set(body)
    items = body["items"]
    for item in items:
        assert {"id", "ts", "kind", "severity", "title", "detail", "device_id", "meta"} <= set(item)
    stamps = [item["ts"] for item in items]
    assert stamps == sorted(stamps, reverse=True)

    types = _event_types(items)
    for expected in ("person_created", "person_paused", "device_quarantined", "device_approved"):
        assert expected in types, types

    pause = next(i for i in items if i["meta"].get("event_type") == "person_paused")
    assert pause["kind"] == "pause"
    assert "Mia" in pause["title"]
    assert pause["meta"]["person_id"] == pid
    assert pause["meta"]["duration"] == "1h"
    approval = next(i for i in items if i["kind"] == "approval")
    assert approval["device_id"] == stranger

    # filters
    pauses = _timeline(client, kind="pauses")
    assert pauses and {i["kind"] for i in pauses} == {"pause"}
    assert all(i["device_id"] == stranger for i in _timeline(client, device_id=stranger))
    assert client.get("/timeline", params={"kind": "nonsense"}).status_code == 422

    # cursor paging walks every item exactly once
    seen, cursor = [], None
    for _ in range(len(items) + 2):
        params = {"limit": 2, **({"before": cursor} if cursor else {})}
        page = client.get("/timeline", params=params).json()
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if not page["has_more"]:
            break
    assert seen == [i["id"] for i in items]


def test_timeline_person_filter_includes_that_persons_pause(client, auth_headers, household):
    pid = household["person_id"]
    client.post(f"/people/{pid}/pause", json={"duration": "1h"}, headers=auth_headers)
    types = _event_types(_timeline(client, person_id=pid))
    assert "person_paused" in types


def test_timeline_records_allowlist_change(client, auth_headers, household):
    client.post("/dns/allow", json={"domain": "ads.example.com"}, headers=auth_headers)
    client.delete("/dns/allow/ads.example.com", headers=auth_headers)
    changes = [i for i in _timeline(client, kind="protection") if i["meta"].get("domain")]
    assert [i["detail"] for i in changes] == [
        "ads.example.com was taken off the allowed list",
        "ads.example.com is now always allowed for the whole household",
    ]
    assert all(i["kind"] == "protection_change" for i in changes)
    assert changes[0]["meta"]["setting"] == "dns_allowlist"
    assert changes[0]["meta"]["scope"] == "household"


def test_timeline_records_quarantine_mode_change(client, auth_headers, household):
    client.put("/settings/quarantine", json={"mode": "block"}, headers=auth_headers)
    # saving the same mode again is not a change
    client.put("/settings/quarantine", json={"mode": "block"}, headers=auth_headers)
    changes = [
        i for i in _timeline(client, kind="protection")
        if i["meta"].get("setting") == "quarantine_mode"
    ]
    assert len(changes) == 1
    assert changes[0]["kind"] == "protection_change"
    assert changes[0]["detail"].startswith("Quarantine was turned on")
    assert changes[0]["meta"]["value"] == "block" and changes[0]["meta"]["previous"] == "off"


def test_dns_check_survives_guest_limited_quarantine(client, auth_headers, patched_db):
    """Guest-limited mode hands decide() a plain policy decision with no category."""
    client.put("/settings/quarantine", json={"mode": "guest_limited"}, headers=auth_headers)
    guest = _discover(patched_db, "AA:BB:CC:00:00:97", "10.0.0.97", "guest")
    assert client.put(
        f"/devices/{guest}/policy",
        json={"internet_enabled": False, "blocked_domains": [], "allowed_domains": []},
        headers=auth_headers,
    ).status_code == 200
    check = client.get("/dns/check", params={"domain": "example.org", "device_id": guest})
    assert check.status_code == 200, check.text
    assert check.json()["blocked"] is True and check.json()["overridable"] is False


# ---- who may read ---------------------------------------------------------

REMOTE = ("203.0.113.7", 50000)
HOUSEHOLD_READS = (
    "/people", "/timeline", "/timeline/weekly-summary", "/impact", "/dns/allow",
    "/dns/check?domain=example.org", "/settings/quarantine", "/quarantine/devices",
    "/protection/status", "/privacy/export",
)


def test_unpaired_remote_client_cannot_read_the_household(app, auth_headers, household):
    from fastapi.testclient import TestClient

    with TestClient(app, client=REMOTE) as remote:
        for path in HOUSEHOLD_READS:
            assert remote.get(path).status_code == 401, path
        for path in HOUSEHOLD_READS:
            assert remote.get(path, headers=auth_headers).status_code == 200, path


def test_unknown_host_header_is_refused(client, auth_headers, household):
    resp = client.get("/timeline", headers={**auth_headers, "Host": "evil.example"})
    assert resp.status_code in (400, 403, 421), resp.status_code
    assert "items" not in resp.text


# ---- impact / weekly summary ---------------------------------------------

def test_impact_and_weekly_summary_shapes(client, auth_headers, household, patched_db):
    _run_story(client, auth_headers, household, patched_db)

    impact = client.get("/impact").json()
    for key in ("threats_stopped", "trackers_blocked", "devices_protected", "days_protected"):
        assert isinstance(impact[key]["value"], int), key
        assert impact[key]["value"] >= 0
        assert isinstance(impact[key]["label"], str) and impact[key]["label"]
    assert impact["devices_protected"]["value"] == 3

    summary = client.get("/timeline/weekly-summary").json()
    assert set(summary) >= {"period", "counts", "highlights", "headline"}
    assert _parse(summary["period"]["start"]) < _parse(summary["period"]["end"])
    counts = summary["counts"]
    for key in (
        "new_devices", "approvals", "blocks", "alerts_raised", "alerts_resolved",
        "threats_stopped", "trackers_blocked", "protection_changes", "pauses", "score_changes",
    ):
        assert isinstance(counts[key], int) and counts[key] >= 0, key
    assert counts["approvals"] == 1
    assert counts["pauses"] >= 1
    assert isinstance(summary["highlights"], list)
    assert isinstance(summary["headline"], str) and summary["headline"]
    assert "text" not in summary

    text = client.get("/timeline/weekly-summary", params={"format": "text"}).json()
    assert isinstance(text["text"], str) and text["text"].strip()
    assert text["counts"] == counts
    assert client.get("/timeline/weekly-summary", params={"format": "xml"}).status_code == 422


# ---- protection status ----------------------------------------------------

def test_protection_status_is_off_when_dns_disabled(client, household, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    body = client.get("/protection/status").json()
    assert body["level"] == "off"
    assert body["dns_filtering_enabled"] is False
    assert body["protected_devices"] == 0
    assert isinstance(body["headline"], str) and "protected" not in body["level"]


def test_protection_status_is_not_off_when_dns_enabled(client, household, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(services, "dns_proxy", type("P", (), {"failure": None})())
    body = client.get("/protection/status").json()
    assert body["level"] != "off"
    assert body["dns_filtering_enabled"] is True


# ---- privacy export -------------------------------------------------------

def test_privacy_export_contains_the_story_but_no_secrets(
    client, auth_headers, auth_token, household, patched_db
):
    _run_story(client, auth_headers, household, patched_db)
    with models.get_conn(patched_db) as conn:
        models.set_settings(conn, {
            "smtp_password": "hunter2-super-secret",
            "smtp_user": "owner@example.test",
            "webhook_api_key": "key-abc-123-xyz",
            "household_timezone": "UTC",
        })

    assert client.get("/privacy/export").status_code in (401, 403)
    resp = client.get("/privacy/export", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    assert "attachment" in resp.headers["content-disposition"]
    raw = resp.text
    for secret in (auth_token, "hunter2-super-secret", "owner@example.test", "key-abc-123-xyz"):
        assert secret not in raw

    data = resp.json()
    assert {"exported_at", "note", "devices", "events", "settings"} <= set(data)
    assert data["settings"]["household_timezone"] == "UTC"
    assert data["settings"]["quarantine_mode"] == "block"
    for key in data["settings"]:
        assert not key.startswith("pairing_")
        assert "password" not in key and "token" not in key and "key" not in key
    assert len(data["devices"]) == 3
    exported_types = {event["event_type"] for event in data["events"]}
    assert {"person_paused", "device_quarantined", "device_approved"} <= exported_types

    archive = client.get("/privacy/export", params={"format": "csv"}, headers=auth_headers)
    assert archive.status_code == 200
    assert archive.headers["content-type"] == "application/zip"
    for secret in (auth_token, "hunter2-super-secret", "key-abc-123-xyz"):
        assert secret.encode() not in archive.content
