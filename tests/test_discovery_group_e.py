"""Group E: merge priority, naming, first-scan summary, randomized MACs, gentle scans."""
from __future__ import annotations

import ipaddress
import threading

import pytest

from backend.db import models
from backend.discovery import device_fingerprint, naming, scan_runner
from backend.discovery.neighbor_scanner import parse_neighbor_output
from backend.discovery.scan_runner import merge_discovery_results, run_discovery_scan


@pytest.fixture(autouse=True)
def _no_subnet_filter(monkeypatch):
    monkeypatch.setattr(scan_runner, "_lan_networks", lambda: [])


# ---- merge priority / subnet filtering -------------------------------------------------

def test_arp_ip_beats_stale_neighbor_cache_ip():
    hosts = merge_discovery_results(
        [{"ip": "192.168.1.50", "mac": "aa:bb:cc:00:00:01", "source": "arp"}],
        [{"ip": "192.168.1.10", "mac": "AA:BB:CC:00:00:01", "source": "neighbor_cache", "state": "STALE"}],
        {}, {},
    )
    assert hosts[0]["ip"] == "192.168.1.50"
    assert hosts[0]["ips"] == ["192.168.1.10", "192.168.1.50"]


def test_reachable_neighbor_beats_stale_neighbor():
    hosts = merge_discovery_results(
        [],
        [
            {"ip": "192.168.1.10", "mac": "AA:BB:CC:00:00:02", "state": "STALE"},
            {"ip": "192.168.1.11", "mac": "AA:BB:CC:00:00:02", "state": "REACHABLE"},
        ],
        {}, {},
    )
    assert hosts[0]["ip"] == "192.168.1.11"


def test_mdns_attaches_via_any_known_ip():
    hosts = merge_discovery_results(
        [{"ip": "192.168.1.50", "mac": "AA:BB:CC:00:00:03", "source": "arp"}],
        [{"ip": "192.168.1.10", "mac": "AA:BB:CC:00:00:03"}],
        {"192.168.1.10": {"mdns_services": ["_ipp._tcp.local."]}},
        {},
    )
    assert hosts[0]["observation"]["mdns_services"] == ["_ipp._tcp.local."]


def test_hosts_outside_lan_subnet_are_dropped():
    net = [ipaddress.ip_network("192.168.1.0/24")]
    hosts = merge_discovery_results(
        [],
        [
            {"ip": "172.17.0.2", "mac": "02:42:AC:11:00:02"},
            {"ip": "192.168.1.9", "mac": "AA:BB:CC:00:00:04"},
        ],
        {}, {}, networks=net,
    )
    assert [h["ip"] for h in hosts] == ["192.168.1.9"]


def test_neighbor_parser_skips_virtual_interfaces_failed_and_keeps_fresh_line():
    out = (
        "172.17.0.2 dev docker0 lladdr 02:42:ac:11:00:02 REACHABLE\n"
        "192.168.1.3 dev eth0 FAILED\n"
        "192.168.1.10 dev eth0 lladdr aa:bb:cc:00:00:05 STALE\n"
        "192.168.1.11 dev eth0 lladdr aa:bb:cc:00:00:05 REACHABLE\n"
    )
    parsed = parse_neighbor_output(out)
    assert len(parsed) == 1 and parsed[0]["ip"] == "192.168.1.11"


# ---- naming -----------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [None, "", "localhost", "_gateway", "192-168-1-23.lan", "192.168.1.5", "5.1.168.192.in-addr.arpa"])
def test_junk_hostnames(raw):
    assert naming.is_junk_hostname(raw)


def test_clean_name_and_priority():
    assert naming.clean_name("Jonas-iPhone.local.") == "Jonas iPhone"
    assert naming.clean_name("Living Room TV-0123456789abcdef0123456789abcdef") == "Living Room TV"
    obs = {"properties": {"fn": "Living Room TV"}, "server_name": "chromecast-abc", "friendly_name": "Basement"}
    assert naming.best_friendly_name(obs, "host") == ("Living Room TV", "cast")
    assert naming.best_friendly_name({"server_name": "Jonas-iPhone"}, "x1")[1] == "mdns_host"
    assert naming.best_friendly_name({}, "printer-hp") == ("printer hp", "hostname")
    assert naming.best_friendly_name({}, None) == (None, None)


# ---- fingerprint: randomized MAC, accumulation, light pass ------------------------------

def _patch_fp(monkeypatch, ports):
    calls = []
    monkeypatch.setattr(device_fingerprint, "lookup_hostname", lambda ip: None)
    monkeypatch.setattr(device_fingerprint, "scan_ports", lambda ip: calls.append(ip) or list(ports))
    return calls


def test_randomized_mac_has_no_vendor_and_flag(monkeypatch):
    _patch_fp(monkeypatch, [])
    info = device_fingerprint.fingerprint_device("192.168.1.5", "02:11:22:33:44:55", {})
    assert info["vendor"] is None
    assert info["mac_randomized"] is True
    assert info["fingerprint"]["randomized_mac"] is True


def test_light_pass_skips_port_scan_and_keeps_prior_evidence(monkeypatch):
    calls = _patch_fp(monkeypatch, [9999])
    obs = {"full_scan": False, "prior": {"open_ports": [9100], "hostname": "hp", "services": ["_ipp._tcp.local."]}}
    info = device_fingerprint.fingerprint_device("192.168.1.5", "AA:BB:CC:00:00:06", obs)
    assert calls == []
    assert info["open_ports"] == [9100]
    assert "_ipp._tcp.local." in info["services"]


def test_sleeping_device_keeps_prior_ports_on_full_scan(monkeypatch):
    _patch_fp(monkeypatch, [])
    info = device_fingerprint.fingerprint_device(
        "192.168.1.5", "AA:BB:CC:00:00:07", {"prior": {"open_ports": [631]}}
    )
    assert info["open_ports"] == [631]


def test_type_does_not_flap_on_weaker_evidence():
    prior = {"device_type": "media_server", "confidence": 0.8}
    weaker = {"device_type": "computer", "confidence": 0.75, "evidence": [], "scores": {}}
    kept = device_fingerprint._stable_classification(prior, weaker)
    assert kept["device_type"] == "media_server" and kept["confidence"] == 0.8


def test_rdns_timeout_returns_none(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(device_fingerprint, "_reverse_lookup", lambda ip: release.wait(5) or "late")
    monkeypatch.setattr(device_fingerprint, "RDNS_TIMEOUT_SECONDS", 0.05)
    try:
        assert device_fingerprint.lookup_hostname("192.168.1.9") is None
    finally:
        release.set()


# ---- scan runner: first-run summary, randomized alert, concurrency, savepoints ----------

def _fp(vendor="V", rand=False, dtype="router", name=None):
    def fake(ip, mac, observation):
        return {
            "ip": ip, "mac": mac.upper(), "vendor": vendor, "hostname": None, "model": None,
            "friendly_name": name, "name_source": "cast" if name else None,
            "mac_randomized": rand, "brand": None, "product_family": None,
            "open_ports": [], "services": [], "discovery_sources": ["arp"],
            "device_type": dtype, "confidence": 0.5, "full_scan": True,
            "fingerprint": {"evidence": [], "scores": {}},
        }
    return fake


def _patch(monkeypatch, arp, fingerprint):
    monkeypatch.setattr(scan_runner, "arp_scan", lambda **kw: arp)
    monkeypatch.setattr(scan_runner, "neighbor_scan", lambda: [])
    monkeypatch.setattr(scan_runner, "mdns_discover", lambda: {})
    monkeypatch.setattr(scan_runner, "ssdp_discover", lambda: {})
    monkeypatch.setattr(scan_runner, "fingerprint_device", fingerprint)


def test_first_scan_emits_one_summary_then_alerts_per_new_device(monkeypatch, patched_db, db_path):
    arp = [{"ip": f"192.168.1.{i}", "mac": f"AA:BB:CC:00:01:{i:02X}", "source": "arp"} for i in range(10, 15)]
    _patch(monkeypatch, arp, _fp())
    with models.get_conn(db_path) as conn:
        run_discovery_scan(conn)
        alerts = models.list_alerts(conn)
    assert len(alerts) == 1
    assert alerts[0]["title"] == "Home Radar found 5 devices on your network"
    assert alerts[0]["severity"] == "info"

    arp.append({"ip": "192.168.1.99", "mac": "AA:BB:CC:00:01:99", "source": "arp"})
    with models.get_conn(db_path) as conn:
        run_discovery_scan(conn)
        alerts = models.list_alerts(conn)
    assert sum(a["title"] == "New device connected" for a in alerts) == 1


def test_randomized_device_alert_is_info_and_never_uses_magic_label(monkeypatch, patched_db, db_path):
    _patch(monkeypatch, [{"ip": "192.168.1.20", "mac": "02:11:22:33:44:55", "source": "arp"}],
           _fp(vendor=None, rand=True, dtype="phone"))
    with models.get_conn(db_path) as conn:
        run_discovery_scan(conn)
        alert = models.list_alerts(conn)[0]
        device = models.list_devices(conn)[0]
    assert alert["severity"] == "info"
    assert "Private / randomized MAC" not in alert["description"]
    assert "Phone (private address)" in alert["description"]
    assert device["mac_randomized"] == 1 and device["vendor"] is None


@pytest.mark.parametrize("dtype,vendor,rand,label,looks_like", [
    ("iot_device", "Espressif", False, "Espressif smart device", "looks like a smart device"),
    ("smart_tv", "Samsung", False, "Samsung TV", "looks like a TV"),
    ("nas", "Synology", False, "Synology NAS", "looks like a NAS"),
    ("access_point", None, True, "Access point (private address)", "looks like an access point"),
    ("smart_tv", None, True, "TV (private address)", "looks like a TV"),
    ("phone", None, False, "Phone (private address)", "looks like a phone"),
    ("iot_camera", None, False, "Camera (private address)", "looks like a camera"),
    ("new_kind", None, True, "Device (private address)", "looks like a new kind"),
])
def test_alert_calls_the_device_what_every_page_calls_it(
    monkeypatch, patched_db, db_path, dtype, vendor, rand, label, looks_like
):
    mac = "02:11:22:33:44:55" if rand else "AA:BB:CC:00:05:01"
    _patch(monkeypatch, [{"ip": "192.168.1.20", "mac": mac, "source": "arp"}],
           _fp(vendor=vendor, rand=rand, dtype=dtype))
    with models.get_conn(db_path) as conn:
        run_discovery_scan(conn)
        description = models.list_alerts(conn)[0]["description"]
    assert description.startswith(f"{label} joined the network at ")
    assert f" and {looks_like} (" in description


def test_friendly_name_persisted_and_legacy_vendor_cleaned(monkeypatch, patched_db, db_path):
    with models.get_conn(db_path) as conn:
        models.upsert_device(conn, "02:AA:AA:AA:AA:AA", "192.168.1.30", None, "Private / randomized MAC")
    _patch(monkeypatch, [{"ip": "192.168.1.31", "mac": "AA:BB:CC:00:02:01", "source": "arp"}],
           _fp(name="Living Room TV", dtype="smart_tv"))
    with models.get_conn(db_path) as conn:
        run_discovery_scan(conn)
        devices = {d["mac"]: d for d in models.list_devices(conn)}
    assert devices["AA:BB:CC:00:02:01"]["friendly_name"] == "Living Room TV"
    assert devices["02:AA:AA:AA:AA:AA"]["vendor"] is None
    assert devices["02:AA:AA:AA:AA:AA"]["mac_randomized"] == 1


def test_one_device_failure_does_not_lose_the_others(monkeypatch, patched_db, db_path):
    arp = [{"ip": f"192.168.1.{i}", "mac": f"AA:BB:CC:00:03:{i:02X}", "source": "arp"} for i in (40, 41, 42)]
    _patch(monkeypatch, arp, _fp())
    real = models.upsert_device

    def flaky(conn, *args, **kwargs):
        if kwargs.get("mac") == "AA:BB:CC:00:03:29":
            raise RuntimeError("boom")
        return real(conn, *args, **kwargs)

    monkeypatch.setattr(models, "upsert_device", flaky)
    with models.get_conn(db_path) as conn:
        run_discovery_scan(conn)
        assert len(models.list_devices(conn)) == 2


def test_concurrent_scans_create_a_single_alert(monkeypatch, patched_db, db_path):
    _patch(monkeypatch, [{"ip": "192.168.1.60", "mac": "AA:BB:CC:00:04:01", "source": "arp"}], _fp())

    def worker():
        with models.get_conn(db_path) as conn:
            run_discovery_scan(conn)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with models.get_conn(db_path) as conn:
        alerts = [a for a in models.list_alerts(conn) if a["title"] == "New device connected"]
        assert len(alerts) == 1


def test_known_device_skips_full_fingerprint_until_interval(monkeypatch, patched_db, db_path):
    seen = []

    def fake(ip, mac, observation):
        seen.append(observation.get("full_scan"))
        return _fp()(ip, mac, observation) | {"full_scan": observation.get("full_scan")}

    _patch(monkeypatch, [{"ip": "192.168.1.70", "mac": "AA:BB:CC:00:05:01", "source": "arp"}], fake)
    for _ in range(3):
        with models.get_conn(db_path) as conn:
            run_discovery_scan(conn)
    assert seen == [True, False, False]


def test_weaker_name_source_does_not_overwrite_better_stored_name(monkeypatch, patched_db, db_path):
    arp = [{"ip": "192.168.1.80", "mac": "AA:BB:CC:00:06:01", "source": "arp"}]
    _patch(monkeypatch, arp, _fp(name="Living Room TV", dtype="smart_tv"))
    with models.get_conn(db_path) as conn:
        run_discovery_scan(conn)

    def weaker(ip, mac, observation):
        return _fp(name="chromecast abc", dtype="smart_tv")(ip, mac, observation) | {"name_source": "hostname"}

    monkeypatch.setattr(scan_runner, "fingerprint_device", weaker)
    with models.get_conn(db_path) as conn:
        run_discovery_scan(conn)
        device = models.list_devices(conn)[0]
    assert device["friendly_name"] == "Living Room TV" and device["name_source"] == "cast"


@pytest.mark.parametrize("every", [1, 3])
def test_sweep_cadence_every_nth_scan(monkeypatch, patched_db, db_path, every):
    monkeypatch.setattr(scan_runner.config, "FULL_SWEEP_EVERY_N_SCANS", every)
    monkeypatch.setattr(scan_runner, "_scan_counter", 0)
    sweeps = []
    monkeypatch.setattr(
        scan_runner, "_discover_hosts", lambda *, full_sweep=True: sweeps.append(full_sweep) or []
    )
    with models.get_conn(db_path) as conn:
        models.upsert_device(conn, "AA:BB:CC:00:07:01", "192.168.1.90", None, None)
        for _ in range(4):
            run_discovery_scan(conn)
    assert sweeps == ([True] * 4 if every == 1 else [True, False, False, True])


def test_needs_full_fingerprint_new_device_even_without_port_scan(monkeypatch):
    from datetime import datetime, timezone

    monkeypatch.setattr(scan_runner.config, "PORT_SCAN_ENABLED", False)
    assert scan_runner._needs_full_fingerprint(None, {"ip": "192.168.1.5"}, datetime.now(timezone.utc))
