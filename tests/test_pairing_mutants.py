"""Behaviour tests for backend/pairing.py: lockout maths, expiry edges, token parsing.

Targets survivors found by mutation testing (docs/quality/MUTATION_TESTING.md).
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


def test_verify_token_with_no_stored_token_creates_one_and_rejects(conn):
    assert not pairing.verify_token(conn, "guess")
    assert _get(conn, "pairing_token")


# --- issuing / status -----------------------------------------------------

@pytest.mark.parametrize(
    "asked,got", [(0, 60), (59, 60), (60, 60), (61, 61), (600, 600), (3600, 3600), (3601, 3600), (10**6, 3600)]
)
def test_issue_ttl_is_clamped(conn, asked, got):
    assert pairing.issue_pairing_code(conn, asked)["expires_in"] == got


def test_issue_stores_code_expiry_and_resets_lockout(conn):
    _set(conn, pairing_fail_count="4", pairing_locked_until="2099-01-01T00:00:00+00:00")
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn, 120)
    assert _get(conn, "pairing_code") == issued["code"]
    assert pairing._parse_iso(_get(conn, "pairing_code_expires_at")) == T0 + timedelta(seconds=120)
    assert _get(conn, "pairing_fail_count") == "0"
    assert _get(conn, "pairing_locked_until") == ""
    assert not pairing._is_locked(conn)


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


def test_redeem_without_outstanding_code_counts_as_failure_even_with_half_state(conn):
    with freeze_time(T0):
        # code present but no expiry
        _set(conn, pairing_code="111111", pairing_code_expires_at="")
        assert pairing.redeem_pairing_code(conn, "111111") is None
        assert _get(conn, "pairing_fail_count") == "1"
        # expiry present (future) but no code
        _set(conn, pairing_code="", pairing_code_expires_at=(T0 + timedelta(hours=1)).isoformat())
        assert pairing.redeem_pairing_code(conn, "") is None
        assert _get(conn, "pairing_fail_count") == "2"
        # nothing at all
        assert pairing.redeem_pairing_code(conn, "999999") is None
        assert _get(conn, "pairing_fail_count") == "3"


def test_empty_presented_code_never_matches_and_counts(conn):
    with freeze_time(T0):
        pairing.issue_pairing_code(conn)
        assert pairing.redeem_pairing_code(conn, "") is None
        assert _get(conn, "pairing_fail_count") == "1"


def test_expired_code_cannot_be_redeemed_and_counts_failure(conn):
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn, 60)
    with freeze_time(T0 + timedelta(seconds=61)):
        assert pairing.redeem_pairing_code(conn, issued["code"]) is None
        assert _get(conn, "pairing_fail_count") == "1"


def test_five_wrong_guesses_lock_out_even_the_right_code_for_five_minutes(conn):
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn, 3600)
        wrong = "000000" if issued["code"] != "000000" else "000001"
        for i in range(4):
            assert pairing.redeem_pairing_code(conn, wrong) is None
            assert _get(conn, "pairing_fail_count") == str(i + 1)
            assert not pairing._is_locked(conn)
        # a valid code still works on the 5th attempt before lock engages
        assert pairing.redeem_pairing_code(conn, wrong) is None  # 5th failure
        assert _get(conn, "pairing_fail_count") == "5"
        assert pairing._is_locked(conn)
        locked_until = pairing._parse_iso(_get(conn, "pairing_locked_until"))
        assert locked_until == T0 + timedelta(seconds=300)
        # right code is refused while locked and does not consume it
        assert pairing.redeem_pairing_code(conn, issued["code"]) is None
        assert _get(conn, "pairing_code") == issued["code"]
        # failures while locked do not push the lock out or bump the counter
        assert _get(conn, "pairing_fail_count") == "5"
    with freeze_time(T0 + timedelta(seconds=299)):
        assert pairing.redeem_pairing_code(conn, issued["code"]) is None
    with freeze_time(T0 + timedelta(seconds=300)):  # lock expires exactly at boundary
        assert not pairing._is_locked(conn)
        assert pairing.redeem_pairing_code(conn, issued["code"])


def test_lock_boundary_is_exclusive(conn):
    _set(conn, pairing_locked_until=(T0 + timedelta(seconds=10)).isoformat())
    with freeze_time(T0 + timedelta(seconds=9, milliseconds=999)):
        assert pairing._is_locked(conn)
    with freeze_time(T0 + timedelta(seconds=10)):
        assert not pairing._is_locked(conn)


def test_four_failures_then_success_resets_counter(conn):
    with freeze_time(T0):
        issued = pairing.issue_pairing_code(conn)
        for _ in range(4):
            pairing.redeem_pairing_code(conn, "bad")
        assert pairing.redeem_pairing_code(conn, issued["code"])
        assert _get(conn, "pairing_fail_count") == "0"
        assert _get(conn, "pairing_locked_until") == ""


def test_corrupt_fail_counter_restarts_at_one(conn):
    _set(conn, pairing_fail_count="garbage")
    with freeze_time(T0):
        pairing._register_failure(conn)
    assert _get(conn, "pairing_fail_count") == "1"
    assert _get(conn, "pairing_locked_until") in (None, "")


def test_missing_fail_counter_defaults_to_zero(conn):
    pairing._register_failure(conn)
    assert _get(conn, "pairing_fail_count") == "1"
    _set(conn, pairing_fail_count="")  # blank counts as zero
    pairing._register_failure(conn)
    assert _get(conn, "pairing_fail_count") == "1"


def test_clear_failures_writes_exact_values(conn):
    _set(conn, pairing_fail_count="9", pairing_locked_until="2099-01-01T00:00:00+00:00")
    pairing._clear_failures(conn)
    assert _get(conn, "pairing_fail_count") == "0"
    assert _get(conn, "pairing_locked_until") == ""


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
