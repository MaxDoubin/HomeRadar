"""Router checkup: all HTTP, SOAP and SSDP traffic is mocked."""
from __future__ import annotations

import contextlib
import socket
import threading
import time

import pytest

from backend.db import models
from backend.monitor import exposure_audit, router_checkup as rc

GW = "192.168.1.1"

DESC = """<?xml version="1.0"?>
<root xmlns="urn:schemas-upnp-org:device-1-0"><device><deviceList><device><deviceList><device>
<serviceList><service>
<serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType>
<controlURL>/ctl/IPConn</controlURL></service></serviceList>
</device></deviceList></device></deviceList></device></root>"""


def soap(port, ip, iport, proto="TCP", desc="x"):
    return (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
        '<u:GetGenericPortMappingEntryResponse xmlns:u="urn:x">'
        f"<NewExternalPort>{port}</NewExternalPort><NewProtocol>{proto}</NewProtocol>"
        f"<NewInternalPort>{iport}</NewInternalPort><NewInternalClient>{ip}</NewInternalClient>"
        f"<NewPortMappingDescription>{desc}</NewPortMappingDescription>"
        "</u:GetGenericPortMappingEntryResponse></s:Body></s:Envelope>"
    )


def resp(status=200, body="", headers=None):
    return {"status": status, "headers": headers or {}, "body": body, "error": None}


DOWN = {"status": None, "headers": {}, "body": "", "error": "refused"}


@pytest.fixture
def net(monkeypatch):
    """Configurable fake network; mutate the dict in tests."""
    state = {
        "http": resp(200, "<title>Home</title>"),
        "https": resp(200, "<title>Home</title>"),
        "location": None,
        "mappings": [],
    }

    def fake_request(method, url, *, body=None, headers=None, timeout=3.0):
        assert url.split("/")[2].split(":")[0] == GW  # never talks elsewhere
        if method == "POST":
            idx = int(body.split("<NewPortMappingIndex>")[1].split("<")[0])
            if idx < len(state["mappings"]):
                return resp(200, soap(*state["mappings"][idx]))
            return resp(500, "<error>713</error>")
        if url.startswith("https://"):
            return state["https"]
        if url.endswith("/desc.xml"):
            return resp(200, DESC)
        return state["http"]

    monkeypatch.setattr(rc, "http_request", fake_request)
    monkeypatch.setattr(rc, "find_gateway_ip", lambda: GW)
    monkeypatch.setattr(rc, "probe_gateway", lambda _ip: (True, 1.0))
    monkeypatch.setattr(
        rc, "discover_igd_location", lambda gw, devices: state["location"]
    )
    return state


def add_device(conn, mac, ip, **kw):
    return models.upsert_device(conn, mac, ip, kw.pop("hostname", None), None, **kw)


def keys(report):
    return {f["key"] for f in report["findings"]}


def test_http_only_warns(patched_db, net):
    net["https"] = DOWN
    with models.get_conn(patched_db) as conn:
        gw = add_device(conn, "AA:00:00:00:00:01", GW)
        report = rc.run_checkup(conn)
        assert "router-admin-http-only" in keys(report)
        assert report["gateway_device_id"] == gw
        assert not report["all_clear"]
        rows = models.list_findings(conn, device_id=gw)
        assert any(r["finding_key"] == "router-admin-http-only" and r["severity"] == "warning" for r in rows)


def test_redirect_to_https_is_fine(patched_db, net):
    net["http"] = resp(301, "", {"location": f"https://{GW}/"})
    with models.get_conn(patched_db) as conn:
        add_device(conn, "AA:00:00:00:00:01", GW)
        report = rc.run_checkup(conn)
    assert report["findings"] == []
    assert report["all_clear"] is True


def test_default_title_is_info(patched_db, net):
    net["https"] = resp(200, "<html><title>NETGEAR Router Login</title>")
    with models.get_conn(patched_db) as conn:
        add_device(conn, "AA:00:00:00:00:01", GW)
        report = rc.run_checkup(conn)
    f = next(f for f in report["findings"] if f["key"] == "router-admin-default-login-page")
    assert f["severity"] == "info"
    assert report["admin_page"]["title"] == "NETGEAR Router Login"


def test_no_upnp(patched_db, net):
    with models.get_conn(patched_db) as conn:
        add_device(conn, "AA:00:00:00:00:01", GW)
        report = rc.run_checkup(conn)
    assert report["upnp"] == {"enabled": False, "mappings": []}
    assert "router-upnp-enabled" not in keys(report)


def test_upnp_risky_mapping(patched_db, net):
    net["location"] = f"http://{GW}:5000/desc.xml"
    net["mappings"] = [(2323, "192.168.1.50", 23), (8080, "192.168.1.60", 8080)]
    with models.get_conn(patched_db) as conn:
        add_device(conn, "AA:00:00:00:00:01", GW)
        cam = add_device(conn, "AA:00:00:00:00:02", "192.168.1.50", device_type="camera")
        add_device(conn, "AA:00:00:00:00:03", "192.168.1.60", device_type="computer")
        report = rc.run_checkup(conn)
    assert report["upnp"]["enabled"] is True
    by_port = {m["external_port"]: m for m in report["upnp"]["mappings"]}
    assert by_port[2323]["risk"] == "critical"
    assert by_port[2323]["device_id"] == cam
    assert by_port[8080]["risk"] == "warning"
    assert {"router-upnp-enabled", "router-upnp-mapping-tcp-2323", "router-upnp-mapping-tcp-8080"} <= keys(report)


def test_stale_findings_resolved(patched_db, net):
    net["https"] = DOWN
    net["location"] = f"http://{GW}:5000/desc.xml"
    net["mappings"] = [(22, "192.168.1.50", 22)]
    with models.get_conn(patched_db) as conn:
        gw = add_device(conn, "AA:00:00:00:00:01", GW)
        rc.run_checkup(conn)
        assert len(models.list_findings(conn, device_id=gw)) == 3
        net["https"] = resp(200, "<title>x</title>")
        net["location"] = None
        report = rc.run_checkup(conn)
        assert report["all_clear"]
        assert models.list_findings(conn, device_id=gw) == []
        assert len(models.list_findings(conn, device_id=gw, unresolved_only=False)) == 3


def test_audit_device_keeps_router_findings(patched_db, net):
    net["https"] = DOWN
    with models.get_conn(patched_db) as conn:
        gw = add_device(conn, "AA:00:00:00:00:01", GW, open_ports=[23])
        rc.run_checkup(conn)
        device = models.get_device(conn, gw)
        exposure_audit.audit_device(conn, device)
        exposure_audit.audit_device(conn, {**device, "open_ports": []})
        keys_open = {f["finding_key"] for f in models.list_findings(conn, device_id=gw)}
    assert "router-admin-http-only" in keys_open
    assert "port-telnet" not in keys_open


def test_no_gateway_device_still_reports(patched_db, net):
    net["https"] = DOWN
    with models.get_conn(patched_db) as conn:
        report = rc.run_checkup(conn)
        assert report["gateway_device_id"] is None
        assert "router-admin-http-only" in keys(report)
        assert models.list_findings(conn) == []


def test_xml_with_entities_rejected():
    with pytest.raises(ValueError):
        rc.parse_mapping('<!DOCTYPE x [<!ENTITY a "b">]><x/>')


def test_gateway_from_proc(tmp_path):
    p = tmp_path / "route"
    p.write_text(
        "Iface\tDestination\tGateway\tFlags\n"
        "eth0\t00000000\t0101A8C0\t0003\n"
    )
    assert rc._gateway_from_proc(str(p)) == "192.168.1.1"


def test_endpoints_require_token(client, auth_headers, net):
    assert client.post("/router-checkup").status_code in (401, 403)
    assert client.get("/router-checkup").status_code in (401, 403)
    empty = client.get("/router-checkup", headers=auth_headers).json()
    assert empty["checked_at"] is None
    posted = client.post("/router-checkup", headers=auth_headers)
    assert posted.status_code == 200
    got = client.get("/router-checkup", headers=auth_headers).json()
    assert got["checked_at"] == posted.json()["checked_at"]
    assert got["gateway_ip"] == GW


def test_public_gateway_is_rejected(monkeypatch):
    monkeypatch.setattr(rc, "_gateway_from_proc", lambda *a: "8.8.8.8")
    assert rc.find_gateway_ip() is None
    monkeypatch.setattr(rc, "_gateway_from_proc", lambda *a: "192.168.1.1")
    assert rc.find_gateway_ip() == "192.168.1.1"


def test_gateway_from_proc_malformed(tmp_path):
    p = tmp_path / "route"
    p.write_text("Iface\tDestination\tGateway\tFlags\neth0\t00000000\tZZ\n"
                 "eth0\t00000000\tXYZ\t0003\n")
    assert rc._gateway_from_proc(str(p)) is None


def test_a_router_that_does_not_answer_is_not_called_fine(patched_db, net, monkeypatch):
    answering = {"ok": False}
    monkeypatch.setattr(rc, "probe_gateway", lambda ip: (answering["ok"], None))
    with models.get_conn(patched_db) as conn:
        add_device(conn, "AA:BB:CC:00:00:01", GW)
        net["https"] = DOWN  # sign-in page without encryption: one finding
        before = rc.run_checkup(conn)
        assert before["findings"]
        net["http"] = DOWN
        report = rc.run_checkup(conn)
        assert report["all_clear"] is False and "didn't answer" in report["summary"]
        # What was found earlier is not marked as repaired.
        assert conn.execute(
            "SELECT COUNT(*) FROM exposure_findings WHERE is_resolved = 0 AND finding_key LIKE 'router-%'"
        ).fetchone()[0] == len(before["findings"])
        # A router without a web page that is there after all.
        answering["ok"] = True
        assert rc.run_checkup(conn)["all_clear"] is True


def test_a_silent_router_is_waited_for_once_not_three_times(patched_db, monkeypatch):
    waiting = threading.Barrier(4)  # breaks, and fails the checkup, unless all four wait together

    def silent(*_args, **_kwargs):
        waiting.wait(10)
        return DOWN

    monkeypatch.setattr(rc, "find_gateway_ip", lambda: GW)
    monkeypatch.setattr(rc, "http_request", silent)
    monkeypatch.setattr(rc, "discover_igd_location", lambda *_a: silent() and None)
    monkeypatch.setattr(rc, "probe_gateway", lambda _ip: (False, silent() and None))
    with models.get_conn(patched_db) as conn:
        assert "didn't answer" in rc.run_checkup(conn)["summary"]


@pytest.mark.parametrize("current_first", [True, False])
def test_an_address_two_rows_hold_belongs_to_the_newest(patched_db, net, current_first):
    """Databases from before addresses were handed over can hold one twice."""
    net["location"] = f"http://{GW}/desc.xml"
    net["mappings"] = [(3389, "192.168.1.50", 3389)]
    with models.get_conn(patched_db) as conn:
        gateway = add_device(conn, "AA:BB:CC:00:00:01", GW)
        first = add_device(conn, "AA:BB:CC:00:00:02", "192.168.1.50", hostname="first")
        second = add_device(conn, "AA:BB:CC:00:00:03", "192.168.1.51", hostname="second")
        current, gone = (first, second) if current_first else (second, first)
        conn.execute("UPDATE devices SET ip = '192.168.1.50' WHERE id IN (?, ?)", (first, second))
        conn.execute(
            "UPDATE devices SET last_seen = '2026-01-01T00:00:00+00:00' WHERE id = ?", (gone,)
        )
        report = rc.run_checkup(conn)
    assert report["gateway_device_id"] == gateway
    assert [mapping["device_id"] for mapping in report["upnp"]["mappings"]] == [current]


# ---- a router (or a device posing as one) that answers to cause trouble -------------------

def test_title_is_found_whatever_its_case_and_attributes():
    assert rc._title("<html><TITLE a=b> Router\n login</Title>") == "Router login"
    assert rc._title("<title>\u0130\u0130\u0130 Router</title>") == "\u0130\u0130\u0130 Router"
    assert rc._title("<title>no end") is None and rc._title("plain") is None and rc._title("") is None


def test_a_page_of_unclosed_titles_does_not_stall_the_checkup():
    started = time.perf_counter()
    assert rc._title("<title>" * (rc.MAX_BODY // 7)) is None
    assert time.perf_counter() - started < 0.2


def test_a_dripping_router_is_cut_off(monkeypatch):
    monkeypatch.setattr(rc, "REQUEST_SECONDS", 0.6)
    server = socket.create_server(("127.0.0.1", 0))

    def drip():
        conn, _ = server.accept()
        with conn, contextlib.suppress(OSError):
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
            for _ in range(100):
                conn.sendall(b"x")
                time.sleep(0.1)

    threading.Thread(target=drip, daemon=True).start()
    started = time.perf_counter()
    answer = rc.http_request("GET", f"http://127.0.0.1:{server.getsockname()[1]}/")
    server.close()
    assert answer["status"] is None and time.perf_counter() - started < 3


def test_reading_the_open_ports_stops_after_a_while(net, monkeypatch):
    net["location"] = f"http://{GW}/desc.xml"
    net["mappings"] = [(1000 + i, "192.168.1.9", 80) for i in range(60)]
    clock = [0.0]

    def tick():
        clock[0] += 5
        return clock[0]

    monkeypatch.setattr(rc.time, "monotonic", tick)
    found = rc.check_upnp(GW, [{"ip": GW, "fingerprint": {"ssdp_location": net["location"]}}])
    assert 0 < len(found["mappings"]) < 10


def test_only_one_checkup_at_a_time(client, auth_headers, monkeypatch):
    monkeypatch.setattr(rc, "find_gateway_ip", lambda: None)
    with rc._running:
        assert client.post("/router-checkup", headers=auth_headers).status_code == 409
    assert client.post("/router-checkup", headers=auth_headers).status_code == 200
