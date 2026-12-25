"""Numbers since the start: old rows get a category, and pruning never shrinks a total."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from backend import config, maintenance, privacy, timeline
from backend.db import blockstats, lifetime, migrations, models
from backend.dns import categories

NOW = datetime.now(timezone.utc)


def _row(conn, days_ago, domain="example.org", *, blocked=False, category=None, reason=None):
    return conn.execute(
        """INSERT INTO traffic_logs (domain, was_blocked, block_category, threat_reason, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (domain, int(blocked), category, reason, (NOW - timedelta(days=days_ago)).isoformat()),
    ).lastrowid


def _history(conn, days_ago):
    """5 lookups: 2 threats, 1 tracker, 1 bedtime block, 1 allowed; plus a flow that is no lookup."""
    _row(conn, days_ago, "bad.example", blocked=True, category=categories.THREAT)
    _row(conn, days_ago, "worse.example", blocked=True, category=categories.THREAT)
    _row(conn, days_ago, "google-analytics.com", blocked=True, category=categories.ADS_TRACKERS)
    _row(conn, days_ago, "game.example", blocked=True, category=categories.POLICY)
    _row(conn, days_ago)
    _row(conn, days_ago, None)


def _numbers(db_path):
    with models.get_conn(db_path) as conn:
        impact = timeline.impact_summary(conn)
    return tuple(impact[k]["value"] for k in ("threats_stopped", "trackers_blocked", "other_blocked", "lookups_checked"))


def _clean(db_path):
    with models.get_conn(db_path) as conn:
        return maintenance.cleanup_database(conn)


def test_blocks_for_other_reasons_are_not_called_family_rules(db_path):
    """Stopping a way around protection is on by default: nobody in the family chose it."""
    with models.get_conn(db_path) as conn:
        _row(conn, 0, "mask.icloud.com", blocked=True, category=categories.BYPASS)
        other = timeline.impact_summary(conn)["other_blocked"]
    assert other["value"] == 1
    assert other["label"] == "1 request blocked for other reasons, such as bedtime or a way around protection"


# ---- totals --------------------------------------------------------------------

def test_pruning_does_not_shrink_the_numbers(db_path):
    with models.get_conn(db_path) as conn:
        _history(conn, 400)
        _history(conn, 0)
    assert _numbers(db_path) == (4, 2, 2, 10)
    assert _clean(db_path)["traffic_removed"] == 6
    assert _numbers(db_path) == (4, 2, 2, 10)
    for _ in range(3):  # later passes, and restarts, find nothing left to count
        models.init_db(db_path)
        assert _clean(db_path)["traffic_removed"] == 0
    assert _numbers(db_path) == (4, 2, 2, 10)
    with models.get_conn(db_path) as conn:
        _history(conn, 0)  # new rows count at once, before the next pass
    assert _numbers(db_path) == (6, 3, 3, 15)


def test_the_first_day_is_remembered(db_path):
    with models.get_conn(db_path) as conn:
        first = _row(conn, 500)
        _row(conn, 1)
        since = timeline.impact_summary(conn)["since"]
    assert _clean(db_path)["traffic_removed"] == 1
    with models.get_conn(db_path) as conn:
        assert conn.execute("SELECT 1 FROM traffic_logs WHERE id = ?", (first,)).fetchone() is None
        impact = timeline.impact_summary(conn)
    assert impact["since"] == since and impact["days_protected"]["value"] == 500


def test_a_flat_clock_battery_does_not_become_the_first_day(db_path):
    with models.get_conn(db_path) as conn:
        conn.execute("INSERT INTO events (event_type, created_at) VALUES ('new_device', '1970-01-01T00:00:09+00:00')")
        _row(conn, 3)
    _clean(db_path)
    with models.get_conn(db_path) as conn:
        assert timeline.impact_summary(conn)["days_protected"]["value"] == 3


def test_counting_is_batched_and_survives_a_crash(db_path, monkeypatch):
    monkeypatch.setattr(lifetime, "BATCH_ROWS", 4)
    with models.get_conn(db_path) as conn:
        for _ in range(3):
            _history(conn, 400)
    real, calls = lifetime._count, []

    def dies_in_the_third_batch(*args):
        calls.append(1)
        if len(calls) == 3:
            raise sqlite3.OperationalError("power cut")
        return real(*args)

    monkeypatch.setattr(lifetime, "_count", dies_in_the_third_batch)
    with pytest.raises(sqlite3.OperationalError), models.get_conn(db_path) as conn:
        maintenance.cleanup_database(conn)
    monkeypatch.setattr(lifetime, "_count", real)
    with models.get_conn(db_path) as conn:
        assert conn.execute("SELECT counted_through_id FROM lifetime_totals").fetchone()[0] == 8
        assert conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0] == 18  # nothing pruned uncounted
    assert _numbers(db_path) == (6, 3, 3, 15)
    _clean(db_path)
    assert _numbers(db_path) == (6, 3, 3, 15)


def test_rows_not_counted_yet_are_never_pruned(db_path, monkeypatch):
    with models.get_conn(db_path) as conn:
        _history(conn, 400)
        monkeypatch.setattr(lifetime, "roll_up", lambda conn: 2)
        assert maintenance.cleanup_database(conn)["traffic_removed"] == 2


def test_backup_and_restore_keep_the_numbers(db_path, tmp_path):
    with models.get_conn(db_path) as conn:
        _history(conn, 400)
        _history(conn, 0)
    _clean(db_path)
    backup = maintenance.create_backup(db_path, tmp_path / "b")
    with models.get_conn(db_path) as conn:
        _history(conn, 0)
    _clean(db_path)
    maintenance.restore_backup(backup, db_path)
    models.init_db(db_path)
    assert _numbers(db_path) == (4, 2, 2, 10)
    _clean(db_path)
    assert _numbers(db_path) == (4, 2, 2, 10)


def test_removing_old_visits_to_help_sites_keeps_the_numbers(db_path):
    """An update removes such visits from the history once; the totals name no website."""
    with models.get_conn(db_path) as conn:
        _history(conn, 1)
        _row(conn, 1, "988lifeline.org")
        _row(conn, 1, "988lifeline.org", blocked=True, category=categories.POLICY)
    before = _numbers(db_path)
    assert before == (2, 1, 2, 7)
    with models.get_conn(db_path) as conn:
        assert maintenance.forget_help_history(conn) == 2
        assert conn.execute("SELECT COUNT(*) FROM traffic_logs WHERE domain LIKE '%lifeline%'").fetchone()[0] == 0
    assert _numbers(db_path) == before


def test_erasing_history_keeps_only_the_counts(db_path):
    with models.get_conn(db_path) as conn:
        _history(conn, 0)
        privacy.delete_history(conn, ["traffic"])
        assert conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0] == 0
        kept = dict(conn.execute("SELECT * FROM lifetime_totals").fetchone())
    assert _numbers(db_path) == (2, 1, 1, 5)
    assert not any("example" in str(value) for value in kept.values())
    with models.get_conn(db_path) as conn:
        _history(conn, 0)
    assert _numbers(db_path) == (4, 2, 2, 10)


def test_simulated_rows_are_counted_only_in_the_demo_and_only_once(db_path, monkeypatch):
    def seed():
        with models.get_conn(db_path) as conn:
            for reason in blockstats.SIMULATED_REASONS:
                conn.execute("DELETE FROM traffic_logs WHERE threat_reason = ?", (reason,))
                _row(conn, 0, "bad.example", blocked=True, category=categories.THREAT, reason=reason)
            _row(conn, 0)

    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    for restarts in (1, 2, 3):
        seed()
        _clean(db_path)
        assert _numbers(db_path) == (2, 0, 0, 2 + restarts)
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", False)
    assert _numbers(db_path) == (0, 0, 0, 3)


# ---- labelling old rows ---------------------------------------------------------

OLD_ROWS = [  # (domain, reason 1.x stored, the category it should get)
    ("bad.example", "StevenBlack list", categories.THREAT),
    ("stats.google-analytics.com", "StevenBlack list", categories.ADS_TRACKERS),
    (None, None, categories.THREAT),
    ("game.example", "internet paused for device", categories.POLICY),
    ("google-analytics.com", "custom device domain rule", categories.POLICY),
    ("video.example", "scheduled pause 21:00:00-07:00:00", categories.POLICY),
]


def _as_1x(db_path, repeat=1):
    """Fill the database the way 1.x left it, before categories and migrations."""
    with models.get_conn(db_path) as conn:
        for _ in range(repeat):
            for domain, reason, _ in OLD_ROWS:
                _row(conn, 2, domain, blocked=True, reason=reason)
            _row(conn, 2)
        conn.execute("DELETE FROM schema_version WHERE version > 1")
        conn.execute("PRAGMA user_version = 1")


def test_old_rows_get_a_category_once(db_path, tmp_path):
    _as_1x(db_path)
    models.init_db(db_path)
    with models.get_conn(db_path) as conn:
        rows = conn.execute("SELECT domain, was_blocked, block_category FROM traffic_logs ORDER BY id").fetchall()
        assert [r["block_category"] for r in rows] == [want for *_, want in OLD_ROWS] + [None]
        assert models.get_setting(conn, migrations.CATEGORY_BOOKMARK) is None
        # The tile, the week and the lifetime numbers now agree.
        tile = models.traffic_summary(conn, hours=24 * 7)
        week = timeline.weekly_summary(conn)["counts"]
        assert (tile["threats_blocked"], tile["trackers_blocked"], tile["other_blocked"]) == (2, 1, 3)
        assert (week["threats_stopped"], week["trackers_blocked"]) == (2, 1)
    assert _numbers(db_path)[:3] == (2, 1, 3)
    assert not list(tmp_path.glob("*.bak"))  # an additive step needs no copy of the database


def test_start_is_not_held_up_and_the_rest_continues_later(db_path, monkeypatch):
    monkeypatch.setattr(migrations, "BACKFILL_BATCH_ROWS", 10)
    monkeypatch.setattr(models, "START_BACKFILL_SECONDS", 0)
    _as_1x(db_path, repeat=5)  # 35 rows

    def unlabelled():
        with models.get_conn(db_path) as conn:
            return [r[0] for r in conn.execute(
                "SELECT id FROM traffic_logs WHERE was_blocked = 1 AND block_category IS NULL ORDER BY id")]

    models.init_db(db_path)
    assert max(unlabelled()) <= 25 and len(unlabelled()) > 15  # one batch, the newest rows
    models.init_db(db_path)  # a restart goes on where it stopped
    assert 0 < max(unlabelled()) <= 15
    with models.get_conn(db_path) as conn:
        assert migrations.continue_backfills(conn) is True
        assert migrations.continue_backfills(conn) is True
    assert unlabelled() == []


def test_the_hourly_upkeep_finishes_what_the_start_left(db_path, patched_db, monkeypatch):
    from backend import main

    monkeypatch.setattr(migrations, "BACKFILL_BATCH_ROWS", 10)
    monkeypatch.setattr(models, "START_BACKFILL_SECONDS", 0)
    monkeypatch.setattr(main, "backup_if_due", lambda: None)
    _as_1x(db_path, repeat=5)
    models.init_db(db_path)

    def left():
        with models.get_conn(db_path) as conn:
            return conn.execute("SELECT COUNT(*) FROM traffic_logs WHERE was_blocked = 1 "
                                "AND block_category IS NULL").fetchone()[0]

    assert left() > 0
    main._maintenance_pass()
    assert left() == 0


def test_a_failed_batch_is_repeated_whole_and_does_not_stop_the_start(db_path):
    _as_1x(db_path)
    with models.get_conn(db_path) as conn:
        conn.execute("CREATE TRIGGER full BEFORE UPDATE ON traffic_logs WHEN NEW.id = 4 "
                     "BEGIN SELECT RAISE(ABORT, 'disk full'); END")
    models.init_db(db_path)
    with models.get_conn(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM traffic_logs WHERE block_category IS NOT NULL").fetchone()[0] == 0
        conn.execute("DROP TRIGGER full")
    models.init_db(db_path)
    with models.get_conn(db_path) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM traffic_logs WHERE was_blocked = 1 AND block_category IS NULL").fetchone()[0] == 0


def test_labelling_does_not_change_the_lifetime_numbers(db_path):
    _as_1x(db_path)
    before = _numbers(db_path)[:3]
    with models.get_conn(db_path) as conn:
        maintenance.cleanup_database(conn)
    models.init_db(db_path)
    assert _numbers(db_path)[:3] == before == (2, 1, 3)


def test_legacy_rule_is_the_tiles_rule(db_path):
    for domain in ("bad.example", "ssl.google-analytics.com", None):
        label = blockstats.legacy_category(domain, "some list")
        assert blockstats.classify_block(label, domain) == blockstats.classify_block(None, domain)
