"""Behaviour tests for backend/pairing.py: lockout maths, expiry edges, token parsing.

Targets survivors found by mutation testing (docs/quality/MUTATION_TESTING.md).

The lockout tests follow the hardened design (Group F1): failed-guess accounting
lives in process memory, each client IP has its own budget of ``_MAX_FAILURES``
plus a global cap of ``_MAX_GLOBAL_FAILURES``, and a redeem attempt while no code
is pending is not a guess, so it is refused without being counted.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from freezegun import freeze_time

from backend import pairing
from backend.db import models

T0 = datetime(2026, 5, 1, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn(patched_db):
    with models.get_conn(patched_db) as c:
        yield c


@pytest.fixture(autouse=True)
def _fresh_lockout_state():
    pairing._reset_failures()
    yield
    pairing._reset_failures()


def _ip(ip="unknown"):
    """(count, locked_until) for one client IP; (0, None) when it has no record."""
    return pairing._ip_failures.get(ip, (0, None))


def _set(conn, **kv):
    models.set_settings(conn, kv)


def _get(conn, key, default=None):
    return models.get_setting(conn, key, default)


# --- parsing / generators -------------------------------------------------

def test_parse_iso_handles_naive_aware_blank_and_garbage():
    assert pairing._parse_iso(None) is None
    assert pairing._parse_iso("") is None
    assert pairing._parse_iso("not a date") is None
    naive = pairing._parse_iso("2026-05-01T12:00:00")
    assert naive == T0 and naive.utcoffset() == timedelta(0)  # naive means UTC
    plus2 = pairing._parse_iso("2026-05-01T14:00:00+02:00")
    assert plus2 == T0 and plus2.utcoffset() == timedelta(0)  # converted to UTC
    assert pairing._parse_iso("2026-05-01T12:00:00+00:00") == T0


def test_token_is_long_urlsafe_and_unique():
    t = pairing.generate_token()
    assert len(t) == 43  # token_urlsafe(32)
    assert set(t) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
    assert pairing.generate_token() != t


def test_code_uses_full_million_range_and_zero_pads():
    with patch("backend.pairing.secrets.randbelow", return_value=7) as rb:
        assert pairing.generate_code() == "000007"
    rb.assert_called_once_with(1_000_000)  # 000000-999999, never 1000000
    with patch("backend.pairing.secrets.randbelow", return_value=999_999):
        assert pairing.generate_code() == "999999"


# --- token lifecycle ------------------------------------------------------

def test_token_is_minted_once_persisted_and_regeneration_invalidates(conn):
    t1 = pairing.get_or_create_token(conn)
    assert pairing.get_or_create_token(conn) == t1
    assert _get(conn, "pairing_token") == t1
    assert pairing.verify_token(conn, t1)
    t2 = pairing.regenerate_token(conn)
    assert t2 != t1 and _get(conn, "pairing_token") == t2
    assert not pairing.verify_token(conn, t1)
    assert pairing.verify_token(conn, t2)


def test_verify_token_rejects_empty_wrong_and_prefix(conn):
    t = pairing.get_or_create_token(conn)
    assert not pairing.verify_token(conn, None)
    assert not pairing.verify_token(conn, "")
    assert not pairing.verify_token(conn, t[:-1])
    assert not pairing.verify_token(conn, t + "x")
    assert not pairing.verify_token(conn, t.swapcase() if t.swapcase() != t else "x")


def test_verify_token_with_no_stored_token_rejects_and_mints_nothing(conn):
    """A stranger's (or a stale phone's) guess must not hide that nobody is paired: the
    start-up code after a restored backup depends on it."""
    for guess in ("guess", "", None):
        assert not pairing.verify_token(conn, guess)
    assert not pairing.anyone_paired(conn)
    token = pairing.get_or_create_token(conn)
    assert pairing.anyone_paired(conn) and pairing.verify_token(conn, token)


# --- issuing / status -----------------------------------------------------

@pytest.mark.parametrize(
    "asked,got", [(0, 60), (59, 60), (60, 60), (61, 61), (600, 600), (3600, 3600), (3601, 3600), (10**6, 3600)]
)
def test_issue_ttl_is_clamped(conn, asked, got):
    assert pairing.issue_pairing_code(conn, asked)["expires_in"] == got


def test_issue_stores_code_expiry_and_resets_lockout(conn):
    far = datetime(2099, 1, 1, tzinfo=timezone.utc)
    pairing._ip_failures["192.168.1.50"] = (5, far)
    pairing._global_failures = (20, far)
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn, 120)
        assert _get(conn, "pairing_code") == issued["code"]
        assert pairing._parse_iso(_get(conn, "pairing_code_expires_at")) == T0 + timedelta(seconds=120)
        assert pairing._ip_failures == {}
        assert pairing._global_failures == (0, None)
        # the previously locked-out client can use the fresh code straight away
        assert pairing.redeem_pairing_code(conn, issued["code"], "192.168.1.50")


def test_pairing_status_lifecycle_and_boundary(conn):
    assert pairing.pairing_status(conn) == {"pending": False, "expires_in": 0}
    with freeze_time(T0):
        pairing.issue_pairing_code(conn, 300)
    with freeze_time(T0 + timedelta(seconds=100)):
        assert pairing.pairing_status(conn) == {"pending": True, "expires_in": 200}
    with freeze_time(T0 + timedelta(seconds=299, milliseconds=500)):
        st = pairing.pairing_status(conn)
        assert st["pending"] is True and st["expires_in"] == 0  # not rounded up to 1
    with freeze_time(T0 + timedelta(seconds=300)):  # exactly at expiry: gone
        assert pairing.pairing_status(conn) == {"pending": False, "expires_in": 0}


def test_pairing_status_requires_both_code_and_expiry(conn):
    with freeze_time(T0):
        _set(conn, pairing_code="123456", pairing_code_expires_at="")
        assert pairing.pairing_status(conn)["pending"] is False
        _set(conn, pairing_code="", pairing_code_expires_at=(T0 + timedelta(hours=1)).isoformat())
        assert pairing.pairing_status(conn)["pending"] is False
        _set(conn, pairing_code="123456")
        assert pairing.pairing_status(conn)["pending"] is True


# --- redeeming ------------------------------------------------------------

def test_successful_redeem_returns_stored_token_and_burns_code(conn):
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn)
        token = pairing.redeem_pairing_code(conn, issued["code"])
    assert token == _get(conn, "pairing_token")
    assert _get(conn, "pairing_code") == "" and _get(conn, "pairing_code_expires_at") == ""
    assert pairing.pairing_status(conn)["pending"] is False


def test_redeem_expiry_boundary_is_exclusive(conn):
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn, 60)
    with freeze_time(T0 + timedelta(seconds=59, milliseconds=999)):
        assert pairing.redeem_pairing_code(conn, issued["code"])
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn, 60)
    with freeze_time(T0 + timedelta(seconds=60)):
        assert pairing.redeem_pairing_code(conn, issued["code"]) is None


def test_redeem_without_outstanding_code_is_refused_and_not_counted_even_with_half_state(conn):
    # With nothing (validly) pending there is nothing to guess: every attempt is
    # refused, but it must not burn the caller's or the global guess budget.
    with freeze_time(T0):
        # code present but no expiry
        _set(conn, pairing_code="111111", pairing_code_expires_at="")
        assert pairing.redeem_pairing_code(conn, "111111") is None
        assert _get(conn, "pairing_code") == "111111"  # not consumed either
        # expiry present (future) but no code
        _set(conn, pairing_code="", pairing_code_expires_at=(T0 + timedelta(hours=1)).isoformat())
        assert pairing.redeem_pairing_code(conn, "") is None
        # nothing at all
        _set(conn, pairing_code="", pairing_code_expires_at="")
        assert pairing.redeem_pairing_code(conn, "999999") is None
        assert pairing._ip_failures == {}
        assert pairing._global_failures == (0, None)


def test_empty_presented_code_never_matches_and_counts(conn):
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn)
        assert pairing.redeem_pairing_code(conn, "") is None
        assert _ip() == (1, None)
        assert pairing._global_failures == (1, None)
        assert _get(conn, "pairing_code") == issued["code"]


def test_expired_code_cannot_be_redeemed_and_is_not_counted(conn):
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn, 60)
    with freeze_time(T0 + timedelta(seconds=61)):
        assert pairing.redeem_pairing_code(conn, issued["code"]) is None
        # an expired code is no longer pending, so this was not a guess
        assert pairing._ip_failures == {}
        assert pairing._global_failures == (0, None)


def test_five_wrong_guesses_lock_out_even_the_right_code_for_five_minutes(conn):
    ip = "192.168.1.50"
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn, 3600)
        wrong = "000000" if issued["code"] != "000000" else "000001"
        for i in range(4):
            assert pairing.redeem_pairing_code(conn, wrong, ip) is None
            assert _ip(ip) == (i + 1, None)
            assert not pairing._locked(_ip(ip))
        assert pairing.redeem_pairing_code(conn, wrong, ip) is None  # 5th failure
        assert _ip(ip) == (5, T0 + timedelta(seconds=300))
        assert pairing._locked(_ip(ip))
        # right code is refused while locked and does not consume it
        assert pairing.redeem_pairing_code(conn, issued["code"], ip) is None
        assert _get(conn, "pairing_code") == issued["code"]
        # attempts while locked do not push the lock out or bump either counter
        assert pairing.redeem_pairing_code(conn, wrong, ip) is None
        assert _ip(ip) == (5, T0 + timedelta(seconds=300))
        assert pairing._global_failures == (5, None)
    with freeze_time(T0 + timedelta(seconds=299)):
        assert pairing.redeem_pairing_code(conn, issued["code"], ip) is None
    with freeze_time(T0 + timedelta(seconds=300)):  # lock expires exactly at boundary
        assert not pairing._locked(_ip(ip))
        assert pairing.redeem_pairing_code(conn, issued["code"], ip)


def test_lockout_is_per_client_ip_and_missing_ip_shares_one_bucket(conn):
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn, 3600)
        wrong = "000000" if issued["code"] != "000000" else "000001"
        for _ in range(5):
            assert pairing.redeem_pairing_code(conn, wrong, "192.168.1.66") is None
        for _ in range(5):
            assert pairing.redeem_pairing_code(conn, wrong) is None
        assert pairing._locked(_ip("192.168.1.66"))
        assert pairing._locked(_ip("unknown"))  # callers with no address share a bucket
        assert pairing.redeem_pairing_code(conn, issued["code"], "") is None
        # one noisy host must not lock out the rest of the household
        assert pairing.redeem_pairing_code(conn, issued["code"], "192.168.1.50")


def test_global_cap_locks_everyone_after_twenty_failures_for_five_minutes(conn):
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn, 3600)
        wrong = "000000" if issued["code"] != "000000" else "000001"
        for i in range(19):  # spread across hosts so no per-IP limit is involved
            assert pairing.redeem_pairing_code(conn, wrong, f"192.168.1.{i + 1}") is None
        assert pairing._global_failures == (19, None)
        assert not pairing._locked(pairing._global_failures)
        assert pairing.redeem_pairing_code(conn, wrong, "192.168.1.100") is None  # 20th
        assert pairing._global_failures == (20, T0 + timedelta(seconds=300))
        # a brand-new client with the right code is refused, and the code survives
        assert pairing.redeem_pairing_code(conn, issued["code"], "192.168.1.200") is None
        assert _get(conn, "pairing_code") == issued["code"]
        assert pairing._global_failures == (20, T0 + timedelta(seconds=300))
    with freeze_time(T0 + timedelta(seconds=299)):
        assert pairing.redeem_pairing_code(conn, issued["code"], "192.168.1.200") is None
    with freeze_time(T0 + timedelta(seconds=300)):
        assert pairing.redeem_pairing_code(conn, issued["code"], "192.168.1.200")


def test_lock_boundary_is_exclusive():
    entry = (5, T0 + timedelta(seconds=10))
    with freeze_time(T0 + timedelta(seconds=9, milliseconds=999)):
        assert pairing._locked(entry)
    with freeze_time(T0 + timedelta(seconds=10)):
        assert not pairing._locked(entry)
    assert not pairing._locked((99, None))  # a count alone never locks


def test_four_failures_then_success_resets_counter(conn):
    ip = "192.168.1.50"
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn)
        for _ in range(4):
            pairing.redeem_pairing_code(conn, "bad", ip)
        pairing.redeem_pairing_code(conn, "bad", "192.168.1.66")
        assert _ip(ip) == (4, None)
        assert pairing.redeem_pairing_code(conn, issued["code"], ip)
        assert ip not in pairing._ip_failures
        # only the successful client's record is cleared
        assert _ip("192.168.1.66") == (1, None)


def test_bump_counts_up_and_locks_exactly_at_the_cap():
    with freeze_time(T0):
        assert pairing._bump((0, None), 5) == (1, None)
        assert pairing._bump((3, None), 5) == (4, None)
        assert pairing._bump((4, None), 5) == (5, T0 + timedelta(seconds=300))
        assert pairing._bump((19, None), 20) == (20, T0 + timedelta(seconds=300))


def test_bump_after_an_expired_lock_restarts_at_one():
    until = T0 + timedelta(seconds=300)
    with freeze_time(until - timedelta(milliseconds=1)):
        # still locked: the existing lock is kept, not replaced or cleared
        assert pairing._bump((5, until), 99) == (6, until)
    with freeze_time(until):  # lock over (boundary exclusive): fresh budget
        assert pairing._bump((5, until), 5) == (1, None)


def test_reset_failures_clears_every_record():
    far = datetime(2099, 1, 1, tzinfo=timezone.utc)
    pairing._ip_failures["192.168.1.50"] = (9, far)
    pairing._ip_failures["unknown"] = (1, None)
    pairing._global_failures = (20, far)
    pairing._reset_failures()
    assert pairing._ip_failures == {}
    assert pairing._global_failures == (0, None)


# --- bearer parsing & the FastAPI dependency ------------------------------

@pytest.mark.parametrize(
    "header,expected",
    [
        (None, None),
        ("", None),
        ("Bearer abc", "abc"),
        ("bearer abc", "abc"),
        ("BEARER abc", "abc"),
        ("Bearer   abc  ", "abc"),
        ("Bearer a b", "a b"),
        ("Bearer", None),
        ("Bearer ", None),
        ("Bearer    ", None),
        ("Basic abc", None),
        ("Token Bearer abc", None),
        ("abc Bearer", None),
        ("Bearerabc", None),
    ],
)
def test_bearer_token_parsing(header, expected):
    assert pairing._bearer_token(header) == expected


def test_require_token_accepts_each_channel_and_rejects_bad(patched_db):
    with models.get_conn(patched_db) as c:
        token = pairing.get_or_create_token(c)
    assert pairing.require_token(x_homeradar_token=token, authorization=None, homeradar_token=None) is None
    assert pairing.require_token(x_homeradar_token=None, authorization=f"Bearer {token}", homeradar_token=None) is None
    assert pairing.require_token(x_homeradar_token=None, authorization=None, homeradar_token=token) is None
    # channel precedence: a bad header is not rescued by a good cookie
    with pytest.raises(HTTPException):
        pairing.require_token(x_homeradar_token="bad", authorization=None, homeradar_token=token)
    for kwargs in (
        dict(x_homeradar_token=None, authorization=None, homeradar_token=None),
        dict(x_homeradar_token="", authorization="Basic abc", homeradar_token=""),
        dict(x_homeradar_token=None, authorization="Bearer nope", homeradar_token=None),
        dict(x_homeradar_token=None, authorization=f"Basic {token}", homeradar_token=None),
    ):
        with pytest.raises(HTTPException) as exc:
            pairing.require_token(**kwargs)
        assert exc.value.status_code == 401
        assert exc.value.detail == "Missing or invalid pairing token"
