"""When should the blocklists be (re)downloaded? Pure decisions, no I/O loops.

Rules (see ``main._blocklist_loop``):

* A list that has never been downloaded (missing/empty file) is fetched shortly after
  start whatever ``HOMERADAR_BLOCKLIST_AUTO_UPDATE`` says, so a fresh install protects
  from its first minutes. With auto-update off nothing else is ever fetched by the app
  (the systemd timer / ``scripts/update_blocklists.py`` owns refreshes then; the
  running service notices the rewritten file by itself).
* With auto-update on, a list older than the update interval is refreshed too.
* Turning on a category whose list is missing wakes the loop, so its download starts
  after ``WAKE_SETTLE_SECONDS`` (several quick choices make one download run).
* After a failure the next try comes after 30 s, 1 min, 2 min ... capped at 1 h,
  instead of waiting a whole interval.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend import config
from backend.dns import categories as cat

STARTUP_DELAY_SECONDS = 20
BACKOFF_START_SECONDS = 30
BACKOFF_CAP_SECONDS = 3600
IDLE_CHECK_SECONDS = 3600
WAKE_SETTLE_SECONDS = 3


def backoff_seconds(failures: int) -> int:
    """Delay before the next attempt after ``failures`` consecutive failures (>= 1)."""
    failures = max(1, failures)
    return int(min(BACKOFF_CAP_SECONDS, BACKOFF_START_SECONDS * 2 ** (failures - 1)))


def idle_check_seconds() -> int:
    """How often to re-evaluate whether a refresh is due."""
    return max(60, min(IDLE_CHECK_SECONDS, config.BLOCKLIST_UPDATE_HOURS * 3600))


def iso_in(seconds: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def wanted_downloads(blocklists, categories, wanted: list[str], auto_update: bool,
                     urls: list[str], interval_hours: int) -> tuple[bool, list[str]]:
    """What needs downloading now: ``(community_list_due, [category ids due])``."""
    max_age = max(1, interval_hours) * 3600

    def due(count: int, age: float | None) -> bool:
        if count == 0 or age is None:
            return True
        return auto_update and age > max_age

    community = bool(urls) and due(blocklists.count, blocklists.file_age_seconds())
    due_categories = [
        category for category in wanted
        if category != cat.ADS_TRACKERS  # that category is the community list
        and due(categories.downloaded_count(category), categories.file_age_seconds(category))
    ]
    return community, due_categories
