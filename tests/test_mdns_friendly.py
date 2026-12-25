from __future__ import annotations

import sys
import types

from backend.discovery import mdns_scanner as m


class _Info:
    def __init__(self, addresses, properties, server=None):
        self._a = addresses
        self.properties = properties
        self.server = server

    def parsed_scoped_addresses(self):
        return self._a


def _fake_module(service_map, info_map):
    class Z:
        def get_service_info(self, st, name, timeout=750):
            return info_map.get((st, name))

        def close(self):
            pass

    class B:
        def __init__(self, z, st, listener):
            for n in service_map.get(st, []):
                listener.add_service(z, st, n)

        def cancel(self):
            pass

    return types.SimpleNamespace(Zeroconf=Z, ServiceBrowser=B)


def test_helpers():
    assert m._clean_server_name("Jonas-iPhone.local.") == "Jonas-iPhone"
    assert m._clean_server_name("") is None
    assert (
        m._clean_instance_name(
            "Chromecast-0123456789abcdef0123456789abcdef._googlecast._tcp.local.",
            "_googlecast._tcp.local.",
        )
        == "Chromecast"
    )
    assert m._clean_instance_name("Den._airplay._tcp.local.", "_airplay._tcp.local.") == "Den"


def test_discover_full_observation(monkeypatch):
    cast, http = "_googlecast._tcp.local.", "_http._tcp.local."
    cn, hn = f"Chromecast-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.{cast}", f"web.{http}"
    mod = _fake_module(
        {cast: [cn], http: [hn]},
        {
            (cast, cn): _Info(
                ["192.168.1.7", "fe80::1"],
                {b"fn": b"Kitchen TV", b"md": b"Chromecast"},
                "Jonas-TV.local.",
            ),
            (http, hn): _Info(["192.168.1.7"], {b"md": b"Webserver", b"path": b"/"}, "other.local."),
        },
    )
    monkeypatch.setitem(sys.modules, "zeroconf", mod)
    monkeypatch.setattr(m.time, "sleep", lambda *_a, **_k: None)
    result = m.discover(timeout=0.05)
    assert list(result) == ["192.168.1.7"]
    e = result["192.168.1.7"]
    assert e["model"] == "Chromecast"
    assert e["server_name"] == "Jonas-TV"
    assert e["friendly_names"][0] == "Kitchen TV"
    assert "Chromecast" in e["friendly_names"]
    assert e["properties_by_service"][cast]["md"] == "Chromecast"
    assert e["properties_by_service"][http]["md"] == "Webserver"
    assert e["properties"]["path"] == "/"
    assert e["ipv6"] == ["fe80::1"]
    assert e["mdns_services"] == sorted([cast, http])
