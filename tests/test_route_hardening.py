"""API input validation, friendly errors, setup lock, health, and mDNS advertisement."""
from __future__ import annotations

import asyncio
import threading
import time

import pytest

import backend.main as main
from backend import config, security, services
from backend.db import models
from backend.dns.blocklists import UpdateResult


# --- DNS upstream defaults keep the failover list -------------------------


def test_settings_default_upstream_keeps_every_failover_server(client, monkeypatch):
    monkeypatch.setattr(config, "DNS_UPSTREAMS", ["127.0.0.2", "127.0.0.3"])
    assert client.get("/settings").json()["dns_upstream"] == "127.0.0.2,127.0.0.3"


def test_saving_settings_round_trip_preserves_both_upstreams(client, auth_headers, monkeypatch):
    monkeypatch.setattr(config, "DNS_UPSTREAMS", ["127.0.0.2", "127.0.0.3"])
    current = client.get("/settings").json()
    response = client.patch(
        "/settings",
        json={"household_name": current["household_name"], "dns_upstream": current["dns_upstream"]},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["dns_upstream"] == "127.0.0.2,127.0.0.3"


def test_first_run_setup_defaults_to_every_failover_server(client, monkeypatch):
    monkeypatch.setattr(config, "DNS_UPSTREAMS", ["127.0.0.2", "127.0.0.3"])
    response = client.post("/setup", json={"household_name": "Doubin Home"})
    assert response.status_code == 200
    assert response.json()["settings"]["dns_upstream"] == "127.0.0.2,127.0.0.3"


# --- settings validation ---------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        {"household_name": "   "},
        {"digest_email": "nope"},
        {"digest_email": "a b@example.com"},
        {"dns_upstream": "not an ip;;"},
        {"dns_upstream": " , "},
        {"custom_dns_records": "not json {"},
        {"custom_dns_records": "[1, 2]"},
        {"household_timezone": "Mars/Base"},
        {"household_timezone": ""},
        {"household_timezone": "   "},
        {"household_timezone": "../../etc/passwd"},
        {"household_timezone": "/usr/share/zoneinfo/UTC"},
        {"household_timezone": "america/los_angeles\n"},
        {"household_timezone": "America/Los_Angeles\x00"},
        {"household_timezone": "America/Los_Angeles\u2028X"},
        {"household_timezone": "localtime"},
        {"household_timezone": "A" * 65},
        {"household_timezone": 7},
        {"wake_time": ""},
        {"wake_time": "24:00"},
        {"wake_time": "07:60"},
        {"wake_time": "+7:00"},
        {"wake_time": "07:00:00"},
        {"wake_time": "\u0660\u0667:\u0660\u0660"},
        {"wake_time": "25:00"},
        {"wake_time": "7am"},
        {"wake_time": "7:00"},
    ],
)
def test_invalid_settings_are_rejected(client, auth_headers, payload):
    assert client.patch("/settings", json=payload, headers=auth_headers).status_code == 422


def test_household_clock_settings_default_then_save(client, auth_headers, patched_db):
    from backend import family

    first = client.get("/settings").json()
    assert first["household_timezone"] == "" and first["wake_time"] == "07:00"
    assert client.patch("/settings", json={"wake_time": "06:30"}).status_code == 401
    response = client.patch(
        "/settings",
        json={"household_timezone": " America/Los_Angeles ", "wake_time": "06:30"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["household_timezone"] == "America/Los_Angeles" and body["wake_time"] == "06:30"
    with models.get_conn(patched_db) as conn:
        # The same keys the pause and bedtime code read.
        assert models.get_setting(conn, "household_timezone") == "America/Los_Angeles"
        assert family.wake_time(conn).isoformat(timespec="minutes") == "06:30"


def test_unknown_timezone_is_refused_with_a_plain_message_and_nothing_is_saved(client, auth_headers, patched_db):
    response = client.patch(
        "/settings",
        json={"household_timezone": "Mars/Base", "household_name": "Should not save"},
        headers=auth_headers,
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail[0]["loc"][-1] == "household_timezone"
    assert "Pick a timezone from the list." in detail[0]["msg"]
    with models.get_conn(patched_db) as conn:
        assert models.get_setting(conn, "household_timezone") is None
        assert models.get_setting(conn, "household_name") != "Should not save"


def test_every_saved_timezone_is_one_zoneinfo_can_load(client, auth_headers):
    from zoneinfo import ZoneInfo

    for name in ("America/Phoenix", "Pacific/Honolulu", "Europe/Madrid", "UTC"):
        response = client.patch("/settings", json={"household_timezone": name}, headers=auth_headers)
        assert response.status_code == 200, name
        assert ZoneInfo(response.json()["household_timezone"]).key == name


def test_household_clock_drives_the_weekly_email_schedule(client, auth_headers):
    client.patch("/settings", json={"household_timezone": "Pacific/Honolulu"}, headers=auth_headers)
    assert client.get("/settings/digest-schedule").json()["timezone"] == "Pacific/Honolulu"


def test_summary_address_is_the_one_the_mail_settings_use(client, auth_headers):
    """An address saved earlier through the mail settings must not shadow the one in Settings."""
    client.put("/settings/email", json={"to": "old@example.com"}, headers=auth_headers)
    client.patch("/settings", json={"digest_email": "family@example.com"}, headers=auth_headers)
    assert client.get("/settings/email").json()["to"] == "family@example.com"


def test_valid_settings_are_normalized(client, auth_headers):
    response = client.patch(
        "/settings",
        json={
            "household_name": "  Doubin Home  ",
            "digest_email": " parent@example.com ",
            "dns_upstream": "1.1.1.1, 9.9.9.9",
            "custom_dns_records": '{"nas.home": "192.168.1.10"}',
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["household_name"] == "Doubin Home"
    assert body["digest_email"] == "parent@example.com"
    assert body["dns_upstream"] == "1.1.1.1,9.9.9.9"


def test_blank_digest_email_is_allowed(client, auth_headers):
    response = client.patch("/settings", json={"digest_email": ""}, headers=auth_headers)
    assert response.status_code == 200


# --- other input validation ------------------------------------------------


def test_traffic_observe_rejects_non_ip_addresses(client, auth_headers):
    response = client.post(
        "/traffic/observe",
        json={"source_ip": "nope", "destination_ip": "also nope"},
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.parametrize("bad_time", ["25:99", "24:00", "7pm"])
def test_policy_rejects_impossible_times(client, auth_headers, patched_db, bad_time):
    with models.get_conn(patched_db) as conn:
        device_id = models.upsert_device(conn, "AA:BB:CC:00:11:22", "192.168.1.40", None, None)
    response = client.put(
        f"/devices/{device_id}/policy",
        json={"internet_enabled": True, "block_start": bad_time, "block_end": "07:00"},
        headers=auth_headers,
    )
    assert response.status_code == 422


def test_policy_accepts_overnight_window(client, auth_headers, patched_db):
    with models.get_conn(patched_db) as conn:
        device_id = models.upsert_device(conn, "AA:BB:CC:00:11:23", "192.168.1.41", None, None)
    response = client.put(
        f"/devices/{device_id}/policy",
        json={"internet_enabled": True, "block_start": "21:00", "block_end": "07:00"},
        headers=auth_headers,
    )
    assert response.status_code == 200


@pytest.mark.parametrize(
    "url",
    [
        "/threat-intel/cisa-kev?limit=0",
        "/threat-intel/cisa-kev?limit=501",
        "/traffic/summary?hours=0",
        "/traffic?limit=-1",
    ],
)
def test_query_bounds(client, url):
    assert client.get(url).status_code == 422


def test_catalog_search_treats_wildcards_literally(patched_db):
    from backend.monitor.cisa_kev import search_catalog

    with models.get_conn(patched_db) as conn:
        conn.execute(
            """INSERT INTO cisa_kev
               (cve_id, vendor_project, product, vulnerability_name, date_added, updated_at)
               VALUES ('CVE-2000-0001', 'Acme', 'Router', 'Example', '2024-01-01', '2024-01-01')"""
        )
        assert search_catalog(conn, query="%") == []
        assert search_catalog(conn, query="_") == []
        assert [row["cve_id"] for row in search_catalog(conn, query="acme")] == ["CVE-2000-0001"]


# --- friendly update errors -------------------------------------------------


def test_blocklist_update_returns_structured_summary(client, auth_headers, patched_blocklists, monkeypatch):
    results = [
        UpdateResult("https://good.example/list", 10, "ok"),
        UpdateResult(
            "https://bad.example/list", 0, "error",
            error="<urlopen error 502>", friendly_error="Couldn't reach bad.example.",
        ),
    ]
    monkeypatch.setattr(patched_blocklists, "update", lambda: results)
    response = client.post("/blocklists/update", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["message"]
    bad = body["sources"][1]
    assert bad["error_friendly"] == "Couldn't reach bad.example."
    assert bad["error_detail"] == "<urlopen error 502>"
    # Fields older dashboard builds read.
    assert bad["source"] == "https://bad.example/list"
    assert bad["status"] == "error"
    assert bad["error"] == "Couldn't reach bad.example."
    assert "domain_count" in body


def test_cisa_update_failure_is_friendly(client, auth_headers, monkeypatch):
    def boom(conn):
        raise OSError("<urlopen error Tunnel connection failed: 502 Bad Gateway>")

    monkeypatch.setattr("backend.api.threat_intel_routes.update_catalog", boom)
    response = client.post("/threat-intel/cisa-kev/update", headers=auth_headers)
    assert response.status_code == 502
    body = response.json()
    assert body["detail"].startswith("Couldn't reach cisa.gov")
    assert "urlopen" not in body["detail"]
    assert body["error_detail"] == "OSError"
    assert "Tunnel connection failed" not in response.text


# --- /setup lock -----------------------------------------------------------


def test_setup_can_only_be_rerun_with_a_token(client, auth_headers):
    assert client.post("/setup", json={"household_name": "First"}).status_code == 200
    assert client.post("/setup", json={"household_name": "Intruder"}).status_code == 401
    assert client.get("/settings").json()["household_name"] == "First"
    rerun = client.post("/setup", json={"household_name": "Renamed"}, headers=auth_headers)
    assert rerun.status_code == 200
    assert rerun.json()["settings"]["household_name"] == "Renamed"


# --- /health ---------------------------------------------------------------


class _Proxy:
    def __init__(self, failure):
        self.failure = failure


def test_health_reports_degraded_when_dns_listener_died(client, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(services, "dns_proxy", _Proxy("DNS couldn't start on port 53: Permission denied"))
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["dns"]["listening"] is False
    assert any("Permission denied" in warning for warning in body["warnings"])


def test_health_reports_listening_dns(client, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(services, "dns_proxy", _Proxy(None))
    body = client.get("/health").json()
    assert body["dns"]["listening"] is True
    assert not any("couldn't start" in warning for warning in body["warnings"])


def test_health_upstream_lists_every_failover_server(client, monkeypatch):
    monkeypatch.setattr(config, "DNS_UPSTREAMS", ["127.0.0.2", "127.0.0.3"])
    assert client.get("/health").json()["dns"]["upstream"] == "127.0.0.2,127.0.0.3"


# --- mDNS advertisement ----------------------------------------------------


class FakeZeroconf:
    instances: list["FakeZeroconf"] = []
    fail_register = False

    def __init__(self):
        self.registered = []
        self.unregistered = []
        self.closed = False
        FakeZeroconf.instances.append(self)

    def register_service(self, info, allow_name_change=False):
        if FakeZeroconf.fail_register:
            raise OSError("multicast unavailable")
        self.registered.append((info, allow_name_change))

    def unregister_service(self, info):
        self.unregistered.append(info)

    def close(self):
        self.closed = True


class FakeServiceInfo:
    def __init__(self, type_, name, addresses, port, properties, server):
        self.type = type_
        self.name = name
        self.addresses = addresses
        self.port = port
        self.properties = properties
        self.server = server


@pytest.fixture
def fake_zeroconf(monkeypatch):
    FakeZeroconf.instances = []
    FakeZeroconf.fail_register = False
    monkeypatch.setattr("zeroconf.Zeroconf", FakeZeroconf)
    monkeypatch.setattr("zeroconf.ServiceInfo", FakeServiceInfo)
    monkeypatch.setattr(main, "_lan_ipv4", lambda: "192.168.1.20")
    monkeypatch.setattr(main.socket, "gethostname", lambda: "old-laptop.lan")
    monkeypatch.setattr(config, "API_PORT", 8000)
    return FakeZeroconf


def test_mdns_advertises_homeradar_http_service(fake_zeroconf):
    zeroconf, info = main._start_mdns_advertisement()
    assert info.type == "_http._tcp.local."
    assert info.name == "HomeRadar on old-laptop._http._tcp.local."
    assert "homeradar" in info.name.lower()
    assert info.port == 8000
    assert info.addresses == [bytes([192, 168, 1, 20])]
    assert zeroconf.registered and zeroconf.registered[0][1] is True

    main._stop_mdns_advertisement((zeroconf, info))
    assert zeroconf.unregistered == [info]
    assert zeroconf.closed


def test_mdns_failure_never_breaks_startup(fake_zeroconf):
    fake_zeroconf.fail_register = True
    assert main._start_mdns_advertisement() is None
    assert fake_zeroconf.instances[-1].closed


def test_mdns_skipped_without_lan_address(fake_zeroconf, monkeypatch):
    monkeypatch.setattr(main, "_lan_ipv4", lambda: None)
    assert main._start_mdns_advertisement() is None
    assert fake_zeroconf.instances == []


def test_lifespan_advertises_and_withdraws_mdns(monkeypatch, patched_db):
    async def _noop():
        return

    for loop in ("_discovery_loop", "_trust_loop", "_blocklist_loop", "_maintenance_loop"):
        monkeypatch.setattr(main, loop, _noop)
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    monkeypatch.setattr(config, "TRAFFIC_MONITOR_ENABLED", False)
    monkeypatch.setattr(config, "MDNS_ADVERTISE", True)
    calls = []
    monkeypatch.setattr(main, "_start_mdns_advertisement", lambda: calls.append("start") or ("zc", "info"))
    monkeypatch.setattr(main, "_stop_mdns_advertisement", lambda ad: calls.append(("stop", ad)))

    monkeypatch.setattr(main, "_lan_ipv4", lambda: "192.168.1.20")

    async def run():
        async with main.lifespan(main.app):
            # In the background: the dashboard does not wait for the announcement.
            for _ in range(500):
                if calls:
                    break
                await asyncio.sleep(0.01)
            assert calls == ["start"]

    asyncio.run(run())
    assert calls == ["start", ("stop", ("zc", "info"))]


def test_mdns_follows_the_network(monkeypatch):
    """The router starts later than the appliance after a power cut, then hands out a new address."""
    addresses = iter([None, "192.168.1.20", "192.168.1.20", None, "192.168.1.31"])
    calls, finished = [], asyncio.Event()

    def lan_ipv4():
        try:
            return next(addresses)
        except StopIteration:
            finished.set()
            return None

    monkeypatch.setattr(main, "MDNS_CHECK_SECONDS", 0)
    monkeypatch.setattr(main, "_lan_ipv4", lan_ipv4)
    monkeypatch.setattr(
        main, "_start_mdns_advertisement", lambda: calls.append("start") or f"ad {calls.count('start')}"
    )
    monkeypatch.setattr(main, "_stop_mdns_advertisement", lambda ad: calls.append(f"stop {ad}"))

    async def run():
        task = asyncio.create_task(main._mdns_loop())
        while not finished.is_set():
            await asyncio.sleep(0.001)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(asyncio.wait_for(run(), 10))
    assert calls == ["start", "stop ad 1", "start", "stop ad 2"]


def test_stopping_while_mdns_is_being_announced_still_withdraws_it(monkeypatch):
    announcing, calls = threading.Event(), []

    def start():
        announcing.set()
        time.sleep(0.2)
        return "ad"

    monkeypatch.setattr(main, "_lan_ipv4", lambda: "192.168.1.20")
    monkeypatch.setattr(main, "_start_mdns_advertisement", start)
    monkeypatch.setattr(main, "_stop_mdns_advertisement", calls.append)

    async def run():
        task = asyncio.create_task(main._mdns_loop())
        await asyncio.to_thread(announcing.wait, 5)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(asyncio.wait_for(run(), 10))
    assert calls == ["ad"]


def test_a_dead_name_service_never_holds_a_request(monkeypatch):
    """With the router's DNS down, resolving our own name takes ten seconds and more."""
    router_answers, asked = threading.Event(), []

    def slow_lookup(name, port):
        asked.append(name)
        router_answers.wait(20)
        return [(None, None, None, "", ("100.64.0.77", 0))]

    monkeypatch.setattr(security.socket, "getaddrinfo", slow_lookup)
    monkeypatch.setattr(security, "_name_lookup", None)
    monkeypatch.setattr(security, "_named_addresses", set())
    monkeypatch.setattr(security, "_host_cache", None)
    started = time.monotonic()
    assert security.host_allowed("localhost:8000")
    assert not security.host_allowed("100.64.0.77")
    monkeypatch.setattr(security, "_host_cache", None)  # what happens a minute later
    assert security.host_allowed("192.168.1.5")
    assert time.monotonic() - started < 5
    assert len(asked) == 1  # and lookups do not pile up
    # Once the router answers again, the address it gives this computer works.
    router_answers.set()
    security._name_lookup.join(5)
    assert security.host_allowed("100.64.0.77")


def test_lan_address_without_a_network_is_none(monkeypatch):
    class Unreachable:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def connect(self, _address):
            raise OSError(101, "Network is unreachable")

    monkeypatch.setattr(main.socket, "socket", lambda *_a: Unreachable())
    assert main._lan_ipv4() is None


def test_lifespan_skips_mdns_when_disabled(monkeypatch, patched_db):
    async def _noop():
        return

    for loop in ("_discovery_loop", "_trust_loop", "_blocklist_loop", "_maintenance_loop"):
        monkeypatch.setattr(main, loop, _noop)
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    monkeypatch.setattr(config, "TRAFFIC_MONITOR_ENABLED", False)
    monkeypatch.setattr(main, "_start_mdns_advertisement", lambda: pytest.fail("should not advertise"))

    async def run():
        async with main.lifespan(main.app):
            pass

    asyncio.run(run())
