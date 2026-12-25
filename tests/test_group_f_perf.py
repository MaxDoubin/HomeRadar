"""Group F2 performance hardening: sargable timestamps, indexes, off-loop work."""
from __future__ import annotations

import asyncio
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest
from starlette.websockets import WebSocketDisconnect

from backend import maintenance
from backend.db import models
from backend.db.timeutil import cutoff_iso
from backend.monitor import exposure_audit


def _iso(delta: timedelta) -> str:
    return (datetime.now(timezone.utc) - delta).isoformat()


def _plan(conn, sql: str, params: tuple = ()) -> str:
    return " | ".join(row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql, params))


@pytest.fixture
def conn(tmp_path):
    path = str(tmp_path / "perf.db")
    models.init_db(path)
    with models.get_conn(path) as connection:
        yield connection


def _insert_traffic(conn, rows):
    conn.executemany(
        "INSERT INTO traffic_logs (device_id, domain, bytes_sent, bytes_received, was_blocked, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )


# ---------------------------------------------------------------- timeutil

def test_cutoff_iso_matches_stored_format_and_orders_lexically():
    now = datetime(2026, 1, 10, 12, 0, 0, 500, tzinfo=timezone.utc)
    cutoff = cutoff_iso(hours=24, now=now)
    assert cutoff == "2026-01-09T12:00:00.000500+00:00"
    assert cutoff_iso(days=1, now=now) == cutoff
    assert cutoff_iso(minutes=30, now=now) < now.isoformat()


# ---------------------------------------------------------------- query plans

def test_group_f_indexes_exist_and_are_added_to_existing_databases(tmp_path):
    path = str(tmp_path / "old.db")
    raw = sqlite3.connect(path)
    raw.executescript(models.SCHEMA_PATH.read_text().split("-- Group F: hardening")[0])
    raw.commit()
    raw.close()
    before = {r[0] for r in sqlite3.connect(path).execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert "idx_alerts_created" not in before
    models.init_db(path)
    names = {r[0] for r in sqlite3.connect(path).execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {
        "idx_traffic_device_created",
        "idx_traffic_created_cover",
        "idx_alerts_created",
        "idx_events_device_created",
    } <= names


def test_traffic_range_and_device_queries_use_indexes(conn):
    cutoff = cutoff_iso(hours=24)
    plan = _plan(conn, "SELECT COUNT(*) FROM traffic_logs WHERE created_at >= ?", (cutoff,))
    assert "SEARCH traffic_logs" in plan or "COVERING INDEX" in plan
    plan = _plan(
        conn,
        "SELECT * FROM traffic_logs WHERE device_id = ? ORDER BY created_at DESC LIMIT 200",
        (1,),
    )
    assert "idx_traffic_device_created" in plan
    assert "TEMP B-TREE" not in plan
    plan = _plan(
        conn,
        "SELECT strftime('%H', created_at), SUM(bytes_sent) FROM traffic_logs"
        " WHERE device_id = ? AND created_at >= ? GROUP BY 1",
        (1, cutoff),
    )
    assert "idx_traffic_device_created" in plan
    plan = _plan(conn, "SELECT id FROM alerts ORDER BY created_at DESC")
    assert "idx_alerts_created" in plan


def test_traffic_summary_query_plan_uses_covering_index(conn):
    import inspect

    source = inspect.getsource(models.traffic_summary)
    sql = source.split('"""')[1]
    plan = _plan(conn, sql, (cutoff_iso(hours=24),))
    assert "idx_traffic_created_cover" in plan
    assert "idx_traffic_domain" not in plan


def test_traffic_summary_values_and_window(conn):
    _insert_traffic(
        conn,
        [
            (1, "a.com", 10, 20, 0, _iso(timedelta(hours=1))),
            (1, "a.com", 1, 2, 1, _iso(timedelta(hours=2))),
            (2, "b.com", 5, 5, 0, _iso(timedelta(hours=3))),
            (2, None, 7, 8, 0, _iso(timedelta(hours=3))),
            (1, "old.com", 100, 100, 1, _iso(timedelta(hours=30))),
        ],
    )
    summary = models.traffic_summary(conn, hours=24)
    assert (summary["queries"], summary["blocked"]) == (4, 1)
    assert (summary["bytes_sent"], summary["bytes_received"]) == (23, 35)
    assert summary["hours"] == 24
    assert summary["top_domains"][0] == {"domain": "a.com", "count": 2, "blocked": 1}
    assert {d["domain"] for d in summary["top_domains"]} == {"a.com", "b.com"}
    assert sum(b["queries"] for b in summary["timeline"]) == 4
    buckets = [b["bucket"] for b in summary["timeline"]]
    assert buckets == sorted(buckets)
    series = models.device_bandwidth_timeseries(conn, 1, hours=24)
    assert sum(b["bytes_sent"] for b in series) == 11


# ---------------------------------------------------------------- cleanup

def test_cleanup_deletes_in_batches_and_keeps_recent_rows(conn, monkeypatch):
    monkeypatch.setattr(maintenance, "DELETE_BATCH_ROWS", 100)
    monkeypatch.setattr(maintenance, "DELETE_BATCH_PAUSE_SECONDS", 0)
    monkeypatch.setattr(maintenance.config, "TRAFFIC_RETENTION_DAYS", 7)
    monkeypatch.setattr(maintenance.config, "ALERT_RETENTION_DAYS", 7)
    old = _iso(timedelta(days=10))
    new = _iso(timedelta(days=1))
    _insert_traffic(conn, [(1, "old.com", 1, 1, 0, old)] * 250 + [(1, "new.com", 1, 1, 0, new)] * 40)
    conn.executemany(
        "INSERT INTO alerts (device_id, severity, title, description, is_resolved, created_at) VALUES (?,?,?,?,?,?)",
        [(None, "info", "t", "", 1, old)] * 120 + [(None, "info", "open-old", "", 0, old)],
    )
    conn.commit()
    batches = []

    class Spy:
        def __getattr__(self, name):
            return getattr(conn, name)

        def execute(self, sql, *args):
            cursor = conn.execute(sql, *args)
            if sql.lstrip().startswith("DELETE FROM traffic_logs"):
                batches.append(cursor.rowcount)
            return cursor

    result = maintenance.cleanup_database(Spy())
    assert result["traffic_removed"] == 250 and result["alerts_removed"] == 120
    assert batches == [100, 100, 50]
    assert conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0] == 40
    assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 1  # unresolved kept


def test_new_database_uses_incremental_auto_vacuum_existing_does_not(tmp_path):
    fresh = str(tmp_path / "fresh.db")
    models.init_db(fresh)
    assert sqlite3.connect(fresh).execute("PRAGMA auto_vacuum").fetchone()[0] == 2
    legacy = str(tmp_path / "legacy.db")
    raw = sqlite3.connect(legacy)
    raw.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)")
    raw.commit()
    raw.close()
    models.init_db(legacy)
    assert sqlite3.connect(legacy).execute("PRAGMA auto_vacuum").fetchone()[0] == 0


# ---------------------------------------------------------------- websocket

def test_snapshot_computation_does_not_block_event_loop(monkeypatch):
    from backend.api import websocket as ws

    def slow_snapshot():
        time.sleep(0.4)
        return {"type": "snapshot"}

    monkeypatch.setattr(ws, "dashboard_snapshot", slow_snapshot)

    async def scenario():
        ws._reset_if_new_loop()
        ticks = 0

        async def ticker():
            nonlocal ticks
            while True:
                await asyncio.sleep(0.02)
                ticks += 1

        task = asyncio.create_task(ticker())
        await ws._refresh()
        task.cancel()
        return ticks

    assert asyncio.run(scenario()) >= 10


def test_snapshot_loop_is_shared_across_clients_and_stops_when_idle(monkeypatch):
    from backend.api import websocket as ws

    calls = []
    monkeypatch.setattr(ws, "dashboard_snapshot", lambda: calls.append(1) or {"type": "snapshot", "n": len(calls)})
    monkeypatch.setattr(ws, "SNAPSHOT_INTERVAL_SECONDS", 0.05)

    async def scenario():
        ws._reset_if_new_loop()
        sockets = [object() for _ in range(5)]
        queues = [ws._register(s) for s in sockets]  # type: ignore[arg-type]
        first = [await asyncio.wait_for(q.get(), 1) for q in queues]
        for s in sockets:
            ws._unregister(s)  # type: ignore[arg-type]
        await asyncio.wait_for(ws._snapshot_task, 1)  # loop ends once nobody is connected
        return first, len(calls)

    first, count = asyncio.run(scenario())
    assert {snap["n"] for snap in first} == {1}  # one computation served all five
    assert count <= 3


def test_websocket_cap_closes_with_1013(client, monkeypatch):
    from backend.api import websocket as ws

    monkeypatch.setattr(ws, "MAX_WEBSOCKET_CLIENTS", 1)
    with client.websocket_connect("/ws") as first:
        assert first.receive_json()["type"] == "snapshot"
        with pytest.raises(WebSocketDisconnect) as excinfo:
            with client.websocket_connect("/ws") as second:
                second.receive_json()
        assert excinfo.value.code == 1013


# ---------------------------------------------------------------- loops / audit

def test_background_loops_run_work_in_threads_and_record_status(monkeypatch):
    from backend import main

    seen = []

    async def fake_to_thread(func, *args, **kwargs):
        seen.append(func.__name__)
        if func.__name__ == "_maintenance_pass":
            raise RuntimeError("boom")

    class Stop(BaseException):
        pass

    async def stop_sleep(_):
        raise Stop

    monkeypatch.setattr(main.asyncio, "to_thread", fake_to_thread)
    monkeypatch.setattr(main.asyncio, "sleep", stop_sleep)
    main.loop_status.clear()
    for loop_fn in (main._trust_loop, main._maintenance_loop):
        with pytest.raises(Stop):
            asyncio.run(loop_fn())
    assert seen == ["_trust_pass", "_maintenance_pass"]
    assert main.loop_status["trust"]["last_error"] is None
    assert main.loop_status["trust"]["last_run"]
    assert main.loop_status["maintenance"]["last_error"] == "RuntimeError: boom"


def test_audit_device_resolves_only_findings_that_disappeared(conn, monkeypatch):
    def finding(key):
        return exposure_audit.Finding(key, "info", key, "d", "r", [])

    device_id = models.upsert_device(conn, mac="AA:00:00:00:00:01", ip="10.0.0.2", hostname="h", vendor="v")
    device = {"id": device_id}
    monkeypatch.setattr(exposure_audit, "assess_device", lambda d: [finding("a"), finding("b")])
    exposure_audit.audit_device(conn, device)
    # Fail loudly if the still-present finding is ever flipped to resolved.
    conn.execute(
        "CREATE TEMP TRIGGER guard BEFORE UPDATE OF is_resolved ON exposure_findings"
        " WHEN NEW.finding_key = 'a' AND NEW.is_resolved = 1 BEGIN SELECT RAISE(ABORT, 'a resolved'); END"
    )
    monkeypatch.setattr(exposure_audit, "assess_device", lambda d: [finding("a")])
    exposure_audit.audit_device(conn, device)
    state = {r["finding_key"]: r["is_resolved"] for r in conn.execute("SELECT * FROM exposure_findings")}
    assert state == {"a": 0, "b": 1}
    monkeypatch.setattr(exposure_audit, "assess_device", lambda d: [])
    conn.execute("DROP TRIGGER guard")
    exposure_audit.audit_device(conn, device)
    assert conn.execute("SELECT COUNT(*) FROM exposure_findings WHERE is_resolved = 0").fetchone()[0] == 0


# ------------------------------------------------- reliability follow-ups (REL-01/TST-03/07/08)

async def test_health_answers_quickly_during_slow_trust_pass(app, monkeypatch):
    import httpx

    from backend import main

    monkeypatch.setattr(main, "_trust_pass", lambda: time.sleep(1.5))
    monkeypatch.setattr(main.config, "TRUST_SCORE_INTERVAL_SECONDS", 60)
    task = asyncio.create_task(main._trust_loop())
    await asyncio.sleep(0.1)  # the slow pass is now running in a worker thread
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
            started = time.perf_counter()
            response = await http.get("/health")
            elapsed = time.perf_counter() - started
        assert response.status_code == 200
        assert elapsed < 1.0
        assert not task.done()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_loops_retry_on_schedule_after_failure(monkeypatch):
    from backend import main

    outcomes = [RuntimeError("first"), None, None]
    sleeps = []

    async def fake_to_thread(func, *args, **kwargs):
        outcome = outcomes.pop(0)
        if outcome:
            raise outcome

    class Stop(BaseException):
        pass

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 3:
            raise Stop

    monkeypatch.setattr(main.asyncio, "to_thread", fake_to_thread)
    monkeypatch.setattr(main.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(main.config, "TRUST_SCORE_INTERVAL_SECONDS", 7)
    main.loop_status.clear()
    with pytest.raises(Stop):
        await main._trust_loop()
    assert sleeps == [7, 7, 7]  # a failure does not skip or lengthen the schedule
    assert outcomes == []  # the pass ran again after the failure
    assert main.loop_status["trust"]["last_error"] is None  # recovered


def test_recalculate_all_commits_per_device():
    import unittest.mock as mock

    from backend.monitor import trust_scoring

    commits = []

    class FakeConn:
        def commit(self):
            commits.append(1)

    result = mock.Mock(score=90, reasons=[], factors={})
    with (
        mock.patch.object(trust_scoring.models, "list_devices", return_value=[{"id": 1}, {"id": 2}, {"id": 3}]),
        mock.patch.object(trust_scoring, "analyze_device", return_value=[]),
        # Group A moved score + persist into refresh_device_trust.
        mock.patch.object(trust_scoring, "refresh_device_trust", return_value=result),
    ):
        trust_scoring.recalculate_all(FakeConn())
    assert len(commits) == 3


def test_large_database_windowed_queries_stay_indexed_and_fast(tmp_path):
    path = str(tmp_path / "big.db")
    models.init_db(path)
    now = datetime.now(timezone.utc)
    rows = (
        (1 + i % 20, f"h{i % 500}.example.com", i % 900, i % 9000, int(i % 10 == 0),
         (now - timedelta(seconds=(i * 7) % (30 * 86400))).isoformat())
        for i in range(200_000)
    )
    with models.get_conn(path) as big:
        _insert_traffic(big, rows)
        big.execute("ANALYZE")
        big.commit()
        cutoff = cutoff_iso(hours=24)
        plan = _plan(big, "SELECT COUNT(*) FROM traffic_logs WHERE created_at >= ?", (cutoff,))
        assert "SCAN traffic_logs" not in plan
        plan = _plan(big, "SELECT * FROM traffic_logs WHERE device_id = ? ORDER BY created_at DESC LIMIT 200", (3,))
        assert "TEMP B-TREE" not in plan
        started = time.perf_counter()
        models.traffic_summary(big, 24)
        models.device_bandwidth_timeseries(big, 3, 24)
        models.list_traffic(big, device_id=3)
        assert time.perf_counter() - started < 1.5  # budget is generous for slow CI


def test_many_clients_share_one_snapshot_and_slow_client_does_not_back_up(monkeypatch):
    from backend.api import websocket as ws

    calls = []
    monkeypatch.setattr(ws, "dashboard_snapshot", lambda: calls.append(1) or {"type": "snapshot", "n": len(calls)})

    async def scenario():
        ws._reset_if_new_loop()
        sockets = [object() for _ in range(20)]
        queues = [ws._register(s) for s in sockets]  # type: ignore[arg-type]
        await ws._refresh()
        await ws._refresh()  # nobody consumed: single-slot queues keep only the newest
        newest = [q.get_nowait()["n"] for q in queues]
        assert all(q.empty() for q in queues)
        for s in sockets:
            ws._unregister(s)  # type: ignore[arg-type]
        return newest

    newest = asyncio.run(scenario())
    assert set(newest) == {max(newest)}
    assert max(newest) <= 3  # explicit refreshes (+ the loop's first tick), not 20 x N


def test_reconnect_gets_a_fresh_snapshot(client):
    for _ in range(2):
        with client.websocket_connect("/ws") as sock:
            assert sock.receive_json()["type"] == "snapshot"


# ------------------------------------------------- differential (old vs new)

def _old_traffic_summary(conn, cutoff: str) -> dict:
    """The pre-Group-F implementation, with julianday(?) of the same cutoff."""
    totals = conn.execute(
        """SELECT COUNT(*) AS queries, COALESCE(SUM(was_blocked), 0) AS blocked,
                  COALESCE(SUM(bytes_sent), 0) AS bytes_sent,
                  COALESCE(SUM(bytes_received), 0) AS bytes_received
           FROM traffic_logs WHERE julianday(created_at) >= julianday(?)""",
        (cutoff,),
    ).fetchone()
    top = [dict(r) for r in conn.execute(
        """SELECT domain, COUNT(*) AS count, SUM(was_blocked) AS blocked FROM traffic_logs
           WHERE julianday(created_at) >= julianday(?) AND domain IS NOT NULL
           GROUP BY domain ORDER BY count DESC LIMIT 12""", (cutoff,)).fetchall()]
    timeline = [dict(r) for r in conn.execute(
        """SELECT strftime('%Y-%m-%dT%H:00:00Z', created_at) AS bucket,
                  COUNT(*) AS queries, SUM(was_blocked) AS blocked
           FROM traffic_logs WHERE julianday(created_at) >= julianday(?)
           GROUP BY bucket ORDER BY bucket""", (cutoff,)).fetchall()]
    return {**dict(totals), "top_domains": top, "timeline": timeline}


@pytest.mark.parametrize("seed", range(8))
def test_traffic_summary_matches_old_julianday_queries(conn, monkeypatch, seed):
    import random

    rng = random.Random(seed)
    now = datetime(2026, 6, 15, 12, 34, 56, 789012, tzinfo=timezone.utc)
    monkeypatch.setattr(models, "cutoff_iso", lambda **kw: cutoff_iso(now=now, **kw))
    hours = rng.choice([1, 6, 24, 72])
    cutoff = cutoff_iso(hours=hours, now=now)
    cut_dt = datetime.fromisoformat(cutoff)
    domains = [f"d{i}.example" for i in range(40)] + [None, None]
    rows = []
    for _ in range(600):
        moment = cut_dt + timedelta(seconds=rng.uniform(-7200, 20 * 3600))
        rows.append((rng.randint(1, 3), rng.choice(domains), rng.choice([0, 5, None]) if rng.random() < .1 else rng.randint(0, 900),
                     rng.randint(0, 900), rng.choice([0, 1, 1, None]), moment.isoformat()))
    # Boundary rows: exactly the cutoff, +/- 2 ms (julianday() is only ms-precise,
    # so sub-millisecond offsets are legitimately where old and new may differ),
    # and whole-second forms with no fractional part.
    for delta_us in (-2000, 0, 2000):
        moment = cut_dt + timedelta(microseconds=delta_us)
        rows.append((1, "edge.example", 10, 20, 1, moment.isoformat()))
    whole = cut_dt.replace(microsecond=0)
    for extra in (-1, 0, 1):
        rows.append((1, "whole.example", 1, 2, 1, (whole + timedelta(seconds=extra)).isoformat()))
    rows = [(d, dom, s if s is not None else 0, r, b, c) for d, dom, s, r, b, c in rows]
    _insert_traffic(conn, rows)
    conn.commit()

    new = models.traffic_summary(conn, hours=hours)
    old = _old_traffic_summary(conn, cutoff)
    for key in ("queries", "blocked", "bytes_sent", "bytes_received"):
        assert new[key] == old[key], key
    # Group A added threats/trackers/other to each bucket; the legacy fields must still match.
    legacy = [{k: b[k] for k in ("bucket", "queries", "blocked")} for b in new["timeline"]]
    assert legacy == old["timeline"]
    for b in new["timeline"]:
        assert b["threats"] + b["trackers"] + b["other"] == (b["blocked"] or 0)
    assert new["threats_blocked"] + new["trackers_blocked"] + new["other_blocked"] == new["blocked"]
    assert [d["count"] for d in new["top_domains"]] == [d["count"] for d in old["top_domains"]]
    boundary = old["top_domains"][-1]["count"]
    strict_new = {(d["domain"], d["count"], d["blocked"]) for d in new["top_domains"] if d["count"] > boundary}
    strict_old = {(d["domain"], d["count"], d["blocked"]) for d in old["top_domains"] if d["count"] > boundary}
    assert strict_new == strict_old


def test_sargable_filters_match_julianday_on_boundaries(conn):
    now = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
    cutoff = cutoff_iso(hours=24, now=now)
    cut_dt = datetime.fromisoformat(cutoff)
    stamps = [cut_dt + timedelta(microseconds=u) for u in (-1_000_000, -1, 0, 1, 1_000_000, 500_000)]
    stamps += [s.replace(microsecond=0) for s in stamps]
    _insert_traffic(conn, [(1, "x", 0, 0, 0, s.isoformat()) for s in stamps])
    new = conn.execute("SELECT created_at FROM traffic_logs WHERE created_at >= ? ORDER BY 1", (cutoff,)).fetchall()
    old = conn.execute(
        "SELECT created_at FROM traffic_logs WHERE julianday(created_at) >= julianday(?) ORDER BY 1", (cutoff,)
    ).fetchall()
    # julianday() is only ms-precise, so it can disagree on sub-millisecond
    # offsets; the string compare is the exact one. Everything else must match.
    assert {r[0] for r in new} ^ {r[0] for r in old} <= {
        (cut_dt + timedelta(microseconds=u)).isoformat() for u in (-1, 1)
    } | {cut_dt.replace(microsecond=0).isoformat()}


def test_hub_shutdown_cancels_task_and_survives_snapshot_errors(monkeypatch):
    from backend.api import websocket as ws

    state = {"n": 0}

    def flaky():
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("boom")
        return {"type": "snapshot", "n": state["n"]}

    monkeypatch.setattr(ws, "dashboard_snapshot", flaky)
    monkeypatch.setattr(ws, "SNAPSHOT_INTERVAL_SECONDS", 0.02)

    async def scenario():
        ws._reset_if_new_loop()
        queue = ws._register(object())  # type: ignore[arg-type]
        snap = await asyncio.wait_for(queue.get(), 1)  # first tick failed, loop kept going
        task = ws._snapshot_task
        await ws.shutdown_snapshot_hub()
        return snap, task

    snap, task = asyncio.run(scenario())
    assert snap["n"] >= 2
    assert task is not None and task.done() and not ws._clients


def test_late_joiner_gets_cached_snapshot_immediately(monkeypatch):
    from backend.api import websocket as ws

    monkeypatch.setattr(ws, "dashboard_snapshot", lambda: {"type": "snapshot"})

    async def scenario():
        ws._reset_if_new_loop()
        first = ws._register(object())  # type: ignore[arg-type]
        await asyncio.wait_for(first.get(), 1)
        late = ws._register(object())  # type: ignore[arg-type]
        got = late.get_nowait()  # no wait for the next tick
        await ws.shutdown_snapshot_hub()
        return got

    assert asyncio.run(scenario())["type"] == "snapshot"


def test_first_activity_matches_julianday_version(conn):
    from backend.monitor import habits

    _insert_traffic(conn, [
        (1, "a", 0, 0, 0, "2026-03-01T10:00:00.250000+00:00"),
        (1, "a", 0, 0, 0, "2026-03-01T09:30:00+00:00"),
        (1, "b", 0, 0, 0, "2026-03-02T00:00:00+00:00"),
    ])
    got = habits._first_activity(conn, 1)
    old = conn.execute("SELECT MIN(julianday(created_at)) FROM traffic_logs WHERE device_id = 1").fetchone()[0]
    assert got == habits._julian_to_datetime(old) == datetime(2026, 3, 1, 9, 30, tzinfo=timezone.utc)
