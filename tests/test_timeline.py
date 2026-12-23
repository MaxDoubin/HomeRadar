"""Activity timeline, weekly summary and impact numbers (no network)."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from backend import timeline
from backend.activity import record_event
from backend.db import models

NOW = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)


def ts(**delta) -> str:
    return (NOW - timedelta(**delta)).isoformat()


@pytest.fixture
def conn(db_path):
    with models.get_conn(db_path) as c:
        yield c


def add_device(conn, n=1, **kw):
    kw.setdefault("hostname", f"host{n}")
    device_id = models.upsert_device(
        conn, mac=f"AA:BB:CC:DD:EE:{n:02d}", ip=f"192.168.1.{n}", vendor="Acme", **kw
    )
    # keep the discovery event out of the way of the fixed NOW used by the tests
    conn.execute(
        "UPDATE events SET created_at = ? WHERE device_id = ? AND event_type = 'new_device'",
        (ts(days=20), device_id),
    )
    # discovery now scores a device immediately; tests seed their own score history
    conn.execute("DELETE FROM trust_scores WHERE device_id = ?", (device_id,))
    return device_id


def add_threats(conn, device_id, count, created_at, domain="evil.example", category="threat"):
    for i in range(count):
        conn.execute(
            """INSERT INTO traffic_logs (device_id, domain, was_blocked, block_category, created_at)
               VALUES (?, ?, 1, ?, ?)""",
            (device_id, domain if i % 2 == 0 else f"x{i}.{domain}", category, created_at),
        )


# --- event recording from existing code paths --------------------------------


def test_existing_code_paths_record_events(conn):
    dev = add_device(conn)
    models.set_device_authorization(conn, dev, 1)
    models.set_device_authorization(conn, dev, 2)
    alert = models.create_alert(conn, dev, "warning", "Odd traffic", "details")
    assert models.resolve_alert(conn, alert)
    assert models.resolve_alert(conn, alert)  # second resolve does not log again
    models.set_device_policy(conn, dev, internet_enabled=False)
    models.set_device_policy(conn, dev, internet_enabled=False)  # unchanged: no event
    types = [r[0] for r in conn.execute("SELECT event_type FROM events ORDER BY id")]
    assert types == [
        "new_device", "authorization_changed", "authorization_changed",
        "alert_raised", "alert_resolved", "protection_changed",
    ]


def test_settings_change_records_protection_event(client, auth_headers, db_path):
    assert client.patch(
        "/settings", json={"notifications_enabled": False}, headers=auth_headers
    ).status_code == 200
    client.patch("/settings", json={"notifications_enabled": False}, headers=auth_headers)
    with models.get_conn(db_path) as c:
        rows = c.execute("SELECT detail FROM events WHERE event_type='protection_changed'").fetchall()
    assert [r[0] for r in rows] == ["Security notifications were turned off"]


@pytest.mark.parametrize("event_type,note,title,detail", [
    ("renamed", "Printer", 'A device is now called "Printer"', None),
    ("renamed", "reverted to automatic name", "host1 went back to its automatic name", None),
    ("device_quarantined", "waiting for approval", "host1 is waiting for approval", "It has not been approved yet."),
    ("device_approved", "quarantine lifted", "host1 no longer has to wait for approval", None),
    ("guest_pass_started", "1 hour(s)", "host1 got a guest pass for 1 hour", "It can use the internet until the pass runs out."),
    ("guest_pass_started", "24 hour(s)", "host1 got a guest pass for 24 hours", "It can use the internet until the pass runs out."),
    ("guest_pass_expired", "ended early", "host1's guest pass was ended early", "It is waiting for your approval again."),
    ("guest_pass_expired", "returned to quarantine", "host1's guest pass ran out", "It is waiting for your approval again."),
])
def test_bare_event_notes_become_sentences(conn, event_type, note, title, detail):
    device = add_device(conn)
    record_event(conn, event_type, note, device_id=device)
    item = timeline.get_timeline(conn, limit=1)["items"][0]
    assert (item["title"], item["detail"]) == (title, detail or title)


# --- feed ---------------------------------------------------------------------


def seed_mixed(conn):
    dev = add_device(conn, 1, hostname="Emma's iPad")
    conn.execute("UPDATE events SET created_at = ?", (ts(hours=10),))
    record_event(conn, "authorization_changed", "authorized", device_id=dev, created_at=ts(hours=9))
    record_event(conn, "person_paused", "Emma's internet was paused", device_id=dev,
                 meta={"person_id": 7}, created_at=ts(hours=8))
    record_event(conn, "bedtime_changed", "Bedtime is now 9pm", created_at=ts(hours=7))
    conn.execute(
        "INSERT INTO alerts (device_id, severity, title, description, created_at) VALUES (?,?,?,?,?)",
        (dev, "critical", "Port scan", "Something scanned your network", ts(hours=6)),
    )
    record_event(conn, "ip_changed", "a -> b", device_id=dev, created_at=ts(hours=5))  # noise
    add_threats(conn, dev, 4, ts(hours=4, minutes=1))
    conn.execute("INSERT INTO trust_scores (device_id, score, reason, created_at) VALUES (?,?,?,?)",
                 (dev, 80, "initial", ts(hours=12)))
    conn.execute("INSERT INTO trust_scores (device_id, score, reason, created_at) VALUES (?,?,?,?)",
                 (dev, 60, "open ports", ts(hours=3)))
    conn.execute("INSERT INTO trust_scores (device_id, score, reason, created_at) VALUES (?,?,?,?)",
                 (dev, 62, "tiny wobble", ts(hours=2)))
    return dev


def test_feed_ordering_kinds_and_item_shape(conn):
    seed_mixed(conn)
    page = timeline.get_timeline(conn, limit=50)
    kinds = [i["kind"] for i in page["items"]]
    assert kinds == [
        "score_change", "threat_blocked", "alert_raised", "pause", "pause", "approval", "new_device",
    ]
    stamps = [i["ts"] for i in page["items"]]
    assert stamps == sorted(stamps, reverse=True)
    item = page["items"][0]
    assert set(item) == {"id", "ts", "kind", "severity", "title", "detail",
                         "device_id", "device_name", "device", "meta"}
    assert item["device"]["display_name"] == item["device_name"]
    assert item["id"].startswith("score:")
    assert "dropped to 60" in item["title"] and item["device_name"] == "Emma's iPad"
    by_kind = {i["kind"]: i for i in page["items"]}
    assert by_kind["alert_raised"]["severity"] == "warning"
    assert by_kind["threat_blocked"]["severity"] == "warning"
    assert by_kind["new_device"]["severity"] == "notice"
    assert by_kind["approval"]["severity"] == "info"
    assert page["has_more"] is False and page["next_cursor"] is None


def test_pagination_is_stable_with_tied_timestamps(conn):
    dev = add_device(conn)
    same = ts(hours=1)
    for i in range(12):
        record_event(conn, "note", f"n{i}", device_id=dev, created_at=same)
    for i in range(5):
        conn.execute(
            "INSERT INTO alerts (device_id, severity, title, created_at) VALUES (?,?,?,?)",
            (dev, "info", f"a{i}", same),
        )
    full = timeline.get_timeline(conn, limit=200)["items"]
    assert len(full) == 18  # 17 + new_device
    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        page = timeline.get_timeline(conn, limit=4, before=cursor)
        seen += [i["id"] for i in page["items"]]
        pages += 1
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == [i["id"] for i in full]
    assert len(set(seen)) == len(seen) and pages == 5


def test_new_items_do_not_shift_older_pages(conn):
    dev = add_device(conn)
    for i in range(6):
        record_event(conn, "note", f"n{i}", device_id=dev, created_at=ts(hours=10 - i))
    first = timeline.get_timeline(conn, limit=3)
    record_event(conn, "note", "fresh", device_id=dev, created_at=ts(minutes=1))
    second = timeline.get_timeline(conn, limit=3, before=first["next_cursor"])
    again = timeline.get_timeline(conn, limit=3)
    assert [i["title"] for i in second["items"]] == ["n2", "n1", "n0"]
    assert not {i["id"] for i in first["items"]} & {i["id"] for i in second["items"]}
    assert again["items"][0]["title"] == "fresh"
    # newer-than-cursor query returns the fresh item, newest first
    newer = timeline.get_timeline(
        conn, limit=10, after=timeline.encode_cursor(*timeline._sort_key(first["items"][0]))
    )
    assert [i["title"] for i in newer["items"]] == ["fresh"]


def test_filters(conn):
    dev = seed_mixed(conn)
    other = add_device(conn, 2, hostname="TV")
    record_event(conn, "note", "tv thing", device_id=other, created_at=ts(minutes=5))

    def kinds_of(**kw):
        return {i["kind"] for i in timeline.get_timeline(conn, **kw)["items"]}

    assert kinds_of(kind="pause") == {"pause"}
    assert kinds_of(kind="pauses,alerts") == {"pause", "alert_raised"}
    assert kinds_of(kind="access") == {"approval"}
    assert kinds_of(kind="threat_blocked") == {"threat_blocked"}
    assert kinds_of(kind="scores") == {"score_change"}
    assert {i["device_id"] for i in timeline.get_timeline(conn, device_id=other)["items"]} == {other}
    assert timeline.get_timeline(conn, device_id=dev)["items"]
    window = timeline.get_timeline(conn, since=ts(hours=9, minutes=30), until=ts(hours=7, minutes=30))
    assert {i["kind"] for i in window["items"]} == {"pause", "approval"}
    # person_id: no devices.person_id column here -> falls back to event meta
    person = timeline.get_timeline(conn, person_id=7)["items"]
    assert [i["meta"]["person_id"] for i in person] == [7]
    with pytest.raises(ValueError):
        timeline.get_timeline(conn, kind="nonsense")
    with pytest.raises(ValueError):
        timeline.get_timeline(conn, before="garbage")


def test_person_filter_uses_device_column_when_present(conn):
    a, b = add_device(conn, 1), add_device(conn, 2)
    conn.execute("UPDATE devices SET person_id = 3 WHERE id = ?", (a,))
    add_threats(conn, a, 2, ts(hours=1))
    add_threats(conn, b, 2, ts(hours=1))
    items = timeline.get_timeline(conn, person_id=3)["items"]
    assert items and {i["device_id"] for i in items} == {a}
    assert {"threat_blocked", "new_device"} == {i["kind"] for i in items}


def test_threat_blocks_are_aggregated_and_capped(conn):
    dev = add_device(conn)
    # 500 threat lookups in one hour, 20 in another, plus trackers that must not appear
    add_threats(conn, dev, 500, ts(hours=3, minutes=5))
    add_threats(conn, dev, 20, ts(hours=1, minutes=5))
    add_threats(conn, dev, 50, ts(hours=1), category="ads_trackers")
    items = timeline.get_timeline(conn, kind="threats", limit=200)["items"]
    assert len(items) == 2
    assert [i["meta"]["blocked"] for i in items] == [20, 500]
    assert "500 lookups of dangerous websites" in items[1]["title"]
    assert items[1]["meta"]["distinct_domains"] > 1
    assert all(i["ts"].endswith(":00:00+00:00") for i in items)


def test_threat_pagination_across_hours(conn):
    dev, dev2 = add_device(conn, 1), add_device(conn, 2)
    for h in range(5):
        add_threats(conn, dev, 2, ts(hours=h + 1, minutes=10))
        add_threats(conn, dev2, 3, ts(hours=h + 1, minutes=20))
    seen, cursor = [], None
    while True:
        page = timeline.get_timeline(conn, kind="threats", limit=3, before=cursor)
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(seen) == 10 and len(set(seen)) == 10


def test_limit_is_clamped(conn):
    dev = add_device(conn)
    for i in range(210):
        record_event(conn, "note", f"n{i}", device_id=dev, created_at=ts(minutes=i))
    assert len(timeline.get_timeline(conn, limit=10_000)["items"]) == 200
    assert len(timeline.get_timeline(conn, limit=0)["items"]) == 1


def test_queries_use_indexes(conn):
    plan = " ".join(
        r[3] for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM events WHERE created_at < ? ORDER BY created_at DESC LIMIT 5",
            ("x",),
        )
    )
    assert "idx_events_created" in plan
    plan = " ".join(
        r[3] for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT COUNT(*) FROM traffic_logs WHERE block_category = 'threat'"
        )
    )
    assert "idx_traffic_category_created" in plan


# --- weekly summary -----------------------------------------------------------


def seed_week(conn):
    d1, d2 = add_device(conn, 1, hostname="Laptop"), add_device(conn, 2, hostname="Camera")
    conn.execute("UPDATE events SET created_at = ?", (ts(days=2),))
    record_event(conn, "authorization_changed", "authorized", device_id=d1, created_at=ts(days=1))
    record_event(conn, "authorization_changed", "blocked", device_id=d2, created_at=ts(days=1))
    record_event(conn, "protection_changed", "x", created_at=ts(days=3))
    record_event(conn, "person_paused", "paused", created_at=ts(days=3))
    record_event(conn, "person_resumed", "resumed", created_at=ts(days=3))
    a = models.create_alert(conn, d1, "warning", "Scan", "d")
    conn.execute("UPDATE alerts SET created_at = ?", (ts(days=1),))
    models.resolve_alert(conn, a)
    conn.execute("UPDATE events SET created_at = ? WHERE event_type LIKE 'alert_%'", (ts(days=1),))
    add_threats(conn, d1, 6, ts(days=1))
    add_threats(conn, d2, 1, ts(days=2))
    add_threats(conn, d2, 40, ts(days=1), category="ads_trackers")
    conn.execute("INSERT INTO trust_scores (device_id, score, created_at) VALUES (?,?,?)", (d1, 90, ts(days=6)))
    conn.execute("INSERT INTO trust_scores (device_id, score, created_at) VALUES (?,?,?)", (d1, 70, ts(days=2)))
    return d1, d2


def test_weekly_summary_counts_and_highlights(conn):
    seed_week(conn)
    s = timeline.weekly_summary(conn, now=NOW)
    assert s["period"] == {"start": ts(days=7), "end": NOW.isoformat()}
    assert s["counts"] == {
        "new_devices": 2, "approvals": 1, "blocks": 1, "alerts_raised": 1, "alerts_resolved": 1,
        "threats_stopped": 7, "trackers_blocked": 40, "protection_changes": 1, "pauses": 1,
        "score_changes": 1,
    }
    assert 1 <= len(s["highlights"]) <= 5
    assert s["highlights"][0].startswith("Home Radar stopped 7 lookups of dangerous websites")
    assert "Most came from Laptop" in s["highlights"][0]
    assert (
        s["headline"]
        == "7 lookups of dangerous websites stopped this week, and 2 new devices joined."
    )
    text = timeline.render_weekly_summary_text(s)
    assert s["headline"] in text and "Threats stopped:      7" in text and "Highlights" in text


def test_weekly_summary_quiet_week_and_highlight_cap(conn):
    s = timeline.weekly_summary(conn, now=NOW)
    assert s["highlights"] == []
    assert s["headline"].startswith("A quiet week")
    assert all(v == 0 for v in s["counts"].values())
    seed_week(conn)
    record_event(conn, "bedtime_changed", "b", created_at=ts(days=1))
    assert len(timeline.weekly_summary(conn, now=NOW)["highlights"]) == 5


def test_weekly_summary_period_boundaries(conn):
    dev = add_device(conn)
    conn.execute("DELETE FROM events")
    # exactly at start counts; exactly at end and just before start do not
    add_threats(conn, dev, 1, ts(days=7))
    add_threats(conn, dev, 1, NOW.isoformat())
    add_threats(conn, dev, 1, ts(days=7, seconds=1))
    record_event(conn, "new_device", "in", device_id=dev, created_at=ts(days=7))
    record_event(conn, "new_device", "out-end", device_id=dev, created_at=NOW.isoformat())
    record_event(conn, "new_device", "out-start", device_id=dev, created_at=ts(days=7, seconds=1))
    s = timeline.weekly_summary(conn, now=NOW)
    assert s["counts"]["threats_stopped"] == 1 and s["counts"]["new_devices"] == 1


def test_weekly_summary_accepts_naive_now(conn):
    s = timeline.weekly_summary(conn, now=NOW.replace(tzinfo=None))
    assert s["period"]["end"] == NOW.isoformat()


# --- impact -------------------------------------------------------------------


def test_impact_numbers(conn):
    assert timeline.impact_summary(conn, now=NOW)["days_protected"]["value"] == 0
    dev = add_device(conn)
    add_device(conn, 2)
    conn.execute("UPDATE devices SET first_seen = ?", (ts(days=30),))
    add_threats(conn, dev, 3, ts(days=40))  # earliest sign of life
    add_threats(conn, dev, 8, ts(days=1), category="ads_trackers")
    out = timeline.impact_summary(conn, now=NOW)
    assert out["threats_stopped"]["value"] == 3
    assert out["trackers_blocked"]["value"] == 8
    assert out["devices_protected"]["value"] == 2
    assert out["days_protected"]["value"] == 40
    assert out["since"] == ts(days=40)
    assert out["threats_stopped"]["label"].startswith("3 lookups of dangerous websites stopped")


def test_impact_singular_labels(conn):
    out = timeline.impact_summary(conn, now=NOW)
    assert out["threats_stopped"]["label"].startswith("0 lookups of dangerous websites stopped")
    dev = add_device(conn)
    add_threats(conn, dev, 1, ts(days=1))
    out = timeline.impact_summary(conn, now=NOW)
    assert out["threats_stopped"]["label"].startswith("1 lookup of a dangerous website stopped")


# --- upgrade of an existing DB ----------------------------------------------


def test_upgrade_of_existing_database(tmp_path):
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.executescript(
        """CREATE TABLE devices (id INTEGER PRIMARY KEY AUTOINCREMENT, mac TEXT NOT NULL UNIQUE,
              ip TEXT, hostname TEXT, vendor TEXT, device_type TEXT DEFAULT 'unknown',
              trust_score INTEGER DEFAULT 50, is_authorized INTEGER DEFAULT 0,
              first_seen TEXT NOT NULL, last_seen TEXT NOT NULL);
           CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, device_id INTEGER,
              event_type TEXT NOT NULL, detail TEXT, created_at TEXT NOT NULL);
           INSERT INTO devices (mac, ip, hostname, first_seen, last_seen)
              VALUES ('AA:AA:AA:AA:AA:AA', '10.0.0.2', 'oldbox', '2025-01-01T00:00:00+00:00', '2025-01-01T00:00:00+00:00');
           INSERT INTO events (device_id, event_type, detail, created_at)
              VALUES (1, 'new_device', 'First seen at 10.0.0.2', '2025-01-01T00:00:00+00:00');"""
    )
    old.commit()
    old.close()
    models.init_db(path)
    models.init_db(path)  # idempotent
    with models.get_conn(path) as c:
        page = timeline.get_timeline(c)
        assert [i["title"] for i in page["items"]] == ["oldbox joined your network"]
        assert timeline.impact_summary(c, now=NOW)["days_protected"]["value"] > 300
        timeline.weekly_summary(c, now=NOW)
        idx = {r[1] for r in c.execute("PRAGMA index_list(traffic_logs)")}
        assert "idx_traffic_category_created" in idx


# --- endpoints ----------------------------------------------------------------


def test_timeline_endpoint_shapes(client, db_path):
    with models.get_conn(db_path) as c:
        dev = add_device(c)
        add_threats(c, dev, 3, datetime.now(timezone.utc).isoformat())
    body = client.get("/timeline?limit=1").json()
    assert set(body) == {"items", "limit", "next_cursor", "prev_cursor", "has_more"}
    assert body["limit"] == 1 and body["has_more"] is True
    nxt = client.get("/timeline", params={"limit": 5, "before": body["next_cursor"]}).json()
    assert nxt["items"] and nxt["prev_cursor"]
    assert client.get("/timeline?kind=threats").json()["items"][0]["kind"] == "threat_blocked"
    assert client.get("/timeline?limit=201").status_code == 422
    assert client.get("/timeline?kind=bogus").status_code == 422
    assert client.get("/timeline?before=bad").status_code == 422
    assert client.get("/timeline?since=notadate").status_code == 422
    assert client.get("/timeline?before=a~1~1&after=a~1~1").status_code == 422


def test_weekly_summary_and_impact_endpoints(client, db_path):
    with models.get_conn(db_path) as c:
        dev = add_device(c)
        add_threats(c, dev, 2, datetime.now(timezone.utc).isoformat())
    weekly = client.get("/timeline/weekly-summary").json()
    assert set(weekly) == {"period", "counts", "highlights", "headline", "devices"}
    assert weekly["counts"]["threats_stopped"] == 2
    text = client.get("/timeline/weekly-summary?format=text").json()
    assert "Threats stopped:      2" in text["text"]
    assert client.get("/timeline/weekly-summary?format=xml").status_code == 422
    impact = client.get("/impact").json()
    assert set(impact) == {"threats_stopped", "trackers_blocked", "other_blocked", "lookups_checked", "devices_protected",
                           "days_protected", "since"}
    assert impact["threats_stopped"]["value"] == 2
    assert impact["devices_protected"]["value"] == 1
    assert impact["days_protected"]["value"] >= 1


def test_a_phone_with_a_private_address_is_not_named_after_a_placeholder(conn):
    dev = models.upsert_device(conn, mac="02:11:22:33:44:55", ip="192.168.1.9", hostname=None,
                               vendor="Private / randomized MAC")
    models.set_device_authorization(conn, dev, 1)
    titles = [item["title"] for item in timeline.get_timeline(conn, limit=10)["items"]]
    assert "Device (private address) was approved" in titles
    assert not any("randomized" in title for title in titles)


def test_most_came_from_needs_a_real_majority(db_path):
    from backend import timeline
    from backend.db import models
    from backend.dns import categories

    with models.get_conn(db_path) as conn:
        ids = [models.upsert_device(conn, f"AA:BB:CC:DD:EE:0{n}", f"192.168.1.{n}", f"dev{n}", None) for n in (1, 2)]

        def hit(device_id):
            models.log_traffic(conn, device_id=device_id, domain="bad.example", was_blocked=True,
                               block_category=categories.THREAT)
        for device_id in ids:
            hit(device_id)
        assert "Most came from" not in timeline.weekly_summary(conn)["highlights"][0]
        hit(ids[1])
        assert "Most came from Dev2" in timeline.weekly_summary(conn)["highlights"][0].replace("dev2", "Dev2")


# --- plain words ---------------------------------------------------------------


@pytest.mark.parametrize("stored, shown", [
    ("Paused internet for Mia (until_resumed)", "Paused internet for Mia until someone turns it back on"),
    ("Paused internet for Mia (1h)", "Paused internet for Mia for 1 hour"),
    ("Paused internet for Mia (soon)", "Paused internet for Mia (soon)"),
    ("a.example is now for a while allowed for Den TV", "a.example is now allowed for a while on Den TV"),
    ("a.example is now always allowed for the whole household", "a.example is now always allowed for the whole household"),
])
def test_notes_from_earlier_versions_lose_their_codes(conn, stored, shown):
    record_event(conn, "protection_changed", stored)
    item = timeline.get_timeline(conn, limit=1)["items"][0]
    assert item["detail"] == shown


def test_a_pause_says_how_long_it_lasts(conn):
    dev = add_device(conn)
    for code in timeline.PAUSE_WORDS:
        record_event(conn, "device_paused", "Paused", device_id=dev, meta={"duration": code})
    titles = [item["title"] for item in timeline.get_timeline(conn, limit=10)["items"]]
    assert "Paused the internet on host1 until someone turns it back on" in titles
    assert not any("_" in title or "(" in title for title in titles)


def test_score_reasons_keep_their_capitals_and_count_points():
    reasons = timeline._score_reasons("Network exposure: RTSP exposed: -5; Network exposure: rTSP exposed: -1; Open security alert: -10")
    assert reasons == ["RTSP exposed (5 points off)", "RTSP exposed (1 point off)", "Open security alert (10 points off)"]


def test_waiting_and_guest_passes_say_which_device_and_what_happened(conn):
    from backend import quarantine

    start = datetime.now(timezone.utc) - timedelta(hours=9)
    quarantine.set_mode(conn, "block", now=start)
    device_id = models.upsert_device(conn, "24:0a:c4:00:00:21", "192.168.1.71", None, "Espressif Inc.", device_type="iot_device")
    conn.execute("DELETE FROM device_quarantine")  # start again at a known time
    quarantine.on_new_device(conn, device_id, "192.168.1.71", now=start)
    quarantine.start_guest_pass(conn, device_id, 1, now=start + timedelta(hours=1))
    quarantine.expire_guest_passes(conn, now=start + timedelta(hours=3))
    quarantine.start_guest_pass(conn, device_id, 5, now=start + timedelta(hours=4))
    quarantine.end_guest_pass(conn, device_id, now=start + timedelta(hours=5))
    quarantine.on_authorization_changed(conn, device_id, 1, now=start + timedelta(hours=6))

    items = [i for i in timeline.get_timeline(conn, limit=50)["items"] if i["kind"] == "activity"]
    who = "Espressif smart device"
    assert [i["title"] for i in reversed(items)][:6] == [
        f"{who} is waiting for approval",
        f"{who} got a guest pass for 1 hour",
        f"{who}'s guest pass ran out",
        f"{who} got a guest pass for 5 hours",
        f"{who}'s guest pass was ended early",
        f"{who} no longer has to wait for approval",
    ]
