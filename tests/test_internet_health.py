"""Internet health: outage detection, history, endpoints. All probes mocked."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from backend import config
from backend.db import models
from backend.monitor import internet_health as ih

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def probes(gw=True, dns=True, https=True, dns_ms=20.0, https_ms=100.0):
    return {
        "gateway": lambda: {"ip": "192.168.1.1", "ok": gw, "ms": 2.0 if gw else None},
        "dns": lambda ups: [{"upstream": u, "ok": dns, "ms": dns_ms if dns else None} for u in ups],
        "https": lambda: (https, https_ms if https else None),
    }


@pytest.fixture
def conn(db_path):
    with models.get_conn(db_path) as c:
        yield c


def step(conn, minutes, **kw):
    return ih.run_health_check(conn, probes(**kw), now=T0 + timedelta(minutes=minutes))


def outages(conn):
    return conn.execute("SELECT * FROM health_outages ORDER BY id").fetchall()


def alerts(conn):
    return conn.execute("SELECT * FROM alerts").fetchall()


def test_outage_start_end_duration_and_single_alert(conn):
    step(conn, 0)
    step(conn, 1, dns=False, https=False)
    assert outages(conn) == []  # one bad sample is not an outage
    step(conn, 2, dns=False, https=False)
    (o,) = outages(conn)
    assert o["cause"] == "isp" and o["ended_at"] is None
    assert o["started_at"] == (T0 + timedelta(minutes=1)).isoformat()
    step(conn, 3, dns=False, https=False)
    assert len(outages(conn)) == 1 and alerts(conn) == []
    step(conn, 13)
    (o,) = outages(conn)
    assert o["ended_at"] == (T0 + timedelta(minutes=13)).isoformat()
    (a,) = alerts(conn)
    assert a["severity"] == "info" and "12 minutes" in a["title"]
    assert "internet provider" in a["description"]
    assert o["alert_id"] == a["id"]
    step(conn, 14)
    step(conn, 15)
    assert len(alerts(conn)) == 1


def test_cause_gateway(conn):
    step(conn, -1)
    step(conn, 0, gw=False, dns=False, https=False)
    step(conn, 1, gw=False, dns=False, https=False)
    assert outages(conn)[0]["cause"] == "gateway"
    step(conn, 2)
    assert "router" in alerts(conn)[0]["description"]


def test_cause_dns(conn):
    step(conn, 0, dns=False)
    step(conn, 1, dns=False)
    assert outages(conn)[0]["cause"] == "dns"
    step(conn, 2)
    assert "DNS" in alerts(conn)[0]["description"]


def test_https_disabled_dns_failure_is_outage(conn, monkeypatch):
    monkeypatch.setattr(config, "HEALTH_HTTPS_PROBE_ENABLED", False)
    called = []
    p = probes(dns=False)
    p["https"] = lambda: called.append(1) or (True, 1.0)
    ih.run_health_check(conn, {**p, "dns": probes()["dns"]}, now=T0 - timedelta(minutes=1))
    ih.run_health_check(conn, p, now=T0)
    ih.run_health_check(conn, p, now=T0 + timedelta(minutes=1))
    assert not called
    row = conn.execute("SELECT https_ok, https_ms FROM health_samples").fetchone()
    assert row["https_ok"] is None and row["https_ms"] is None
    assert outages(conn)[0]["cause"] == "isp"


def test_flap_suppression(conn):
    for i in range(6):
        step(conn, i, dns=bool(i % 2), https=bool(i % 2))
    assert outages(conn) == [] and alerts(conn) == []


def test_slowdown_long_gets_alert_short_does_not(conn):
    for i in range(3):
        step(conn, i, dns_ms=900.0)
    (o,) = outages(conn)
    assert o["kind"] == "slowdown" and o["cause"] == "slow"
    step(conn, 5)  # lasted 3 minutes (from first slow sample): no alert
    assert outages(conn)[0]["ended_at"] and alerts(conn) == []
    for i in range(10, 13):
        step(conn, i, https_ms=5000.0)
    step(conn, 30)
    assert len(alerts(conn)) == 1 and "slow" in alerts(conn)[0]["title"]


def test_two_slow_samples_not_enough(conn):
    step(conn, 0, dns_ms=900.0)
    step(conn, 1, dns_ms=900.0)
    step(conn, 2)
    assert outages(conn) == []


def test_retention(conn, monkeypatch):
    monkeypatch.setattr(config, "HEALTH_RETENTION_DAYS", 2)
    step(conn, 0)
    ih.run_health_check(conn, probes(), now=T0 + timedelta(days=3))
    assert conn.execute("SELECT COUNT(*) c FROM health_samples").fetchone()["c"] == 1


def test_upstreams_from_settings(conn):
    models.set_settings(conn, {"dns_upstream": "9.9.9.9, 8.8.8.8"})
    step(conn, 0)
    import json
    detail = json.loads(conn.execute("SELECT dns_detail FROM health_samples").fetchone()[0])
    assert [d["upstream"] for d in detail] == ["9.9.9.9", "8.8.8.8"]


def test_history_downsampling(conn):
    for i in range(300):
        step(conn, -i * 4, dns=i % 10 != 0, https=i % 10 != 0)  # 20h of 4-minute samples
    now = T0
    h = ih.history(conn, "24h", now=now)
    assert 0 < len(h["buckets"]) <= 144
    assert sum(b["samples"] for b in h["buckets"]) == 300
    b = h["buckets"][-1]
    assert {"dns_ms_avg", "dns_ms_min", "dns_ms_max", "availability_pct"} <= b.keys()
    assert any(x["availability_pct"] < 100 for x in h["buckets"])
    assert len(ih.history(conn, "7d", now=now)["buckets"]) <= 144


def test_probe_dns_and_gateway_helpers(monkeypatch):
    import struct

    txid, q = ih.build_dns_query()
    assert q[:2] == struct.pack(">H", txid)

    class FakeSock:
        def __init__(self, *a): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def settimeout(self, t): pass
        def sendto(self, d, addr): self.d = d
        def recvfrom(self, n): return self.d[:2] + b"\x81\x80" + b"\x00" * 8, ("x", 53)

    monkeypatch.setattr(ih.socket, "socket", FakeSock)
    ok, ms = ih.probe_dns_upstream("1.1.1.1")
    assert ok and ms is not None

    def refused(*a, **k):
        raise ConnectionRefusedError
    monkeypatch.setattr(ih.socket, "create_connection", refused)
    assert ih.probe_gateway("192.168.1.1")[0] is True

    def timeout(*a, **k):
        raise TimeoutError
    monkeypatch.setattr(ih.socket, "create_connection", timeout)
    assert ih.probe_gateway("192.168.1.1") == (False, None)


def test_a_dead_connection_is_reported_without_adding_up_every_timeout(monkeypatch):
    """Offline, three router ports, four DNS servers and the web test took 18 seconds in a row."""
    monkeypatch.setattr(ih, "PROBE_TIMEOUT", 0.3)
    monkeypatch.setattr(ih, "WEB_PROBE_LIMIT", 0.5)
    stuck = threading.Event()

    def no_answer(*_args, **_kwargs):
        time.sleep(0.3)
        raise TimeoutError

    def name_lookup_that_hangs(*_args, **_kwargs):
        stuck.wait(20)
        raise OSError

    monkeypatch.setattr(ih.socket, "create_connection", no_answer)
    monkeypatch.setattr(ih, "find_default_gateway", lambda: "192.168.1.1")
    monkeypatch.setattr(ih, "probe_dns_upstream", lambda _upstream: (time.sleep(0.3), (False, None))[1])
    monkeypatch.setattr(ih.urllib.request, "urlopen", name_lookup_that_hangs)
    try:
        started = time.monotonic()
        found = ih.default_probes()
        assert found["gateway"]() == {"ip": "192.168.1.1", "ok": False, "ms": None}
        servers = ["1.1.1.1", "9.9.9.9", "8.8.8.8", "8.8.4.4"]
        assert found["dns"](servers) == [{"upstream": u, "ok": False, "ms": None} for u in servers]
        assert found["https"]() == (False, None)
        assert time.monotonic() - started < 5  # one after another: 0.9 + 1.2 + 20 seconds
    finally:
        stuck.set()


def test_each_dns_server_keeps_its_own_answer(monkeypatch):
    """Asked at the same time, the slow one answers last but must not swap places."""
    answers = {"1.1.1.1": (0.2, True, 200.0), "9.9.9.9": (0.0, True, 5.0), "8.8.8.8": (0.1, False, None)}

    def probe(upstream):
        delay, ok, ms = answers[upstream]
        time.sleep(delay)
        return ok, ms

    monkeypatch.setattr(ih, "probe_dns_upstream", probe)
    assert ih.default_probes()["dns"](list(answers)) == [
        {"upstream": u, "ok": ok, "ms": ms} for u, (_delay, ok, ms) in answers.items()
    ]


def test_a_router_is_reported_alive_as_soon_as_one_port_answers(monkeypatch):
    slow = threading.Event()

    def connect(address, timeout):
        if address[1] == 443:
            raise ConnectionRefusedError
        slow.wait(20)
        raise TimeoutError

    monkeypatch.setattr(ih.socket, "create_connection", connect)
    try:
        started = time.monotonic()
        assert ih.probe_gateway("192.168.1.1")[0] is True
        assert time.monotonic() - started < ih.PROBE_TIMEOUT
    finally:
        slow.set()


def test_endpoints(client, auth_headers, db_path, monkeypatch):
    assert client.get("/internet-health/status").json()["status"] == "unknown"
    assert client.post("/internet-health/check").status_code in (401, 403)

    monkeypatch.setattr(ih, "default_probes", lambda: probes(gw=False, dns=False, https=False))
    r = client.post("/internet-health/check", headers=auth_headers)
    # The very first check: nothing ever worked, so this is no "brief hiccup".
    assert r.status_code == 200 and r.json()["status"] == "offline"
    assert "hasn't reached the internet yet" in r.json()["headline"] and r.json()["open_outage"] is None
    assert r.json()["never_online"] is True

    monkeypatch.setattr(ih, "default_probes", lambda: probes())
    client.post("/internet-health/check", headers=auth_headers)
    monkeypatch.setattr(ih, "default_probes", lambda: probes(gw=False, dns=False, https=False))
    client.post("/internet-health/check", headers=auth_headers)
    r = client.post("/internet-health/check", headers=auth_headers).json()
    assert r["status"] == "offline" and r["open_outage"]["cause"] == "gateway" and r["never_online"] is False
    assert "router" in r["headline"]

    monkeypatch.setattr(ih, "default_probes", lambda: probes())
    client.post("/internet-health/check", headers=auth_headers)
    s = client.get("/internet-health/status").json()
    assert s["status"] == "online" and s["dns"]["ok"] is True and s["open_outage"] is None

    (o,) = client.get("/internet-health/outages?limit=5").json()
    assert o["cause"] == "gateway" and "duration_seconds" in o and "was down for" in o["summary"]
    h = client.get("/internet-health/history?range=7d").json()
    assert h["range"] == "7d" and h["buckets"]
    assert client.get("/internet-health/history?range=1y").status_code == 422


def test_gap_in_samples_does_not_count_as_consecutive(conn):
    step(conn, -1)
    step(conn, 0, dns=False, https=False)
    step(conn, 600, dns=False, https=False)  # app was off for hours in between
    assert outages(conn) == []
    step(conn, 601, dns=False, https=False)
    assert len(outages(conn)) == 1


def test_probe_crash_or_no_upstreams_is_not_an_outage(conn):
    bad = probes()
    bad["dns"] = lambda ups: (_ for _ in ()).throw(RuntimeError("boom"))
    for i in range(3):
        ih.run_health_check(conn, bad, now=T0 + timedelta(minutes=i))
    assert outages(conn) == []
    assert ih.current_status(conn)["status"] == "online"


def test_one_failed_check_after_good_ones_is_a_hiccup(conn):
    step(conn, 0)
    step(conn, 1, dns=False, https=False)
    status = ih.current_status(conn)
    assert status["status"] == "degraded" and "brief hiccup" in status["headline"]


@pytest.mark.parametrize("router", [True, False])
def test_a_home_that_was_never_online_has_no_outage(conn, router):
    for minute in range(3):
        step(conn, minute, gw=router, dns=False, https=False)
        status = ih.current_status(conn)
        assert status["status"] == "offline" and status["never_online"] is True
        assert status["headline"].startswith("This computer hasn't reached the internet yet.")
    step(conn, 3)
    assert ih.current_status(conn)["status"] == "online"
    # Connecting for the first time is good news, not the end of an outage.
    assert outages(conn) == [] and alerts(conn) == []
    # From now on a loss is a loss.
    for minute in (4, 5):
        step(conn, minute, dns=False, https=False)
    status = ih.current_status(conn)
    assert len(outages(conn)) == 1 and status["never_online"] is False
    assert status["headline"].startswith("Your internet is down.")


def test_a_long_outage_does_not_turn_into_a_new_home(conn):
    """The last good check is deleted after a while; the outage remembers it."""
    step(conn, 0)
    for minute in (1, 2):
        step(conn, minute, dns=False, https=False)
    conn.execute("DELETE FROM health_samples WHERE dns_ok = 1")
    step(conn, 3, dns=False, https=False)
    assert ih.current_status(conn)["never_online"] is False
    conn.execute("UPDATE health_outages SET ended_at = started_at")
    assert ih.current_status(conn)["never_online"] is False


def test_a_new_install_whose_lookups_fail_but_web_works_is_not_called_offline(conn):
    step(conn, 0, dns=False, https=True)
    assert ih.current_status(conn)["status"] == "degraded"
