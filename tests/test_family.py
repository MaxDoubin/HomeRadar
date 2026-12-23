"""Family profiles: people, pauses with expiry, weekly bedtimes, summary."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from backend import family
from backend.db import models
from backend.dns import policy as dns_policy
from backend.dns.policy import PAUSE_FOREVER, evaluate_policy
from backend.insights.bedtime import list_bedtimes

NY = ZoneInfo("America/New_York")


def _device(db_path, mac="AA:BB:CC:00:00:01", ip="10.0.0.5", last_seen=None):
    with models.get_conn(db_path) as conn:
        device_id = models.upsert_device(conn, mac, ip, "tablet", "Acme")
        if last_seen:
            conn.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (last_seen, device_id))
    return device_id


def _person(client, headers, name="Mia", **extra):
    resp = client.post("/people", json={"name": name, **extra}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _policy(db_path, device_id):
    with models.get_conn(db_path) as conn:
        return models.get_device_policy(conn, device_id)


def _freeze(monkeypatch, moment):
    monkeypatch.setattr(family, "household_now", lambda tz=None: moment.astimezone(NY))


# --- CRUD / validation / auth -------------------------------------------------

def test_people_crud_and_validation(client, auth_headers):
    mia = _person(client, auth_headers, emoji="🦊", color="#aabbcc", role="teen")
    assert mia["role"] == "teen" and mia["emoji"] == "🦊" and mia["device_ids"] == []
    assert mia["paused"] is False
    assert client.get("/people").json()[0]["name"] == "Mia"
    assert client.get(f"/people/{mia['id']}").json()["color"] == "#aabbcc"

    patched = client.patch(f"/people/{mia['id']}", json={"role": "adult", "name": " Maya "}, headers=auth_headers)
    assert patched.json()["role"] == "adult" and patched.json()["name"] == "Maya"

    assert client.post("/people", json={"name": "maya"}, headers=auth_headers).status_code == 409
    assert client.post("/people", json={"name": "X", "role": "pet"}, headers=auth_headers).status_code == 422
    assert client.post("/people", json={"name": "  "}, headers=auth_headers).status_code == 422
    assert client.post("/people", json={"name": "Z", "color": "red"}, headers=auth_headers).status_code == 422
    assert client.get("/people/999").status_code == 404

    assert client.delete(f"/people/{mia['id']}", headers=auth_headers).json()["deleted"] is True
    assert client.get(f"/people/{mia['id']}").status_code == 404


def test_mutations_require_token(client, patched_db):
    device_id = _device(patched_db)
    calls = [
        ("post", "/people", {"name": "A"}),
        ("patch", "/people/1", {"name": "B"}),
        ("delete", "/people/1", None),
        ("put", "/people/1/devices", {"device_ids": []}),
        ("post", "/people/1/pause", {"duration": "1h"}),
        ("delete", "/people/1/pause", None),
        ("put", "/people/1/schedule", {}),
        ("post", f"/devices/{device_id}/pause", {"duration": "1h"}),
        ("delete", f"/devices/{device_id}/pause", None),
    ]
    for method, path, body in calls:
        resp = getattr(client, method)(path, **({"json": body} if body is not None else {}))
        assert resp.status_code == 401, (method, path)


def test_assignment_adds_person_id_and_one_person_per_device(client, auth_headers, patched_db):
    device_id = _device(patched_db)
    mia = _person(client, auth_headers)
    sam = _person(client, auth_headers, name="Sam")
    out = client.put(f"/people/{mia['id']}/devices", json={"device_ids": [device_id]}, headers=auth_headers)
    assert out.json()["device_ids"] == [device_id]
    assert client.get(f"/devices/{device_id}").json()["person_id"] == mia["id"]
    # moving it to Sam takes it away from Mia
    client.post(f"/people/{sam['id']}/devices", json={"device_ids": [device_id]}, headers=auth_headers)
    assert client.get(f"/people/{mia['id']}").json()["device_ids"] == []
    assert client.get(f"/devices/{device_id}").json()["person_id"] == sam["id"]
    assert client.delete(f"/people/{sam['id']}/devices/{device_id}", headers=auth_headers).json()["device_ids"] == []
    assert client.get(f"/devices/{device_id}").json()["person_id"] is None
    assert client.put(f"/people/{mia['id']}/devices", json={"device_ids": [999]}, headers=auth_headers).status_code == 404


def test_delete_person_unassigns_devices_and_clears_effects(client, auth_headers, patched_db):
    device_id = _device(patched_db)
    mia = _person(client, auth_headers)
    client.put(f"/people/{mia['id']}/devices", json={"device_ids": [device_id]}, headers=auth_headers)
    client.put(
        f"/people/{mia['id']}/schedule",
        json={"school_start": "21:00", "school_end": "07:00", "weekend_start": "23:00", "weekend_end": "08:00"},
        headers=auth_headers,
    )
    client.post(f"/people/{mia['id']}/pause", json={"duration": "until_resumed"}, headers=auth_headers)
    policy = _policy(patched_db, device_id)
    assert policy["school_start"] == "21:00" and policy["paused_until"] == PAUSE_FOREVER

    out = client.delete(f"/people/{mia['id']}", headers=auth_headers).json()
    assert out["unassigned_device_ids"] == [device_id]
    assert client.get(f"/devices/{device_id}").json()["person_id"] is None
    policy = _policy(patched_db, device_id)
    assert policy["school_start"] is None and policy["paused_until"] is None
    assert not evaluate_policy(policy, "example.com", datetime(2026, 1, 1, 23, tzinfo=NY)).blocked


# --- pauses --------------------------------------------------------------------

def test_compute_pause_durations_across_dst():
    wake = time(7, 0)
    start = datetime(2026, 3, 8, 1, 30, tzinfo=NY)  # EST, DST starts 02:00 that night
    one_hour = datetime.fromisoformat(family.compute_pause_until("1h", start, wake))
    assert one_hour - start.astimezone(timezone.utc) == timedelta(hours=1)
    # 1h from 01:30 EST lands at 03:30 EDT (the 02:00 hour doesn't exist)
    assert one_hour.astimezone(NY).hour == 3

    # before the change: 07:00 EST is 12:00 UTC
    before = datetime(2026, 3, 6, 22, 0, tzinfo=NY)
    assert datetime.fromisoformat(family.compute_pause_until("tomorrow", before, wake)) == datetime(2026, 3, 7, 12, 0, tzinfo=timezone.utc)
    # evening before the change: the next 07:00 is EDT (11:00 UTC), 9 hours away
    evening = datetime(2026, 3, 7, 22, 0, tzinfo=NY)
    until = datetime.fromisoformat(family.compute_pause_until("tomorrow", evening, wake))
    assert until == datetime(2026, 3, 8, 11, 0, tzinfo=timezone.utc)
    evening2 = datetime(2026, 3, 8, 22, 0, tzinfo=NY)
    until2 = datetime.fromisoformat(family.compute_pause_until("tomorrow", evening2, wake))
    assert until2 == datetime(2026, 3, 9, 11, 0, tzinfo=timezone.utc)  # EDT

    # fall back: 90 minutes across the repeated hour is still 90 absolute minutes
    fall = datetime(2026, 11, 1, 0, 30, tzinfo=NY)
    fifteen = datetime.fromisoformat(family.compute_pause_until("15m", fall, wake))
    assert fifteen - fall.astimezone(timezone.utc) == timedelta(minutes=15)


def test_until_tomorrow_morning(monkeypatch):
    wake = time(7, 0)
    after_midnight = datetime(2026, 5, 5, 2, 0, tzinfo=NY)
    assert datetime.fromisoformat(family.compute_pause_until("tomorrow", after_midnight, wake)).astimezone(NY) == datetime(2026, 5, 5, 7, 0, tzinfo=NY)
    evening = datetime(2026, 5, 5, 20, 0, tzinfo=NY)
    assert datetime.fromisoformat(family.compute_pause_until("tomorrow", evening, wake)).astimezone(NY) == datetime(2026, 5, 6, 7, 0, tzinfo=NY)
    exactly = datetime(2026, 5, 5, 7, 0, tzinfo=NY)
    assert datetime.fromisoformat(family.compute_pause_until("tomorrow", exactly, wake)).astimezone(NY).day == 6
    with pytest.raises(ValueError):
        family.compute_pause_until("2h", evening, wake)


def test_device_pause_expires_automatically_across_midnight(client, auth_headers, patched_db, monkeypatch):
    device_id = _device(patched_db)
    start = datetime(2026, 6, 10, 23, 50, tzinfo=NY)
    _freeze(monkeypatch, start)
    out = client.post(f"/devices/{device_id}/pause", json={"duration": "1h"}, headers=auth_headers).json()
    assert out["paused"] is True and out["paused_until"]
    policy = _policy(patched_db, device_id)
    assert policy["internet_enabled"] is True  # pause is time-based, not the hard switch

    d = evaluate_policy(policy, "example.com", start + timedelta(minutes=5))
    assert d.blocked and d.reason == "internet paused for device"
    assert evaluate_policy(policy, "example.com", datetime(2026, 6, 11, 0, 30, tzinfo=NY)).blocked
    assert not evaluate_policy(policy, "example.com", datetime(2026, 6, 11, 0, 50, tzinfo=NY)).blocked
    # evaluate in another timezone: instants are absolute
    assert not evaluate_policy(policy, "example.com", datetime(2026, 6, 11, 5, 0, tzinfo=timezone.utc)).blocked

    resumed = client.delete(f"/devices/{device_id}/pause", headers=auth_headers).json()
    assert resumed["paused"] is False
    assert not evaluate_policy(_policy(patched_db, device_id), "example.com", start).blocked


def test_person_pause_fans_out_and_resumes(client, auth_headers, patched_db, monkeypatch):
    d1 = _device(patched_db)
    d2 = _device(patched_db, mac="AA:BB:CC:00:00:02", ip="10.0.0.6")
    mia = _person(client, auth_headers)
    client.put(f"/people/{mia['id']}/devices", json={"device_ids": [d1, d2]}, headers=auth_headers)
    start = datetime(2026, 3, 8, 22, 0, tzinfo=NY)
    _freeze(monkeypatch, start)
    out = client.post(f"/people/{mia['id']}/pause", json={"duration": "tomorrow"}, headers=auth_headers).json()
    assert out["paused"] is True
    # In the household's own time, exactly as the bedtime cards get it for the devices.
    assert out["paused_until"] == "2026-03-09T07:00:00-04:00"
    with models.get_conn(patched_db) as conn:
        assert {d["paused_until"] for d in list_bedtimes(conn, start)["devices"]} == {out["paused_until"]}
    for device_id in (d1, d2):
        assert evaluate_policy(_policy(patched_db, device_id), "x.com", start + timedelta(hours=8)).blocked
        assert not evaluate_policy(_policy(patched_db, device_id), "x.com", datetime(2026, 3, 9, 7, 1, tzinfo=NY)).blocked
    forever = client.post(f"/people/{mia['id']}/pause", json={"duration": "until_resumed"}, headers=auth_headers).json()
    assert forever["paused_indefinitely"] is True and forever["paused_until"] is None
    assert evaluate_policy(_policy(patched_db, d1), "x.com", start + timedelta(days=400)).blocked
    assert client.delete(f"/people/{mia['id']}/pause", headers=auth_headers).json()["paused"] is False
    assert not evaluate_policy(_policy(patched_db, d1), "x.com", start).blocked
    assert client.post(f"/people/{mia['id']}/pause", json={"duration": "5m"}, headers=auth_headers).status_code == 422


def test_wake_time_setting_changes_tomorrow(client, auth_headers, patched_db, monkeypatch):
    device_id = _device(patched_db)
    with models.get_conn(patched_db) as conn:
        models.set_settings(conn, {"wake_time": "06:30"})
    _freeze(monkeypatch, datetime(2026, 5, 5, 21, 0, tzinfo=NY))
    out = client.post(f"/devices/{device_id}/pause", json={"duration": "tomorrow"}, headers=auth_headers).json()
    assert datetime.fromisoformat(out["paused_until"]).astimezone(NY) == datetime(2026, 5, 6, 6, 30, tzinfo=NY)


# --- weekly bedtimes -----------------------------------------------------------

SCHEDULE = {"school_start": "21:00", "school_end": "07:00", "weekend_start": "23:00", "weekend_end": "09:00"}


def test_weekly_window_selection_by_night():
    policy = dict(SCHEDULE, internet_enabled=True)

    def blocked(y, m, d, h, mi=0):
        return evaluate_policy(policy, "a.com", datetime(y, m, d, h, mi, tzinfo=NY)).blocked

    # 2026-01-05 is a Monday
    assert blocked(2026, 1, 5, 21, 30)      # Mon night, school 21:00
    assert not blocked(2026, 1, 5, 20, 59)
    assert not blocked(2026, 1, 9, 21, 30)  # Fri night uses the weekend 23:00 start
    assert blocked(2026, 1, 9, 23, 30)
    assert blocked(2026, 1, 10, 8, 30)      # Sat morning belongs to Fri night (ends 09:00)
    assert not blocked(2026, 1, 10, 9, 0)
    assert not blocked(2026, 1, 10, 22, 0)  # Sat night: weekend 23:00
    assert blocked(2026, 1, 10, 23, 15)
    assert blocked(2026, 1, 11, 8, 59)      # Sun morning belongs to Sat night
    assert not blocked(2026, 1, 11, 9, 0)
    assert blocked(2026, 1, 11, 21, 30)     # Sun night is a school night
    assert blocked(2026, 1, 12, 6, 59)      # Mon morning after Sun night: ends 07:00
    assert not blocked(2026, 1, 12, 7, 0)


def test_the_next_bedtime_after_midnight_is_announced_for_the_right_night():
    night_owl = {"school_start": "21:00", "school_end": "07:00",
                 "weekend_start": "00:30", "weekend_end": "09:00"}
    after_midnight = (time(0, 30), time(9, 0))
    # Friday 13 March 2026, 8 PM: nothing until half past midnight, on Saturday's date.
    friday = datetime(2026, 3, 13, 20, 0)
    assert dns_policy.active_span(night_owl, friday) is None
    assert dns_policy.upcoming_window(night_owl, friday) == after_midnight
    assert dns_policy.next_window_change(night_owl, friday) == datetime(2026, 3, 14, 0, 30)
    # Ten minutes past midnight the same bedtime is still ahead.
    assert dns_policy.upcoming_window(night_owl, datetime(2026, 3, 14, 0, 10)) == after_midnight
    opens, closes, _ = dns_policy.active_span(night_owl, datetime(2026, 3, 15, 1, 0))
    assert (opens, closes) == (datetime(2026, 3, 15, 0, 30), datetime(2026, 3, 15, 9, 0))
    # After Saturday night comes Sunday, a school night.
    assert dns_policy.next_window_change(night_owl, datetime(2026, 3, 15, 9, 0)) == datetime(2026, 3, 15, 21, 0)
    # One bedtime for every night means the same as before.
    every_night = {"block_start": "00:30", "block_end": "06:00"}
    for day in range(9, 16):
        assert dns_policy.active_span(every_night, datetime(2026, 3, day, 3, 0))
        assert dns_policy.next_window_change(every_night, datetime(2026, 3, day, 12, 0)) == datetime(2026, 3, day + 1, 0, 30)


def test_old_single_bedtime_unchanged_and_weekly_fallback(client, auth_headers, patched_db):
    device_id = _device(patched_db)
    resp = client.put(
        f"/devices/{device_id}/policy",
        json={"internet_enabled": True, "block_start": "22:00", "block_end": "06:00"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    policy = _policy(patched_db, device_id)
    assert evaluate_policy(policy, "a.com", datetime(2026, 1, 9, 22, 30)).blocked   # every night
    assert evaluate_policy(policy, "a.com", datetime(2026, 1, 6, 5, 0)).blocked
    assert not evaluate_policy(policy, "a.com", datetime(2026, 1, 6, 12, 0)).blocked
    # a weekend-only person schedule falls back to the legacy window on school nights
    mia = _person(client, auth_headers)
    client.put(f"/people/{mia['id']}/devices", json={"device_ids": [device_id]}, headers=auth_headers)
    client.put(f"/people/{mia['id']}/schedule", json={"weekend_start": "23:30", "weekend_end": "10:00"}, headers=auth_headers)
    policy = _policy(patched_db, device_id)
    assert policy["block_start"] == "22:00"  # legacy fields untouched
    assert evaluate_policy(policy, "a.com", datetime(2026, 1, 6, 22, 30)).blocked   # Tue night: legacy
    assert not evaluate_policy(policy, "a.com", datetime(2026, 1, 9, 22, 30)).blocked  # Fri: weekend pair
    assert evaluate_policy(policy, "a.com", datetime(2026, 1, 9, 23, 45)).blocked


def test_schedule_validation_and_clear(client, auth_headers, patched_db):
    mia = _person(client, auth_headers)
    url = f"/people/{mia['id']}/schedule"
    assert client.put(url, json={"school_start": "21:00"}, headers=auth_headers).status_code == 422
    assert client.put(url, json={"school_start": "25:00", "school_end": "07:00"}, headers=auth_headers).status_code == 422
    assert client.put("/people/999/schedule", json={}, headers=auth_headers).status_code == 404
    ok = client.put(url, json=SCHEDULE, headers=auth_headers).json()
    assert ok["schedule"] == SCHEDULE
    cleared = client.put(url, json={}, headers=auth_headers).json()
    assert cleared["schedule"]["school_start"] is None


def test_list_bedtimes_reports_active_window(client, auth_headers, patched_db):
    device_id = _device(patched_db)
    mia = _person(client, auth_headers)
    client.put(f"/people/{mia['id']}/devices", json={"device_ids": [device_id]}, headers=auth_headers)
    client.put(f"/people/{mia['id']}/schedule", json=SCHEDULE, headers=auth_headers)
    with models.get_conn(patched_db) as conn:
        # Friday 2026-01-09 22:00: not yet bedtime (weekend 23:00), next change 23:00
        entry = list_bedtimes(conn, datetime(2026, 1, 9, 22, 0, tzinfo=NY))["devices"][0]
        assert entry["weekly"] is True and entry["active_now"] is False
        assert entry["block_start"] == "23:00:00" and entry["block_end"] == "09:00:00"
        assert entry["next_change_at"].startswith("2026-01-09T23:00")
        # Saturday 08:00: still inside Friday night's window, ends at 09:00
        entry = list_bedtimes(conn, datetime(2026, 1, 10, 8, 0, tzinfo=NY))["devices"][0]
        assert entry["active_now"] is True and entry["next_change_at"].startswith("2026-01-10T09:00")
        # Monday 12:00: next is Monday night's school window
        entry = list_bedtimes(conn, datetime(2026, 1, 5, 12, 0, tzinfo=NY))["devices"][0]
        assert (
            entry["block_start"] == "21:00:00" and entry["summary"] == "Bedtime starts at 9:00 PM"
        )
        # The whole schedule is there too, whichever window comes next.
        assert entry["nights"] == [
            {"when": "school", "start": "21:00", "end": "07:00"},
            {"when": "weekend", "start": "23:00", "end": "09:00"},
        ]


def test_bedtime_nights_says_every_night_only_when_it_is():
    from backend.insights.bedtime import bedtime_nights

    same = {"school_start": "21:00", "school_end": "07:00", "weekend_start": "21:00", "weekend_end": "07:00"}
    every = [{"when": "every", "start": "21:00", "end": "07:00"}]
    assert bedtime_nights(same) == every
    assert bedtime_nights({"block_start": "21:00", "block_end": "07:00"}) == every
    # Only school nights set, and no other bedtime to fall back on.
    assert bedtime_nights({"school_start": "21:00", "school_end": "07:00"}) == [
        {"when": "school", "start": "21:00", "end": "07:00"}
    ]
    assert bedtime_nights({"block_start": "21:00", "block_end": "21:00"}) == []
    assert bedtime_nights({}) == []


def test_list_bedtimes_reports_timed_pause(client, auth_headers, patched_db, monkeypatch):
    device_id = _device(patched_db)
    now = datetime.now(NY)
    _freeze(monkeypatch, now)
    client.post(f"/devices/{device_id}/pause", json={"duration": "1h"}, headers=auth_headers)
    with models.get_conn(patched_db) as conn:
        entry = list_bedtimes(conn, now)["devices"][0]
    assert entry["active_now"] is True and entry["paused_until"]


# --- summary -------------------------------------------------------------------

def test_person_summary_numbers(client, auth_headers, patched_db, monkeypatch):
    now = datetime(2026, 6, 10, 15, 0, tzinfo=NY)
    _freeze(monkeypatch, now)
    utc_now = now.astimezone(timezone.utc)
    online = _device(patched_db, last_seen=(utc_now - timedelta(minutes=2)).isoformat())
    offline = _device(patched_db, mac="AA:BB:CC:00:00:02", ip="10.0.0.6", last_seen=(utc_now - timedelta(hours=3)).isoformat())
    other = _device(patched_db, mac="AA:BB:CC:00:00:03", ip="10.0.0.7")
    mia = _person(client, auth_headers)
    client.put(f"/people/{mia['id']}/devices", json={"device_ids": [online, offline]}, headers=auth_headers)

    def traffic(device_id, at, blocked=False):
        with models.get_conn(patched_db) as conn:
            conn.execute(
                "INSERT INTO traffic_logs (device_id, domain, was_blocked, created_at) VALUES (?, 'a.com', ?, ?)",
                (device_id, int(blocked), at.astimezone(timezone.utc).isoformat()),
            )

    base = datetime(2026, 6, 10, 9, 0, tzinfo=NY)
    traffic(online, base)                                # bucket 09:00
    traffic(online, base + timedelta(minutes=2))         # same bucket
    traffic(offline, base + timedelta(minutes=7))        # bucket 09:05
    traffic(online, base + timedelta(hours=2))           # bucket 11:00
    traffic(online, base, blocked=True)                  # blocked: not activity
    traffic(online, base + timedelta(minutes=1), blocked=True)
    traffic(online, datetime(2026, 6, 9, 23, 59, tzinfo=NY))  # yesterday local
    traffic(other, base)                                 # someone else's device
    with models.get_conn(patched_db) as conn:
        models.create_alert(conn, online, "warning", "odd")
        models.create_alert(conn, offline, "info", "resolved one")
        models.resolve_alert(conn, 2)
        models.create_alert(conn, other, "info", "not mine")

    out = client.get(f"/people/{mia['id']}/summary").json()
    assert out["devices_total"] == 2 and out["online_now"] == 1
    assert {d["id"]: d["online"] for d in out["devices"]} == {online: True, offline: False}
    assert out["active_minutes_today"] == 15
    assert out["blocked_lookups_today"] == 2
    assert out["open_alerts"] == 1
    assert "estimate" in out["active_minutes_method"]
    assert client.get("/people/999/summary").status_code == 404


def test_init_db_upgrades_existing_database(tmp_path):
    import sqlite3

    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """CREATE TABLE device_policies (device_id INTEGER PRIMARY KEY, internet_enabled INTEGER NOT NULL DEFAULT 1,
               block_start TEXT, block_end TEXT, blocked_domains TEXT, allowed_domains TEXT, updated_at TEXT NOT NULL);"""
        )
    models.init_db(path)
    models.init_db(path)  # idempotent
    with sqlite3.connect(path) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(device_policies)")}
        assert {"paused_until", "school_start", "weekend_end"} <= cols
        assert "person_id" in {r[1] for r in conn.execute("PRAGMA table_info(devices)")}
