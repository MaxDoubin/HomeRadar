"""Group C settings must still take effect through the DNS decision pipeline."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from backend.dns import categories
from backend.dns.decision import BLOCK, QueryContext, decide
from backend.quarantine import QuarantineDecision


def _ctx(policy=None, now=None, quarantine=None):
    return QueryContext(domain="example.com", policy=policy, now=now, quarantine=quarantine)


def test_timed_pause_blocks_until_expiry():
    now = datetime(2026, 3, 9, 12, 0, tzinfo=timezone.utc)
    until = (now + timedelta(minutes=15)).isoformat()
    assert decide(_ctx({"paused_until": until}, now)).action == BLOCK
    assert decide(_ctx({"paused_until": until}, now + timedelta(minutes=16))).action != BLOCK


def test_weekly_bedtime_picks_school_or_weekend_window():
    policy = {"school_start": "21:00", "school_end": "07:00",
              "weekend_start": "23:30", "weekend_end": "09:00"}
    tz = ZoneInfo("America/New_York")
    assert decide(_ctx(policy, datetime(2026, 3, 9, 22, 0, tzinfo=tz))).action == BLOCK  # Monday night
    assert decide(_ctx(policy, datetime(2026, 3, 13, 22, 0, tzinfo=tz))).action != BLOCK  # Friday 22:00


def test_quarantine_blocks_with_quarantine_category():
    result = decide(_ctx(quarantine=QuarantineDecision(True, "waiting for approval", categories.QUARANTINE)))
    assert result.action == BLOCK and result.category == categories.QUARANTINE
