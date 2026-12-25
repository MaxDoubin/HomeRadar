"""Safe downloads, update serialisation, reload-on-change, startup/backoff schedule."""
import asyncio
import io
import os
import threading
import time
import urllib.error
from datetime import datetime, time as dtime
from email.message import Message

import pytest

from backend import config, main
from backend.dns import blocklist_schedule as sched
from backend.dns import blocklists as bl
from backend.dns import categories as cat
from backend.dns.blocklists import BlocklistManager, UnsafeListError, fetch_list_text
from backend.dns.category_lists import CategoryManager
from backend.dns.policy import evaluate_policy, in_window, schedule_window


class Resp:
    def __init__(self, body: bytes, content_type: str | None = "text/plain", length=None):
        self._body = io.BytesIO(body)
        self.headers = Message()
        if content_type:
            self.headers["Content-Type"] = content_type
        if length is not None:
            self.headers["Content-Length"] = str(length)

    def read(self, n=-1):
        return self._body.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def redirect(code, location):
    headers = Message()
    if location:
        headers["Location"] = location
    return urllib.error.HTTPError("https://x.example/", code, "redirect", headers, io.BytesIO())


def script(monkeypatch, steps):
    """Replace the single-request seam with a scripted sequence (value or exception)."""
    seen = []

    def fake(request, timeout, context):
        seen.append(request.full_url)
        step = steps.pop(0) if isinstance(steps, list) else steps[request.full_url]
        if isinstance(step, Exception):
            raise step
        return step

    monkeypatch.setattr(bl, "_open_once", fake)
    return seen


# --- safe downloads --------------------------------------------------------------------

def test_follows_https_redirects_only(monkeypatch):
    seen = script(monkeypatch, [redirect(301, "/other"), Resp(b"a.example.com\n")])
    assert fetch_list_text("https://x.example/list") == "a.example.com\n"
    assert seen == ["https://x.example/list", "https://x.example/other"]


def test_rejects_https_to_http_redirect(monkeypatch):
    script(monkeypatch, [redirect(302, "http://evil.example/list")])
    with pytest.raises(UnsafeListError, match="non-HTTPS"):
        fetch_list_text("https://x.example/list")


def test_limits_redirect_hops(monkeypatch):
    script(monkeypatch, [redirect(302, "/again") for _ in range(20)])
    with pytest.raises(UnsafeListError, match="too many redirects"):
        fetch_list_text("https://x.example/list")


def test_oversize_body_is_rejected_not_truncated(monkeypatch):
    script(monkeypatch, [Resp(b"a.example.com\n" * 100)])
    with pytest.raises(UnsafeListError, match="safety limit"):
        fetch_list_text("https://x.example/list", max_bytes=500)


def test_declared_content_length_over_cap_rejected_early(monkeypatch):
    script(monkeypatch, [Resp(b"a.example.com\n", length=10**9)])
    with pytest.raises(UnsafeListError, match="safety limit"):
        fetch_list_text("https://x.example/list", max_bytes=1000)


def test_html_body_and_content_type_rejected(monkeypatch):
    script(monkeypatch, [Resp(b"<!DOCTYPE html><html>login</html>", "text/plain")])
    with pytest.raises(UnsafeListError, match="HTML"):
        fetch_list_text("https://x.example/list")
    script(monkeypatch, [Resp(b"a.example.com\n", "text/html; charset=utf-8")])
    with pytest.raises(UnsafeListError, match="content type"):
        fetch_list_text("https://x.example/list")


def test_empty_and_giant_line_bodies_rejected(monkeypatch):
    script(monkeypatch, [Resp(b"  \n")])
    with pytest.raises(UnsafeListError, match="empty"):
        fetch_list_text("https://x.example/list")
    script(monkeypatch, [Resp(b"a" * 10_000)])
    with pytest.raises(UnsafeListError, match="long lines"):
        fetch_list_text("https://x.example/list")


def test_total_deadline(monkeypatch):
    class Slow(Resp):
        def read(self, n=-1):
            time.sleep(0.02)
            return b"a.example.com\n"

    script(monkeypatch, [Slow(b"")])
    with pytest.raises(UnsafeListError, match="too long"):
        fetch_list_text("https://x.example/list", deadline_seconds=0.05)


def test_non_https_url_never_opened(monkeypatch):
    script(monkeypatch, [])
    with pytest.raises(ValueError):
        fetch_list_text("http://x.example/list")


def test_shrunken_list_refused_unless_forced(tmp_path, monkeypatch):
    manager = BlocklistManager(tmp_path / "bl.txt")
    big = {f"d{i}.example.com" for i in range(200)}
    manager.replace(big)
    monkeypatch.setattr(bl, "fetch_list_text", lambda url, timeout=30: "tiny.example.com\n")
    results = manager.update(["https://s.example/list"])
    assert results[0].status == "error" and "smaller" in results[0].friendly_error
    assert manager.count == 200
    results = manager.update(["https://s.example/list"], force=True)
    assert results[0].status == "ok" and manager.count == 1


def test_empty_download_keeps_old_list(tmp_path, monkeypatch):
    manager = BlocklistManager(tmp_path / "bl.txt")
    manager.replace({"keep.example.com"})
    monkeypatch.setattr(bl, "fetch_list_text", lambda url, timeout=30: "# only comments\n")
    assert manager.update(["https://s.example/list"])[0].status == "error"
    assert manager.is_blocked("keep.example.com")


def test_concurrent_updates_are_serialised(tmp_path, monkeypatch):
    manager = BlocklistManager(tmp_path / "bl.txt")
    calls, active, peak = [], [0], [0]
    gate = threading.Lock()

    def slow_fetch(url, timeout=30):
        with gate:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.15)
        calls.append(url)
        with gate:
            active[0] -= 1
        return "a.example.com\n"

    monkeypatch.setattr(bl, "fetch_list_text", slow_fetch)
    out = []
    threads = [threading.Thread(target=lambda: out.append(manager.update(["https://s.example/l"])))
               for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 1
    assert len(calls) == 1  # waiters reuse the result instead of re-downloading
    assert all(r[0].status == "ok" for r in out) and len(out) == 3
    assert manager.last_update["ok"] is True


def test_category_update_shares_safeguards(tmp_path, monkeypatch):
    manager = CategoryManager(tmp_path)
    manager.replace(cat.ADULT, {f"d{i}.example.com" for i in range(100)})
    monkeypatch.setattr("backend.dns.category_lists._download", lambda u, **k: "x.example.com\n")
    assert all(r.status == "error" for r in manager.update([cat.ADULT]))
    assert manager.downloaded_count(cat.ADULT) == 100
    assert all(r.status == "ok" for r in manager.update([cat.ADULT], force=True))


# --- reload when another process rewrites the file ------------------------------------

def _rewrite(path, text, bump):
    path.write_text(text)
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + bump))


def test_blocklist_reloads_when_file_changes(tmp_path):
    path = tmp_path / "bl.txt"
    manager = BlocklistManager(path)
    assert manager.count == 0
    _rewrite(path, "late.example.com\n", 10**9)  # the systemd timer's separate process
    assert manager.reload_if_changed() is True
    assert manager.is_blocked("x.late.example.com")
    assert manager.reload_if_changed() is False  # unchanged -> no re-read
    _rewrite(path, "later.example.com\nsecond.example.com\n", 2 * 10**9)
    assert manager.reload_if_changed()
    assert manager.count == 2 and not manager.is_blocked("late.example.com")


def test_hot_path_triggers_background_reload(tmp_path, monkeypatch):
    monkeypatch.setattr(bl, "RELOAD_CHECK_SECONDS", 0.0)
    path = tmp_path / "bl.txt"
    manager = BlocklistManager(path)
    _rewrite(path, "late.example.com\n", 10**9)
    manager.is_blocked("anything.test")
    deadline = time.time() + 3
    while manager.count == 0 and time.time() < deadline:
        time.sleep(0.01)
    assert manager.is_blocked("late.example.com")


def test_replace_wins_over_a_stale_reload(tmp_path):
    path = tmp_path / "bl.txt"
    manager = BlocklistManager(path)
    _rewrite(path, "ext.example.com\n", 10**9)
    real_parse = bl.parse_blocklist

    def racing_parse(text):
        manager.replace({"mine.example.com"})  # replace() lands while the reload parses
        return real_parse(text)

    bl.parse_blocklist = racing_parse
    try:
        assert manager.reload_if_changed() is False
    finally:
        bl.parse_blocklist = real_parse
    assert manager.is_blocked("mine.example.com") and not manager.is_blocked("ext.example.com")


def test_category_files_reload_too(tmp_path):
    manager = CategoryManager(tmp_path)
    (tmp_path / f"{cat.ADULT}.txt").write_text("porn.example.com\n")
    manager.reload_if_changed()  # (a lookup would also start this in the background)
    assert manager.matched_rule(cat.ADULT, "www.porn.example.com") == "porn.example.com"


# --- startup download, retry backoff and the loop --------------------------------------

def test_backoff_schedule():
    assert [sched.backoff_seconds(n) for n in (1, 2, 3, 4)] == [30, 60, 120, 240]
    assert sched.backoff_seconds(50) == 3600


def test_wanted_downloads_rules(tmp_path):
    manager = BlocklistManager(tmp_path / "bl.txt")
    categories = CategoryManager(tmp_path / "c")
    urls = ["https://s.example/l"]
    wanted = [cat.THREAT]
    # fresh install: due even with auto-update off
    assert sched.wanted_downloads(manager, categories, wanted, False, urls, 24) == (True, [cat.THREAT])
    manager.replace({"a.example.com"})
    categories.replace(cat.THREAT, {"t.example.com"})
    # fresh and present: nothing due
    assert sched.wanted_downloads(manager, categories, wanted, True, urls, 24) == (False, [])
    old = time.time() - 3 * 86400
    os.utime(manager.path, (old, old))
    assert sched.wanted_downloads(manager, categories, wanted, True, urls, 24) == (True, [])
    # stale but auto-update off: the app leaves refreshes to the timer
    assert sched.wanted_downloads(manager, categories, wanted, False, urls, 24) == (False, [])
    # no sources configured: never download the community list
    assert sched.wanted_downloads(BlocklistManager(tmp_path / "x.txt"), categories, [], False, [], 24) == (False, [])


def _run_loop(monkeypatch, outcomes, steps=4):
    sleeps = []
    calls = []

    def fake_sync():
        calls.append(1)
        out = outcomes[min(len(calls) - 1, len(outcomes) - 1)]
        if isinstance(out, Exception):
            raise out
        return out

    async def fake_sleep(seconds, *a, **k):
        sleeps.append(seconds)
        if len(sleeps) > steps:
            raise asyncio.CancelledError()

    monkeypatch.setattr(main, "_blocklist_refresh_sync", fake_sync)
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main._blocklist_loop())
    return sleeps


def test_loop_starts_soon_and_backs_off_after_failures(monkeypatch):
    monkeypatch.setattr(config, "BLOCKLIST_UPDATE_HOURS", 24)
    sleeps = _run_loop(monkeypatch, [False, False, False, True], steps=5)
    assert sleeps[:5] == [sched.STARTUP_DELAY_SECONDS, 30, 60, 120, 3600]
    assert main.blocklists.next_retry_at is None  # last success cleared it


def test_loop_exception_is_retried_not_fatal(monkeypatch, patched_db):
    sleeps = _run_loop(monkeypatch, [RuntimeError("boom"), True], steps=3)
    assert sleeps[1] == 30 and sleeps[2] == 3600


def test_loop_with_nothing_due_just_idles(monkeypatch):
    sleeps = _run_loop(monkeypatch, [None], steps=2)
    assert sleeps[1] == sched.idle_check_seconds()


def test_blocklists_endpoint_reports_schedule_fields(client, monkeypatch):
    monkeypatch.setattr(main.blocklists, "next_retry_at", "2030-01-01T00:00:00+00:00")
    body = client.get("/blocklists").json()
    assert {"domain_count", "sources"} <= body.keys()
    assert "path" not in body  # FZ-06: no server filesystem path in the response
    assert body["auto_update"] is config.BLOCKLIST_AUTO_UPDATE
    assert body["next_retry_at"] == "2030-01-01T00:00:00+00:00"
    assert "last_update" in body and "update_interval_hours" in body


# --- policy.py unit tests (DNS-21) -----------------------------------------------------

def test_in_window_plain_and_midnight_wrap():
    assert in_window(dtime(9), dtime(17), dtime(9))
    assert not in_window(dtime(9), dtime(17), dtime(17))
    assert in_window(dtime(21), dtime(7), dtime(23, 59))
    assert in_window(dtime(21), dtime(7), dtime(0))
    assert in_window(dtime(21), dtime(7), dtime(6, 59))
    assert not in_window(dtime(21), dtime(7), dtime(7))
    assert not in_window(dtime(21), dtime(7), dtime(20, 59))


def test_schedule_window_validation():
    assert schedule_window(None) is None
    assert schedule_window({"block_start": "21:00", "block_end": "21:00"}) is None
    assert schedule_window({"block_start": "bad", "block_end": "07:00"}) is None
    assert schedule_window({"block_start": "21:00", "block_end": "07:00"}) == (dtime(21), dtime(7))


def test_schedule_blocks_at_midnight_wrap_boundaries():
    pol = {"block_start": "22:00", "block_end": "06:00"}
    assert evaluate_policy(pol, "x.test", datetime(2026, 1, 1, 22, 0)).blocked
    assert evaluate_policy(pol, "x.test", datetime(2026, 1, 2, 5, 59)).blocked
    assert not evaluate_policy(pol, "x.test", datetime(2026, 1, 2, 6, 0)).blocked
    assert not evaluate_policy({}, "x.test").blocked and not evaluate_policy(None, "x.test").blocked
