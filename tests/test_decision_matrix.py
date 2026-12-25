"""Table-driven matrix for the single DNS decision pipeline (backend/dns/decision.py).

Every row states the inputs that matter and the exact (action, category, reason) the
household would see.  No database: the household allowlist is fed through its in-memory
cache and SafeSearch rows use devices without an id (so no per-device override lookup).
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

import pytest

from backend.dns import allowlist, categories, hooks
from backend.dns.decision import (
    ALLOW, BLOCK, DECIDED, REWRITE, REASON_PAUSED, REASON_QUARANTINE, STAGES, BlockMatch, QueryContext, decide,
)
from backend.dns.policy import PAUSE_FOREVER
from backend.dns.proxy import normalize_custom_records
from backend.quarantine import QuarantineDecision

POLICY, THREAT, ADS = categories.POLICY, categories.THREAT, categories.ADS_TRACKERS
BYPASS, QUARANTINE = categories.BYPASS, categories.QUARANTINE

R_THREAT = "known malware, phishing or scam site"
R_ADS = "advertising or tracking domain"
R_CUSTOM = "custom device domain rule"
R_DEV_ALLOW = "allowed by device allowlist"
R_HOUSE_ALLOW = "allowed by household allowlist"
R_CANARY = "stops this device switching to its own private DNS"
R_DOH = "public encrypted DNS service (would skip Home Radar's protection)"
R_SCHOOL = "scheduled pause 21:00:00-07:00:00"
R_WEEKEND = "scheduled pause 23:30:00-09:00:00"

NOON = datetime(2026, 3, 11, 12, 0)          # a Wednesday lunchtime: no bedtime
UTC_NOON = datetime(2026, 3, 11, 12, 0, tzinfo=timezone.utc)
NY = ZoneInfo("America/New_York")


class Source:
    def __init__(self, category, *rules, source="list"):
        self.category, self.rules, self.source = category, set(rules), source

    def match(self, domain):
        labels = domain.split(".")
        for i in range(len(labels) - 1):
            parent = ".".join(labels[i:])
            if parent in self.rules:
                return BlockMatch(self.category, self.source, parent)
        return None


THREATS = Source(THREAT, "evil.test", source="malware list")
ADLIST = Source(ADS, "ads.test", "evil.test", source="ad list")
SOURCES = [THREATS, ADLIST]


def row(domain, scope="household", device_id=None, confirmed=False, expires=None):
    return {"id": 1, "domain": domain, "scope": scope, "device_id": device_id,
            "expires_at": expires.isoformat() if expires else None, "_expires": expires,
            "threat_confirmed": int(confirmed), "note": None, "created_at": "2026-01-01"}


@pytest.fixture(autouse=True)
def household_allowlist(monkeypatch):
    """Empty household allowlist by default; tests call the fixture to fill it."""
    monkeypatch.setattr(allowlist, "_cache", [])

    def fill(*rows):
        monkeypatch.setattr(allowlist, "_cache", list(rows))
    return fill


def run(domain, *, policy=None, device=None, now=NOON, settings=None, sources=SOURCES,
        quarantine=None):
    ctx = QueryContext(domain=domain, device=device, policy=policy, now=now,
                       settings=settings or {}, block_sources=list(sources),
                       quarantine=quarantine)
    result = decide(ctx)
    steps: list[dict] = []
    assert decide(replace(ctx, trace=steps)) == result, "collecting the steps changes nothing"
    follow(result, steps)
    with features_that_say_nothing():
        assert decide(ctx) == result, "a feature with nothing to say changes nothing"
    return result


def follow(result, steps):
    """The steps tell the same story as the decision, in the order of the stages."""
    deciding = [step for step in steps if step["outcome"] == DECIDED]
    assert len(deciding) == (result.code is not None), steps
    for step in deciding:
        assert (step["code"], step["vars"]) == (result.code, result.vars)
        assert result.action == ALLOW or step is steps[-1], "nothing comes after a block"
    order = [STAGES.index(step["stage"]) for step in steps if step["stage"] in STAGES]
    assert order == sorted(set(order))
    json.dumps(steps)  # numbers and texts only: it is part of an answer


@contextmanager
def features_that_say_nothing():
    nothing = (("quiet_test", lambda *_: None),)
    with (mock.patch.object(hooks, "before_pause", nothing), mock.patch.object(hooks, "quiet_time", nothing),
          mock.patch.object(hooks, "before_lists", nothing), mock.patch.object(hooks, "skip_match", nothing)):
        yield


def check(result, action, category, reason):
    assert (result.action, result.category, result.reason) == (action, category, reason)


# -- 1. quarantine and paused internet: nothing overrides them ----------------------------
FUTURE = (UTC_NOON + timedelta(minutes=15)).isoformat()
PAST = (UTC_NOON - timedelta(minutes=1)).isoformat()
ALLOW_ALL = {"allowed_domains": ["example.com", "evil.test"]}
Q_NEW = QuarantineDecision(True, "waiting for approval", QUARANTINE)

HARD_STOPS = [
    # id, device, policy, quarantine, now, expected
    ("household-blocked device", {"is_authorized": 2}, None, None, NOON,
     (BLOCK, POLICY, REASON_QUARANTINE)),
    ("household-blocked beats device allowlist", {"is_authorized": 2}, ALLOW_ALL, None, NOON,
     (BLOCK, POLICY, REASON_QUARANTINE)),
    ("household-blocked beats new-device quarantine", {"is_authorized": 2}, None, Q_NEW, NOON,
     (BLOCK, POLICY, REASON_QUARANTINE)),
    ("authorized device is not quarantined", {"is_authorized": 1}, None, None, NOON,
     (ALLOW, None, None)),
    ("unknown device (0) is not hard-blocked", {"is_authorized": 0}, None, None, NOON,
     (ALLOW, None, None)),
    ("new device waiting for approval", {"is_authorized": 0}, None, Q_NEW, NOON,
     (BLOCK, QUARANTINE, "waiting for approval")),
    ("new-device quarantine beats pause", None, {"internet_enabled": False}, Q_NEW, NOON,
     (BLOCK, QUARANTINE, "waiting for approval")),
    ("new-device quarantine beats allowlist", None, ALLOW_ALL, Q_NEW, NOON,
     (BLOCK, QUARANTINE, "waiting for approval")),
    ("quarantine decision that is not blocking", None, None,
     QuarantineDecision(False, None, None), NOON, (ALLOW, None, None)),
    ("internet switched off", None, {"internet_enabled": False}, None, NOON,
     (BLOCK, POLICY, REASON_PAUSED)),
    ("internet switched off beats allowlist", None,
     {"internet_enabled": False, **ALLOW_ALL}, None, NOON, (BLOCK, POLICY, REASON_PAUSED)),
    ("internet switched off, no clock", None, {"internet_enabled": False}, None, None,
     (BLOCK, POLICY, REASON_PAUSED)),
    ("timed pause still running", None, {"paused_until": FUTURE}, None, UTC_NOON,
     (BLOCK, POLICY, REASON_PAUSED)),
    ("timed pause beats allowlist", None, {"paused_until": FUTURE, **ALLOW_ALL}, None,
     UTC_NOON, (BLOCK, POLICY, REASON_PAUSED)),
    ("timed pause, last second", None, {"paused_until": FUTURE}, None,
     UTC_NOON + timedelta(minutes=14, seconds=59), (BLOCK, POLICY, REASON_PAUSED)),
    ("timed pause expires exactly on time", None, {"paused_until": FUTURE}, None,
     UTC_NOON + timedelta(minutes=15), (ALLOW, None, None)),
    ("timed pause expired", None, {"paused_until": PAST}, None, UTC_NOON, (ALLOW, None, None)),
    ("timed pause compared as an instant across timezones", None, {"paused_until": FUTURE},
     None, UTC_NOON.astimezone(NY), (BLOCK, POLICY, REASON_PAUSED)),
    ("naive paused_until is read as UTC", None,
     {"paused_until": "2026-03-11T12:15:00"}, None, UTC_NOON, (BLOCK, POLICY, REASON_PAUSED)),
    ("indefinite pause", None, {"paused_until": PAUSE_FOREVER}, None, UTC_NOON,
     (BLOCK, POLICY, REASON_PAUSED)),
    ("indefinite pause far in the future", None, {"paused_until": PAUSE_FOREVER}, None,
     datetime(2099, 1, 1, tzinfo=timezone.utc), (BLOCK, POLICY, REASON_PAUSED)),
    ("unreadable paused_until is ignored", None, {"paused_until": "soon"}, None, UTC_NOON,
     (ALLOW, None, None)),
    ("empty paused_until is ignored", None, {"paused_until": ""}, None, UTC_NOON,
     (ALLOW, None, None)),
]


@pytest.mark.parametrize("device,policy,quarantine,now,expected",
                         [c[1:] for c in HARD_STOPS], ids=[c[0] for c in HARD_STOPS])
def test_quarantine_and_pause(device, policy, quarantine, now, expected):
    check(run("example.com", device=device, policy=policy, quarantine=quarantine, now=now),
          *expected)


@pytest.mark.parametrize("policy", [{"internet_enabled": False}, {"paused_until": FUTURE}],
                         ids=["switch", "timed"])
def test_every_device_paused_is_a_household_pause(policy, household_allowlist):
    """A household-wide pause is each device's own pause; a household allow can't undo it."""
    household_allowlist(row("example.com", confirmed=True))
    for device in ({"id": 1, "is_authorized": 1}, {"id": 2, "is_authorized": 0}):
        check(run("example.com", device=device, policy=policy, now=UTC_NOON),
              BLOCK, POLICY, REASON_PAUSED)


# -- 2. bedtime: one nightly window --------------------------------------------------------
NIGHTLY = {"block_start": "21:00", "block_end": "07:00"}
R_NIGHTLY = R_SCHOOL
SINGLE = [
    ("20:59 before", NIGHTLY, datetime(2026, 3, 11, 20, 59), None),
    ("21:00 opens", NIGHTLY, datetime(2026, 3, 11, 21, 0), R_NIGHTLY),
    ("23:59", NIGHTLY, datetime(2026, 3, 11, 23, 59, 59), R_NIGHTLY),
    ("00:00 after midnight", NIGHTLY, datetime(2026, 3, 12, 0, 0), R_NIGHTLY),
    ("06:59", NIGHTLY, datetime(2026, 3, 12, 6, 59, 59), R_NIGHTLY),
    ("07:00 closes", NIGHTLY, datetime(2026, 3, 12, 7, 0), None),
    ("same on Friday night", NIGHTLY, datetime(2026, 3, 13, 22, 0), R_NIGHTLY),
    ("same on Saturday morning", NIGHTLY, datetime(2026, 3, 14, 6, 0), R_NIGHTLY),
    ("timezone-aware clock uses wall time", NIGHTLY, datetime(2026, 3, 11, 22, 0, tzinfo=NY),
     R_NIGHTLY),
    ("daytime window inside", {"block_start": "13:00", "block_end": "15:00"},
     datetime(2026, 3, 11, 14, 0), "scheduled pause 13:00:00-15:00:00"),
    ("daytime window start", {"block_start": "13:00", "block_end": "15:00"},
     datetime(2026, 3, 11, 13, 0), "scheduled pause 13:00:00-15:00:00"),
    ("daytime window end is exclusive", {"block_start": "13:00", "block_end": "15:00"},
     datetime(2026, 3, 11, 15, 0), None),
    ("daytime window does not wrap", {"block_start": "13:00", "block_end": "15:00"},
     datetime(2026, 3, 11, 2, 0), None),
    ("window ending at midnight", {"block_start": "22:00", "block_end": "00:00"},
     datetime(2026, 3, 11, 23, 59), "scheduled pause 22:00:00-00:00:00"),
    ("window ending at midnight closes at 00:00", {"block_start": "22:00", "block_end": "00:00"},
     datetime(2026, 3, 12, 0, 0), None),
    ("equal start and end is no window", {"block_start": "21:00", "block_end": "21:00"},
     datetime(2026, 3, 11, 21, 0), None),
    ("only a start time", {"block_start": "21:00"}, datetime(2026, 3, 11, 22, 0), None),
    ("unreadable time", {"block_start": "9pm", "block_end": "07:00"},
     datetime(2026, 3, 11, 22, 0), None),
    ("no clock means no bedtime", NIGHTLY, None, None),
]


def _bedtime_expected(reason):
    return (BLOCK, POLICY, reason) if reason else (ALLOW, None, None)


@pytest.mark.parametrize("policy,now,reason", [c[1:] for c in SINGLE],
                         ids=[c[0] for c in SINGLE])
def test_single_bedtime_window(policy, now, reason):
    result = run("example.com", policy=policy, now=now)
    check(result, *_bedtime_expected(reason))
    if reason:
        assert result.source == "device schedule"


# -- 3. bedtime: school nights vs weekend nights -------------------------------------------
WEEKLY = {"school_start": "21:00", "school_end": "07:00",
          "weekend_start": "23:30", "weekend_end": "09:00"}
# 2026-03-09 is a Monday; Fri 13, Sat 14, Sun 15, Mon 16.
WEEK = [
    ("Mon 20:59", (9, 20, 59), None),
    ("Mon 22:00 school night", (9, 22, 0), R_SCHOOL),
    ("Tue 06:59 still Monday night", (10, 6, 59), R_SCHOOL),
    ("Tue 07:00", (10, 7, 0), None),
    ("Thu 23:00 school night", (12, 23, 0), R_SCHOOL),
    ("Fri 00:30 still Thursday night", (13, 0, 30), R_SCHOOL),
    ("Fri 06:59 still Thursday night", (13, 6, 59), R_SCHOOL),
    ("Fri 07:00", (13, 7, 0), None),
    ("Fri 08:00 not the weekend morning", (13, 8, 0), None),
    ("Fri 21:00 weekend night starts later", (13, 21, 0), None),
    ("Fri 23:29", (13, 23, 29), None),
    ("Fri 23:30 weekend window opens", (13, 23, 30), R_WEEKEND),
    ("Sat 00:00 Friday night", (14, 0, 0), R_WEEKEND),
    ("Sat 07:30 Friday night runs late", (14, 7, 30), R_WEEKEND),
    ("Sat 08:59", (14, 8, 59), R_WEEKEND),
    ("Sat 09:00", (14, 9, 0), None),
    ("Sat 22:00", (14, 22, 0), None),
    ("Sat 23:45 weekend night", (14, 23, 45), R_WEEKEND),
    ("Sun 08:00 still Saturday night", (15, 8, 0), R_WEEKEND),
    ("Sun 09:00", (15, 9, 0), None),
    ("Sun 20:59", (15, 20, 59), None),
    ("Sun 21:00 school night again", (15, 21, 0), R_SCHOOL),
    ("Mon 06:00 Sunday night", (16, 6, 0), R_SCHOOL),
    ("Mon 08:00 not the weekend morning", (16, 8, 0), None),
]


@pytest.mark.parametrize("when,reason", [c[1:] for c in WEEK], ids=[c[0] for c in WEEK])
@pytest.mark.parametrize("tz", [None, NY], ids=["naive", "aware"])
def test_weekly_bedtime(tz, when, reason):
    day, hour, minute = when
    now = datetime(2026, 3, day, hour, minute, tzinfo=tz)
    check(run("example.com", policy=WEEKLY, now=now), *_bedtime_expected(reason))


WEEKLY_EDGES = [
    ("weekly pair wins over legacy on a school night",
     {**WEEKLY, "block_start": "18:00", "block_end": "19:00"}, (9, 18, 30), None),
    ("only school nights set: weekend falls back to legacy",
     {"school_start": "21:00", "school_end": "07:00",
      "block_start": "22:00", "block_end": "06:00"}, (13, 22, 30),
     "scheduled pause 22:00:00-06:00:00"),
    ("only school nights set, no legacy: weekend is free",
     {"school_start": "21:00", "school_end": "07:00"}, (13, 22, 30), None),
    ("only school nights set: Saturday morning is free",
     {"school_start": "21:00", "school_end": "07:00"}, (14, 6, 0), None),
    ("only school nights set: Friday morning still Thursday night",
     {"school_start": "21:00", "school_end": "07:00"}, (13, 6, 0), R_SCHOOL),
    ("only weekend set: Sunday morning still Saturday night",
     {"weekend_start": "23:30", "weekend_end": "09:00"}, (15, 8, 0), R_WEEKEND),
    ("only weekend set: school night is free",
     {"weekend_start": "23:30", "weekend_end": "09:00"}, (9, 23, 45), None),
    ("equal weekend times switch the weekend off even with a legacy window",
     {**WEEKLY, "weekend_start": "22:00", "weekend_end": "22:00",
      "block_start": "20:00", "block_end": "08:00"}, (13, 23, 45), None),
    ("unreadable weekend pair falls back to legacy",
     {**WEEKLY, "weekend_start": "late", "block_start": "20:00", "block_end": "08:00"},
     (13, 23, 45), "scheduled pause 20:00:00-08:00:00"),
    ("daytime school window on a school day",
     {"school_start": "09:00", "school_end": "15:00"}, (9, 10, 0),
     "scheduled pause 09:00:00-15:00:00"),
    ("daytime school window not on Saturday",
     {"school_start": "09:00", "school_end": "15:00"}, (14, 10, 0), None),
    ("daytime school window applies on Sunday (a school night)",
     {"school_start": "09:00", "school_end": "15:00"}, (15, 10, 0),
     "scheduled pause 09:00:00-15:00:00"),
]


@pytest.mark.parametrize("policy,when,reason", [c[1:] for c in WEEKLY_EDGES],
                         ids=[c[0] for c in WEEKLY_EDGES])
def test_weekly_bedtime_edges(policy, when, reason):
    day, hour, minute = when
    check(run("example.com", policy=policy, now=datetime(2026, 3, day, hour, minute)),
          *_bedtime_expected(reason))


# A bedtime that begins at midnight or later belongs to the night before it: "weekend,
# 12:30 AM" means the end of Friday and of Saturday evening, so Saturday's and Sunday's date.
LATE = {"school_start": "00:00", "school_end": "06:30",
        "weekend_start": "00:30", "weekend_end": "09:00"}
R_LATE_SCHOOL = "scheduled pause 00:00:00-06:30:00"
R_LATE_WEEKEND = "scheduled pause 00:30:00-09:00:00"
LATE_WEEK = [
    ("Mon 00:10 Sunday night", (9, 0, 10), R_LATE_SCHOOL),
    ("Mon 23:59", (9, 23, 59), None),
    ("Tue 00:00 Monday night", (10, 0, 0), R_LATE_SCHOOL),
    ("Fri 06:29 Thursday night", (13, 6, 29), R_LATE_SCHOOL),
    ("Fri 08:00 is no weekend morning", (13, 8, 0), None),
    ("Fri 23:59", (13, 23, 59), None),
    ("Sat 00:10 Friday night has twenty more minutes", (14, 0, 10), None),
    ("Sat 00:30 Friday night", (14, 0, 30), R_LATE_WEEKEND),
    ("Sat 08:59 Friday night", (14, 8, 59), R_LATE_WEEKEND),
    ("Sat 09:00", (14, 9, 0), None),
    ("Sun 00:29", (15, 0, 29), None),
    ("Sun 00:30 Saturday night", (15, 0, 30), R_LATE_WEEKEND),
    ("Sun 08:59 Saturday night", (15, 8, 59), R_LATE_WEEKEND),
    ("Sun 23:59", (15, 23, 59), None),
    ("Mon 00:00 Sunday night", (16, 0, 0), R_LATE_SCHOOL),
    ("Mon 08:00 is no weekend morning", (16, 8, 0), None),
]


@pytest.mark.parametrize("when,reason", [c[1:] for c in LATE_WEEK], ids=[c[0] for c in LATE_WEEK])
@pytest.mark.parametrize("tz", [None, NY], ids=["naive", "aware"])
def test_a_bedtime_after_midnight_belongs_to_the_night_before(tz, when, reason):
    day, hour, minute = when
    now = datetime(2026, 3, day, hour, minute, tzinfo=tz)
    check(run("example.com", policy=LATE, now=now), *_bedtime_expected(reason))


def test_an_early_school_night_and_a_weekend_after_midnight_do_not_mix():
    mixed = {**WEEKLY, "weekend_start": "00:30"}
    closed = {(day, hour) for day in range(9, 16) for hour in range(24)
              if run("example.com", policy=mixed, now=datetime(2026, 3, day, hour, 45)).action == BLOCK}
    school = {(day, hour) for day in (9, 10, 11, 12, 15) for hour in (21, 22, 23)}  # Mon-Thu, Sun
    school |= {(day, hour) for day in (9, 10, 11, 12, 13) for hour in range(7)}  # the mornings after
    assert closed == school | {(day, hour) for day in (14, 15) for hour in range(9)}


# -- 4. overrides, custom blocks, block lists, bypass --------------------------------------
BED = datetime(2026, 3, 11, 22, 0)
CANARY_ON = {"block_bypass_canaries": "true"}
DOH_ON = {"block_public_doh": "true"}
BOTH_ON = {**CANARY_ON, **DOH_ON}

PIPELINE = [
    # id, domain, policy, settings, now, (action, category, reason), matched_rule
    ("plain allow", "example.com", None, None, NOON, (ALLOW, None, None), None),
    ("empty policy", "example.com", {}, None, NOON, (ALLOW, None, None), None),
    ("ads list", "ads.test", None, None, NOON, (BLOCK, ADS, R_ADS), "ads.test"),
    ("ads subdomain", "a.b.ads.test", None, None, NOON, (BLOCK, ADS, R_ADS), "ads.test"),
    ("threat list", "evil.test", None, None, NOON, (BLOCK, THREAT, R_THREAT), "evil.test"),
    ("threat wins over ads when both list it", "x.evil.test", None, None, NOON,
     (BLOCK, THREAT, R_THREAT), "evil.test"),
    ("lookalike suffix is not a match", "notads.test", None, None, NOON,
     (ALLOW, None, None), None),
    # device's own blocked domains
    ("custom block", "games.test", {"blocked_domains": ["games.test"]}, None, NOON,
     (BLOCK, POLICY, R_CUSTOM), "games.test"),
    ("custom block subdomain", "cdn.games.test", {"blocked_domains": ["games.test"]}, None,
     NOON, (BLOCK, POLICY, R_CUSTOM), "games.test"),
    ("custom block does not match parent", "games.test",
     {"blocked_domains": ["cdn.games.test"]}, None, NOON, (ALLOW, None, None), None),
    ("custom block does not match lookalike", "mygames.test",
     {"blocked_domains": ["games.test"]}, None, NOON, (ALLOW, None, None), None),
    ("custom block: query in capitals", "CDN.Games.Test", {"blocked_domains": ["games.test"]},
     None, NOON, (BLOCK, POLICY, R_CUSTOM), "games.test"),
    ("custom block: query with trailing dot", "games.test.",
     {"blocked_domains": ["games.test"]}, None, NOON, (BLOCK, POLICY, R_CUSTOM), "games.test"),
    ("custom block: entry in capitals with trailing dot", "cdn.games.test",
     {"blocked_domains": [" Games.TEST. "]}, None, NOON, (BLOCK, POLICY, R_CUSTOM),
     "games.test"),
    ("custom block reported before bedtime", "games.test",
     {"blocked_domains": ["games.test"], **NIGHTLY}, None, BED, (BLOCK, POLICY, R_CUSTOM),
     "games.test"),
    ("custom block reported before threat", "evil.test", {"blocked_domains": ["evil.test"]},
     None, NOON, (BLOCK, POLICY, R_CUSTOM), "evil.test"),
    ("bedtime reported before ads", "ads.test", NIGHTLY, None, BED,
     (BLOCK, POLICY, R_NIGHTLY), None),
    ("bedtime reported before threat", "evil.test", NIGHTLY, None, BED,
     (BLOCK, POLICY, R_NIGHTLY), None),
    ("bedtime reported before canary", "mask.icloud.com", NIGHTLY, CANARY_ON, BED,
     (BLOCK, POLICY, R_NIGHTLY), None),
    # device allowlist
    ("device allow, nothing to cancel", "school.test", {"allowed_domains": ["school.test"]},
     None, NOON, (ALLOW, None, R_DEV_ALLOW), "school.test"),
    ("device allow cancels custom block", "school.test",
     {"allowed_domains": ["school.test"], "blocked_domains": ["school.test"]}, None, NOON,
     (ALLOW, None, R_DEV_ALLOW), "school.test"),
    ("device allow of a subdomain beats block of the parent", "ok.games.test",
     {"allowed_domains": ["ok.games.test"], "blocked_domains": ["games.test"]}, None, NOON,
     (ALLOW, None, R_DEV_ALLOW), "ok.games.test"),
    ("sibling of the allowed subdomain stays blocked", "bad.games.test",
     {"allowed_domains": ["ok.games.test"], "blocked_domains": ["games.test"]}, None, NOON,
     (BLOCK, POLICY, R_CUSTOM), "games.test"),
    ("device allow cancels bedtime", "school.test",
     {"allowed_domains": ["school.test"], **NIGHTLY}, None, BED,
     (ALLOW, None, R_DEV_ALLOW), "school.test"),
    ("device allow cancels weekly bedtime", "www.school.test",
     {"allowed_domains": ["school.test"], **WEEKLY}, None, datetime(2026, 3, 14, 1, 0),
     (ALLOW, None, R_DEV_ALLOW), "school.test"),
    ("device allow cancels ads", "ads.test", {"allowed_domains": ["ads.test"]}, None, NOON,
     (ALLOW, None, R_DEV_ALLOW), "ads.test"),
    ("device allow of parent cancels ads on subdomain", "x.ads.test",
     {"allowed_domains": ["ads.test"]}, None, NOON, (ALLOW, None, R_DEV_ALLOW), "ads.test"),
    ("device allow: capitals and trailing dot", "ads.test",
     {"allowed_domains": ["ADS.Test."]}, None, NOON, (ALLOW, None, R_DEV_ALLOW), "ads.test"),
    ("device allow never cancels a threat", "evil.test", {"allowed_domains": ["evil.test"]},
     None, NOON, (BLOCK, THREAT, R_THREAT), "evil.test"),
    ("device allow never cancels a threat at bedtime either", "evil.test",
     {"allowed_domains": ["evil.test"], **NIGHTLY}, None, BED, (BLOCK, THREAT, R_THREAT),
     "evil.test"),
    ("device allow cancels canary", "mask.icloud.com",
     {"allowed_domains": ["mask.icloud.com"]}, CANARY_ON, NOON, (ALLOW, None, R_DEV_ALLOW),
     "mask.icloud.com"),
    ("device allow cancels public resolver block", "dns.google",
     {"allowed_domains": ["dns.google"]}, DOH_ON, NOON, (ALLOW, None, R_DEV_ALLOW),
     "dns.google"),
    ("device allow for another site changes nothing", "ads.test",
     {"allowed_domains": ["school.test"]}, None, NOON, (BLOCK, ADS, R_ADS), "ads.test"),
    # bypass canaries / public encrypted-DNS resolvers
    ("canary off by default", "use-application-dns.net", None, None, NOON,
     (ALLOW, None, None), None),
    ("canary explicitly off", "mask.icloud.com", None, {"block_bypass_canaries": "false"},
     NOON, (ALLOW, None, None), None),
    ("firefox canary", "use-application-dns.net", None, CANARY_ON, NOON,
     (BLOCK, BYPASS, R_CANARY), "use-application-dns.net"),
    ("private relay canary", "mask.icloud.com", None, CANARY_ON, NOON,
     (BLOCK, BYPASS, R_CANARY), "mask.icloud.com"),
    ("private relay h2 canary", "mask-h2.icloud.com", None, CANARY_ON, NOON,
     (BLOCK, BYPASS, R_CANARY), "mask-h2.icloud.com"),
    ("canary subdomain", "a.mask.icloud.com", None, CANARY_ON, NOON,
     (BLOCK, BYPASS, R_CANARY), "mask.icloud.com"),
    ("canary: capitals and trailing dot", "Mask.iCloud.COM.", None, CANARY_ON, NOON,
     (BLOCK, BYPASS, R_CANARY), "mask.icloud.com"),
    ("canary setting spelled 1", "mask.icloud.com", None, {"block_bypass_canaries": "1"},
     NOON, (BLOCK, BYPASS, R_CANARY), "mask.icloud.com"),
    ("canary setting spelled ON", "mask.icloud.com", None, {"block_bypass_canaries": " ON "},
     NOON, (BLOCK, BYPASS, R_CANARY), "mask.icloud.com"),
    ("icloud.com itself is not a canary", "icloud.com", None, BOTH_ON, NOON,
     (ALLOW, None, None), None),
    ("canary setting does not block resolvers", "dns.google", None, CANARY_ON, NOON,
     (ALLOW, None, None), None),
    ("resolver setting does not block canaries", "mask.icloud.com", None, DOH_ON, NOON,
     (ALLOW, None, None), None),
    ("public resolver", "dns.google", None, DOH_ON, NOON, (BLOCK, BYPASS, R_DOH),
     "dns.google"),
    ("public resolver subdomain", "abc123.dns.nextdns.io", None, DOH_ON, NOON,
     (BLOCK, BYPASS, R_DOH), "dns.nextdns.io"),
    ("public resolver: capitals and trailing dot", "Cloudflare-DNS.com.", None, DOH_ON, NOON,
     (BLOCK, BYPASS, R_DOH), "cloudflare-dns.com"),
    ("most specific resolver entry is reported", "mozilla.cloudflare-dns.com", None, DOH_ON,
     NOON, (BLOCK, BYPASS, R_DOH), "mozilla.cloudflare-dns.com"),
    ("google.com is not a resolver", "google.com", None, BOTH_ON, NOON,
     (ALLOW, None, None), None),
]


@pytest.mark.parametrize("domain,policy,settings,now,expected,rule",
                         [c[1:] for c in PIPELINE], ids=[c[0] for c in PIPELINE])
def test_pipeline(domain, policy, settings, now, expected, rule):
    result = run(domain, policy=policy, settings=settings, now=now)
    check(result, *expected)
    assert result.matched_rule == rule


def test_bypass_is_reported_before_block_lists():
    sources = [Source(THREAT, "mask.icloud.com"), Source(ADS, "dns.google")]
    check(run("mask.icloud.com", settings=BOTH_ON, sources=sources), BLOCK, BYPASS, R_CANARY)
    check(run("dns.google", settings=BOTH_ON, sources=sources), BLOCK, BYPASS, R_DOH)


def test_allowlisted_canary_on_a_threat_list_is_still_a_threat():
    sources = [Source(THREAT, "mask.icloud.com")]
    check(run("mask.icloud.com", policy={"allowed_domains": ["mask.icloud.com"]},
              settings=CANARY_ON, sources=sources), BLOCK, THREAT, R_THREAT)


@pytest.mark.parametrize("category,reason", [
    (categories.ADULT, "adult content"), (categories.GAMBLING, "gambling site"),
    (categories.SOCIAL, "social media"), (categories.GAMING, "gaming"),
    (categories.STREAMING, "streaming service"), ("mystery", "blocked by Home Radar"),
])
def test_category_reasons_and_device_allow(category, reason):
    sources = [Source(category, "site.test", source="category list")]
    result = run("www.site.test", sources=sources)
    check(result, BLOCK, category, reason)
    assert (result.source, result.matched_rule) == ("category list", "site.test")
    check(run("www.site.test", policy={"allowed_domains": ["site.test"]}, sources=sources),
          ALLOW, None, R_DEV_ALLOW)


# -- 5. household allowlist ----------------------------------------------------------------
SOON = datetime.now(timezone.utc) + timedelta(hours=1)
AGO = datetime.now(timezone.utc) - timedelta(seconds=1)
KID = {"id": 7, "is_authorized": 1}

HOUSEHOLD = [
    # id, rows, domain, device, policy, now, expected
    ("household allow cancels ads", [row("ads.test")], "ads.test", None, None, NOON,
     (ALLOW, None, R_HOUSE_ALLOW)),
    ("household allow of parent covers subdomain", [row("ads.test")], "x.y.ads.test", None,
     None, NOON, (ALLOW, None, R_HOUSE_ALLOW)),
    ("household allow of subdomain does not cover parent", [row("x.ads.test")], "ads.test",
     None, None, NOON, (BLOCK, ADS, R_ADS)),
    ("household allow: query capitals and trailing dot", [row("school.test")], "School.Test.",
     None, {"blocked_domains": ["school.test"]}, NOON, (ALLOW, None, R_HOUSE_ALLOW)),
    ("household allow with nothing to cancel", [row("school.test")], "school.test", None,
     None, NOON, (ALLOW, None, R_HOUSE_ALLOW)),
    ("household allow cancels a device's custom block", [row("school.test")], "school.test",
     KID, {"blocked_domains": ["school.test"]}, NOON, (ALLOW, None, R_HOUSE_ALLOW)),
    ("household allow cancels bedtime", [row("school.test")], "school.test", KID, NIGHTLY,
     BED, (ALLOW, None, R_HOUSE_ALLOW)),
    ("household allow does not cancel a pause", [row("school.test")], "school.test", KID,
     {"internet_enabled": False}, NOON, (BLOCK, POLICY, REASON_PAUSED)),
    ("household allow does not free a blocked device", [row("school.test")], "school.test",
     {"id": 7, "is_authorized": 2}, None, NOON, (BLOCK, POLICY, REASON_QUARANTINE)),
    ("unconfirmed household allow never cancels a threat", [row("evil.test")], "evil.test",
     None, None, NOON, (BLOCK, THREAT, R_THREAT)),
    ("confirmed household allow cancels a threat", [row("evil.test", confirmed=True)],
     "evil.test", None, None, NOON, (ALLOW, None, R_HOUSE_ALLOW)),
    ("confirmed household allow covers threat subdomain", [row("evil.test", confirmed=True)],
     "cdn.evil.test", None, None, NOON, (ALLOW, None, R_HOUSE_ALLOW)),
    ("confirmed entry preferred over unconfirmed one",
     [row("evil.test"), row("evil.test", "device", 7, confirmed=True)], "evil.test", KID,
     None, NOON, (ALLOW, None, R_DEV_ALLOW)),
    ("temporary household allow still running", [row("ads.test", expires=SOON)], "ads.test",
     None, None, NOON, (ALLOW, None, R_HOUSE_ALLOW)),
    ("expired household allow is ignored", [row("ads.test", expires=AGO)], "ads.test", None,
     None, NOON, (BLOCK, ADS, R_ADS)),
    ("expired confirmed allow no longer cancels a threat",
     [row("evil.test", confirmed=True, expires=AGO)], "evil.test", None, None, NOON,
     (BLOCK, THREAT, R_THREAT)),
    ("device-scoped entry for this device", [row("ads.test", "device", 7)], "ads.test", KID,
     None, NOON, (ALLOW, None, R_DEV_ALLOW)),
    ("device-scoped entry for another device", [row("ads.test", "device", 8)], "ads.test",
     KID, None, NOON, (BLOCK, ADS, R_ADS)),
    ("device-scoped entry without a known device", [row("ads.test", "device", 7)],
     "ads.test", None, None, NOON, (BLOCK, ADS, R_ADS)),
    ("device-scoped entry preferred over household one",
     [row("ads.test"), row("ads.test", "device", 7)], "ads.test", KID, None, NOON,
     (ALLOW, None, R_DEV_ALLOW)),
    ("policy allowed_domains wins the name over household entry", [row("ads.test")],
     "ads.test", KID, {"allowed_domains": ["ads.test"]}, NOON, (ALLOW, None, R_DEV_ALLOW)),
    ("confirmed household allow survives the device also listing the site",
     [row("evil.test", confirmed=True)], "evil.test", KID,
     {"allowed_domains": ["evil.test"]}, NOON, (ALLOW, None, R_HOUSE_ALLOW)),
    ("unconfirmed household allow plus device listing still leaves a threat blocked",
     [row("evil.test")], "evil.test", KID,
     {"allowed_domains": ["evil.test"]}, NOON, (BLOCK, THREAT, R_THREAT)),
]


def _hh(case):
    return case if type(case) is not tuple else pytest.param(*case[1:], id=case[0])


@pytest.mark.parametrize("rows,domain,device,policy,now,expected", [_hh(c) for c in HOUSEHOLD])
def test_household_allowlist(household_allowlist, rows, domain, device, policy, now, expected):
    household_allowlist(*rows)
    check(run(domain, device=device, policy=policy, now=now), *expected)


def test_household_allow_cancels_bypass_but_not_unconfirmed_threat(household_allowlist):
    household_allowlist(row("dns.google"), row("mask.icloud.com"))
    check(run("dns.google", settings=BOTH_ON), ALLOW, None, R_HOUSE_ALLOW)
    check(run("mask.icloud.com", settings=BOTH_ON), ALLOW, None, R_HOUSE_ALLOW)
    check(run("mask.icloud.com", settings=BOTH_ON, sources=[Source(THREAT, "icloud.com")]),
          BLOCK, THREAT, R_THREAT)


def test_allowlist_failure_never_breaks_dns(monkeypatch):
    monkeypatch.setattr(allowlist, "_load", lambda: 1 / 0)
    check(run("ads.test"), BLOCK, ADS, R_ADS)
    check(run("example.com"), ALLOW, None, None)


# -- 6. SafeSearch / YouTube Restricted Mode ------------------------------------------------
SAFE = {"safesearch_enabled": "true"}
G, B, D = "forcesafesearch.google.com", "strict.bing.com", "safe.duckduckgo.com"
YT_S, YT_M = "restrict.youtube.com", "restrictmoderate.youtube.com"

SAFESEARCH = [
    # id, domain, settings, (provider, cname) or None
    ("off by default", "www.google.com", {}, None),
    ("explicitly off", "www.google.com", {"safesearch_enabled": "false"}, None),
    ("google", "www.google.com", SAFE, ("google", G)),
    ("google apex", "google.com", SAFE, ("google", G)),
    ("google country domain", "www.google.co.uk", SAFE, ("google", G)),
    ("google: capitals and trailing dot", "WWW.Google.COM.", SAFE, ("google", G)),
    ("setting spelled On", "www.google.de", {"safesearch_enabled": " On "}, ("google", G)),
    ("bing", "www.bing.com", SAFE, ("bing", B)),
    ("bing apex is not rewritten", "bing.com", SAFE, None),
    ("duckduckgo", "duckduckgo.com", SAFE, ("duckduckgo", D)),
    ("duckduckgo www", "www.duckduckgo.com", SAFE, ("duckduckgo", D)),
    ("other google hosts untouched", "mail.google.com", SAFE, None),
    ("subdomain of a search host untouched", "x.www.google.com", SAFE, None),
    ("ordinary site untouched", "example.com", SAFE, None),
    ("safesearch does not restrict youtube", "www.youtube.com", SAFE, None),
    ("youtube off", "www.youtube.com", {"youtube_restricted": "off"}, None),
    ("youtube unknown level means off", "www.youtube.com", {"youtube_restricted": "max"}, None),
    ("youtube strict", "www.youtube.com", {"youtube_restricted": "strict"}, ("youtube", YT_S)),
    ("youtube moderate", "m.youtube.com", {"youtube_restricted": "moderate"},
     ("youtube", YT_M)),
    ("youtube level in capitals", "youtubei.googleapis.com", {"youtube_restricted": "STRICT"},
     ("youtube", YT_S)),
    ("youtube nocookie", "www.youtube-nocookie.com", {"youtube_restricted": "strict"},
     ("youtube", YT_S)),
    ("youtube apex is not rewritten", "youtube.com", {"youtube_restricted": "strict"}, None),
    ("youtube restriction does not touch search", "www.google.com",
     {"youtube_restricted": "strict"}, None),
]


@pytest.mark.parametrize("domain,settings,target", [c[1:] for c in SAFESEARCH],
                         ids=[c[0] for c in SAFESEARCH])
def test_safesearch_rewrite(domain, settings, target):
    result = run(domain, settings=settings)
    if target is None:
        check(result, ALLOW, None, None)
        assert result.rewrite is None
        return
    check(result, REWRITE, None, "SafeSearch")
    assert result.source == "safesearch"
    assert result.matched_rule == domain.rstrip(".").lower()
    assert result.rewrite == {"provider": target[0], "cname": target[1]}
    assert not result.blocked


SAFESEARCH_ORDER = [
    # id, policy, device, quarantine, sources, now, expected
    ("pause beats rewrite", {"internet_enabled": False}, None, None, [], NOON,
     (BLOCK, POLICY, REASON_PAUSED)),
    ("blocked device beats rewrite", None, {"is_authorized": 2}, None, [], NOON,
     (BLOCK, POLICY, REASON_QUARANTINE)),
    ("new-device quarantine beats rewrite", None, None, Q_NEW, [], NOON,
     (BLOCK, QUARANTINE, "waiting for approval")),
    ("bedtime beats rewrite", NIGHTLY, None, None, [], BED, (BLOCK, POLICY, R_NIGHTLY)),
    ("custom block beats rewrite", {"blocked_domains": ["google.com"]}, None, None, [], NOON,
     (BLOCK, POLICY, R_CUSTOM)),
    ("block list beats rewrite", None, None, None, [Source(categories.SOCIAL, "google.com")],
     NOON, (BLOCK, categories.SOCIAL, "social media")),
    ("allowlisted search host is still rewritten", {"allowed_domains": ["google.com"]}, None,
     None, [], NOON, (REWRITE, None, "SafeSearch")),
    ("allowlisted during bedtime: reachable but still safe",
     {"allowed_domains": ["google.com"], **NIGHTLY}, None, None, [], BED,
     (REWRITE, None, "SafeSearch")),
    ("allowlist cancels the list hit, rewrite no longer applies",
     {"allowed_domains": ["google.com"]}, None, None,
     [Source(categories.SOCIAL, "google.com")], NOON, (ALLOW, None, R_DEV_ALLOW)),
]


@pytest.mark.parametrize("policy,device,quarantine,sources,now,expected",
                         [c[1:] for c in SAFESEARCH_ORDER],
                         ids=[c[0] for c in SAFESEARCH_ORDER])
def test_safesearch_ordering(policy, device, quarantine, sources, now, expected):
    check(run("www.google.com", policy=policy, device=device, quarantine=quarantine,
              sources=sources, now=now, settings=SAFE), *expected)


# -- 7. household custom DNS records (answered by the proxy before decide()) ----------------
CUSTOM_RECORDS = [
    ("none", None, {}),
    ("empty", "", {}),
    ("not json", "{nas.home", {}),
    ("a list, not a mapping", '["nas.home"]', {}),
    ("ipv4", '{"nas.home": "192.168.1.5"}', {"nas.home": "192.168.1.5"}),
    ("ipv6", '{"nas.home": "fd00::5"}', {"nas.home": "fd00::5"}),
    ("capitals", '{"NAS.Home": "192.168.1.5"}', {"nas.home": "192.168.1.5"}),
    ("trailing dot", '{"nas.home.": "192.168.1.5"}', {"nas.home": "192.168.1.5"}),
    ("spaces", '{" nas.home ": " 192.168.1.5 "}', {"nas.home": "192.168.1.5"}),
    ("single-label name", '{"printer": "10.0.0.9"}', {"printer": "10.0.0.9"}),
    ("value is a host name", '{"nas.home": "other.home"}', {}),
    ("value is not text", '{"nas.home": 5}', {}),
    ("empty name", '{".": "10.0.0.1", "": "10.0.0.2"}', {}),
    ("bad entry does not drop the good one",
     '{"a.home": "nope", "b.home": "10.0.0.2"}', {"b.home": "10.0.0.2"}),
]


@pytest.mark.parametrize("raw,expected", [c[1:] for c in CUSTOM_RECORDS],
                         ids=[c[0] for c in CUSTOM_RECORDS])
def test_custom_records_normalization(raw, expected):
    assert normalize_custom_records(raw) == expected


def test_custom_record_does_not_cover_subdomains():
    assert "www.nas.home" not in normalize_custom_records('{"nas.home": "192.168.1.5"}')


# -- 8. shape of the result -----------------------------------------------------------------
def test_decision_flags_and_dict():
    threat = run("evil.test")
    assert threat.blocked and threat.is_threat and threat.source == "malware list"
    ads = run("ads.test")
    assert ads.blocked and not ads.is_threat
    assert ads.as_dict() == {"action": BLOCK, "category": ADS, "reason": R_ADS,
                             "source": "ad list", "matched_rule": "ads.test"}
    plain = run("example.com")
    assert not plain.blocked and not plain.is_threat
    assert plain.as_dict() == {"action": ALLOW, "category": None, "reason": None,
                               "source": None, "matched_rule": None}
