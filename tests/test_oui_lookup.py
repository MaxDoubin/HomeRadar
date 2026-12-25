import socket
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.discovery import oui_lookup
from backend.discovery.oui_lookup import (
    RANDOMIZED_LABEL,
    is_placeholder_vendor,
    is_randomized_mac,
    lookup_vendor,
    normalize_mac,
)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)


@pytest.fixture
def fresh_table(monkeypatch):
    monkeypatch.setattr(oui_lookup, "_table", None)


def test_known_prefixes():
    assert lookup_vendor("F0:18:98:11:22:33") == "Apple"
    assert lookup_vendor("b8-27-eb-00-00-00") == "Raspberry Pi Foundation"


def test_bundled_table_is_large():
    assert len(oui_lookup._get_table()) > 20000


def test_locally_administered_returns_none_not_label():
    assert lookup_vendor("02:11:22:33:44:55") is None
    assert lookup_vendor("DA:A1:19:00:00:01") is None


def test_multicast_and_invalid_return_none():
    assert lookup_vendor("01:00:5E:00:00:01") is None
    assert lookup_vendor("nonsense") is None
    assert lookup_vendor("") is None


def test_never_returns_legacy_label():
    for first in range(256):
        assert lookup_vendor(f"{first:02X}:11:22:33:44:55") != RANDOMIZED_LABEL


def test_is_randomized_mac():
    assert is_randomized_mac("02:11:22:33:44:55")
    assert is_randomized_mac("da-a1-19-00-00-01")
    assert not is_randomized_mac("02:42:AC:11:00:02")  # docker
    assert not is_randomized_mac("F0:18:98:11:22:33")  # globally administered
    assert not is_randomized_mac("03:11:22:33:44:55")  # multicast
    assert not is_randomized_mac("garbage")
    assert not is_randomized_mac("")


def test_normalize_mac():
    assert normalize_mac("b8-27-eb-00-00-00") == "B8:27:EB:00:00:00"
    assert normalize_mac("b827.eb00.0000") == "B8:27:EB:00:00:00"
    assert normalize_mac("b827eb") is None
    assert normalize_mac("not-a-mac") is None


def test_placeholder_helper():
    assert is_placeholder_vendor(None)
    assert is_placeholder_vendor("")
    assert is_placeholder_vendor("  ")
    assert is_placeholder_vendor("unknown")
    assert is_placeholder_vendor("UNKNOWN")
    assert is_placeholder_vendor("private / RANDOMIZED mac")
    assert not is_placeholder_vendor("Apple")


def test_threaded_lookups_consistent(fresh_table, monkeypatch):
    macs = [f"{(i * 4) % 256:02X}:{i % 256:02X}:{(i >> 8) % 256:02X}:00:00:01" for i in range(3000)]
    macs.append("F0:18:98:AA:BB:CC")
    expected = {m: lookup_vendor(m) for m in macs}
    monkeypatch.setattr(oui_lookup, "_table", None)  # force a concurrent first load

    def work(_):
        results = {m: lookup_vendor(m) for m in macs}
        return results, lookup_vendor("F0:18:98:AA:BB:CC")

    with ThreadPoolExecutor(max_workers=12) as pool:
        outcomes = list(pool.map(work, range(12)))
    for results, known in outcomes:
        assert known == "Apple"
        assert results == expected


def test_load_failure_not_cached(fresh_table, monkeypatch):
    real = oui_lookup._load_table
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("boom")
        return real()

    monkeypatch.setattr(oui_lookup, "_load_table", flaky)
    # first call hits the failure: fallback entries still answer, nothing cached
    assert lookup_vendor("D8:EB:46:00:00:01") is None
    assert oui_lookup._table is None
    # the very next call retries the real load and succeeds
    assert lookup_vendor("D8:EB:46:00:00:01") == "Google"
    assert calls["n"] == 2
    assert lookup_vendor("F0:18:98:00:00:01") == "Apple"
    assert calls["n"] == 2
