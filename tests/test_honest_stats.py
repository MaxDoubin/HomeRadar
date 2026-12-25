"""Honest block statistics and explicit blocklist state (Group A)."""
from __future__ import annotations

import json

import pytest

from backend import config
from backend.db import models
from backend.dns import categories
from backend.dns.blocklists import UpdateResult
from backend.maintenance import health_report
from backend.monitor import blocklist_status as bs


def _device(conn):
    return models.upsert_device(conn, "aa:bb:cc:00:00:01", "10.0.0.5", None, None)


def _log(conn, device_id, domain, category, blocked=True):
    models.log_traffic(
        conn, device_id=device_id, domain=domain, was_blocked=blocked, block_category=category
    )


def test_summary_splits_blocks(db_path):
    with models.get_conn(db_path) as conn:
        device = _device(conn)
        _log(conn, device, "evil.example", categories.THREAT)
        _log(conn, device, "doubleclick.net", categories.ADS_TRACKERS)
        _log(conn, device, "doubleclick.net", None)            # legacy tracker row
        _log(conn, device, "unknown-bad.example", None)         # legacy unknown -> threat
        _log(conn, device, "game.example", categories.POLICY)   # bedtime
        _log(conn, device, "x.example", categories.QUARANTINE)
        _log(conn, device, "fine.example", None, blocked=False)
        summary = models.traffic_summary(conn, hours=24)
    assert summary["blocked"] == 6
    assert summary["threats_blocked"] == 2
    assert summary["trackers_blocked"] == 2
    assert summary["other_blocked"] == 2
    assert (
        summary["threats_blocked"] + summary["trackers_blocked"] + summary["other_blocked"]
        == summary["blocked"]
    )
    bucket = summary["timeline"][0]
    assert bucket["blocked"] == 6
    assert (bucket["threats"], bucket["trackers"], bucket["other"]) == (2, 2, 2)


def test_status_never_downloaded_updating_ready(db_path):
    with models.get_conn(db_path) as conn:
        assert bs.blocklist_status(conn, domain_count=0)["state"] == "never_downloaded"
        with bs.updating():
            assert bs.blocklist_status(conn, domain_count=0)["state"] == "updating"
        assert bs.blocklist_status(conn, domain_count=0)["state"] == "never_downloaded"
        bs.record_results(conn, [UpdateResult("https://example.test/a", 5, "ok")])
        status = bs.blocklist_status(conn, domain_count=5)
    assert status["state"] == "ready"
    assert status["last_success_at"]
    assert status["sources"][0]["status"] == "ready"
    assert status["stale"] is False


def test_loaded_list_without_metadata_is_ready(db_path):
    with models.get_conn(db_path) as conn:
        status = bs.blocklist_status(conn, domain_count=10)
    assert status["state"] == "ready"
    assert status["last_success_at"] is None


def test_failed_state_sanitizes_error(db_path):
    nasty = (
        "failed https://user:hunter2@lists.example.test/hosts?token=abc "
        "reading /home/pi/homeradar/data/blocklist.txt user:hunter2@host " + "x" * 400
    )
    with models.get_conn(db_path) as conn:
        bs.record_results(conn, [UpdateResult("https://user:pw@lists.example.test/h?k=1", 0, "error", nasty)])
        status = bs.blocklist_status(conn, domain_count=0)
    assert status["state"] == "failed"
    error = status["last_error"]
    assert error and len(error) <= 200
    for secret in ("hunter2", "token=abc", "/home/pi", "user:pw", "?k=1"):
        assert secret not in error
        assert secret not in json.dumps(status)


def test_traceback_error_is_replaced():
    assert "Traceback" not in bs.sanitize_error("Traceback (most recent call last):\n  File x")


def test_last_success_preserved_after_failure(db_path):
    source = "https://example.test/a"
    with models.get_conn(db_path) as conn:
        bs.record_results(conn, [UpdateResult(source, 5, "ok")])
        first = bs.blocklist_status(conn, domain_count=5)["last_success_at"]
        bs.record_results(conn, [UpdateResult(source, 0, "error", "boom", "Couldn't reach example.test.")])
        status = bs.blocklist_status(conn, domain_count=5)
    assert status["state"] == "ready"  # previous list still protecting
    assert status["last_success_at"] == first
    assert status["sources"][0]["last_success_at"] == first
    assert status["sources"][0]["status"] == "failed"
    assert status["last_error"] == "Couldn't reach example.test."


def test_dashboard_health_and_blocklists_expose_status(client, patched_blocklists, db_path):
    dashboard = client.get("/dashboard").json()
    assert dashboard["blocklists"]["state"] == "never_downloaded"
    assert dashboard["status"]["blocklist_status"] == "never_downloaded"
    for key in ("threats_blocked", "trackers_blocked", "other_blocked"):
        assert key in dashboard["traffic"]
    assert client.get("/traffic/summary").json()["threats_blocked"] == 0
    listing = client.get("/blocklists").json()
    assert {"domain_count", "sources", "status"} <= set(listing)
    assert "path" not in listing  # FZ-06: no server filesystem path in the response
    assert listing["status"]["state"] == "never_downloaded"
    health = client.get("/health").json()
    assert health["blocklists"]["state"] == "never_downloaded"


def test_health_warns_when_failed_and_dns_enabled(monkeypatch, patched_db, db_path, patched_blocklists):
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(config, "BLOCKLIST_PATH", patched_blocklists.path)
    with models.get_conn(db_path) as conn:
        bs.record_results(conn, [UpdateResult("https://example.test/a", 0, "error", "boom")])
        report = health_report(conn)
    assert report["blocklists"]["state"] == "failed"
    assert report["status"] == "degraded"
    assert any("blocklist" in w.lower() for w in report["warnings"])


def test_update_endpoint_keeps_legacy_fields(client, patched_blocklists, auth_headers, monkeypatch):
    def fake_update(urls=None, timeout=30):
        assert bs.is_updating()
        patched_blocklists.replace({"a.example.com", "b.example.com", "c.example.com"})
        return [UpdateResult("https://example.test/hosts", 3, "ok")]

    monkeypatch.setattr(patched_blocklists, "update", fake_update)
    body = client.post("/blocklists/update", headers=auth_headers).json()
    assert body["ok"] is True
    assert body["domain_count"] == 3
    source = body["sources"][0]
    assert source["url"] == "https://example.test/hosts"
    assert source["source"] == source["url"] and source["status"] == "ok" and source["ok"] is True
    assert body["status"]["state"] == "ready"
    assert not bs.is_updating()


def test_updating_flag_cleared_after_exception():
    with pytest.raises(RuntimeError):
        with bs.updating():
            raise RuntimeError("boom")
    assert not bs.is_updating()


def test_update_crash_recorded_as_failed(client, patched_blocklists, auth_headers, monkeypatch, db_path):
    monkeypatch.setattr(config, "BLOCKLIST_URLS", ["https://example.test/hosts"])

    def crash(urls=None, timeout=30):
        raise OSError("disk full at /var/lib/homeradar/blocklist.txt")

    monkeypatch.setattr(patched_blocklists, "update", crash)
    try:
        client.post("/blocklists/update", headers=auth_headers)
    except OSError:
        pass
    assert not bs.is_updating()
    with models.get_conn(db_path) as conn:
        status = bs.blocklist_status(conn, domain_count=0)
    assert status["state"] == "failed"
    assert "/var/lib" not in json.dumps(status)


def test_sanitize_schemeless_query_and_tokens():
    out = bs.sanitize_error("bad lists.example.test/hosts?token=abc123 Authorization: Bearer s3cr3t")
    assert "abc123" not in out and "s3cr3t" not in out


def test_category_list_rows_do_not_change_the_community_blocklist_state(db_path):
    """blocklist_metadata also holds the per-category lists (Group B). A failed or
    downloaded category list must not make the community list look failed/ready."""
    from backend.dns import category_lists

    category_url = category_lists.SOURCES[categories.THREAT][0].url
    with models.get_conn(db_path) as conn:
        bs.record_results(conn, [UpdateResult(category_url, 0, "error", "boom", "It failed.")])
        status = bs.blocklist_status(conn, domain_count=0)
        assert status["state"] == "never_downloaded"
        assert status["sources"] == [] and status["last_error"] is None
        bs.record_results(conn, [UpdateResult("https://a.example/hosts.txt", 5, "ok")])
        status = bs.blocklist_status(conn, domain_count=5)
        assert status["state"] == "ready" and status["last_error"] is None
        assert [s["url"] for s in status["sources"]] == ["https://a.example/hosts.txt"]
        # The category row is still stored, with its last_success_at untouched (None).
        row = conn.execute(
            "SELECT status, last_success_at FROM blocklist_metadata WHERE source = ?",
            (bs.safe_source(category_url),),
        ).fetchone()
        assert (row["status"], row["last_success_at"]) == ("error", None)
