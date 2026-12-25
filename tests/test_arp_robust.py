from __future__ import annotations

import ipaddress
import subprocess

from backend.discovery import arp_scanner as a

ADDR = (
    "2: docker0    inet 172.17.0.1/16 scope global docker0\n"
    "3: eth0    inet 192.168.1.42/24 brd 192.168.1.255 scope global eth0\n"
)


def _runner(mapping):
    def run(cmd, **kw):
        key = " ".join(cmd)
        for needle, out in mapping.items():
            if needle in key:
                return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

    return run


def test_prefers_default_route_source(monkeypatch):
    route = "1.1.1.1 via 172.17.0.254 dev docker0 src 172.17.0.1 uid 0\n"
    monkeypatch.setattr(a.subprocess, "run", _runner({"route get": route, "addr show": ADDR}))
    assert a.detect_local_subnet() == "172.17.0.0/16"


def test_route_source_matches_eth0(monkeypatch):
    route = "1.1.1.1 via 192.168.1.1 dev eth0 src 192.168.1.42 uid 0\n"
    monkeypatch.setattr(a.subprocess, "run", _runner({"route get": route, "addr show": ADDR}))
    assert a.detect_local_subnet() == "192.168.1.0/24"


def test_excludes_virtual_interfaces_without_route(monkeypatch):
    monkeypatch.setattr(a.subprocess, "run", _runner({"addr show": ADDR}))
    assert a.detect_local_subnet() == "192.168.1.0/24"


def test_raw_scan_catches_any_exception(monkeypatch):
    import scapy.sendrecv as sr

    def boom(*args, **kw):
        raise RuntimeError("weird scapy failure")

    monkeypatch.setattr(sr, "srp", boom)
    assert a._raw_arp_scan(ipaddress.ip_network("192.168.1.0/29"), 0.1) == []


def test_srp_uses_retry_and_iface(monkeypatch):
    import scapy.sendrecv as sr

    seen = {}

    def fake(packet, **kw):
        seen.update(kw)
        return [], []

    monkeypatch.setattr(sr, "srp", fake)
    a._raw_arp_scan(ipaddress.ip_network("192.168.1.0/29"), 0.1, iface="eth0")
    assert seen["retry"] == 2 and seen["iface"] == "eth0"


def test_sweep_capped(monkeypatch):
    probed = []
    monkeypatch.setattr(a, "_probe_host", probed.append)
    monkeypatch.setattr(a, "neighbor_scan", lambda: [])
    monkeypatch.setattr(a.time, "sleep", lambda *_: None)
    a._active_neighbor_scan(ipaddress.ip_network("10.0.0.0/20"), 0.1)
    assert len(probed) == a.MAX_SWEEP_ADDRESSES
