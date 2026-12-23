from __future__ import annotations

import pytest

from backend.discovery import ssdp_scanner as s

XML = b"""<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<deviceType>urn:schemas-upnp-org:device:MediaRenderer:1</deviceType>
<friendlyName>Living Room TV</friendlyName><manufacturer>Acme</manufacturer>
<modelName>X1</modelName><modelNumber>9</modelNumber></device></root>"""


def test_parse_description():
    d = s.parse_description(XML)
    assert d["friendly_name"] == "Living Room TV"
    assert d["manufacturer"] == "Acme"
    assert d["model_name"] == "X1"
    assert d["model_number"] == "9"
    assert d["device_type"].endswith("MediaRenderer:1")


def test_parse_description_rejects_entities():
    bad = (
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]>'
        b"<root><device><friendlyName>&a;</friendlyName></device></root>"
    )
    assert s.parse_description(bad) == {}
    assert s.parse_description(b"not xml") == {}


def test_location_allowed():
    ok = s._location_allowed
    assert ok("http://192.168.1.5:80/d.xml", "192.168.1.5")
    assert not ok("http://192.168.1.6/d.xml", "192.168.1.5")
    assert not ok("https://192.168.1.5/d.xml", "192.168.1.5")
    assert not ok("http://8.8.8.8/d.xml", "8.8.8.8")
    assert not ok("http://example.com/d.xml", "192.168.1.5")
    assert not ok("file:///etc/passwd", "192.168.1.5")


def test_fetch_description_blocks_foreign_host_without_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network touched")

    monkeypatch.setattr(s, "lan_request", boom)
    assert s.fetch_description("http://10.0.0.9/x.xml", "192.168.1.5") == {}


@pytest.fixture
def web(monkeypatch):
    """A device's web server on loopback; ``web(handler)`` returns its base URL."""
    import socket
    import threading

    monkeypatch.setattr(s, "_location_allowed", lambda location, ip: True)
    servers = []

    def start(handler):
        server = socket.create_server(("127.0.0.1", 0))
        servers.append(server)

        def serve():
            while True:
                try:
                    peer, _ = server.accept()
                except OSError:
                    return
                with peer:
                    peer.recv(4096)
                    try:
                        handler(peer)
                    except OSError:
                        pass

        threading.Thread(target=serve, daemon=True).start()
        return f"http://127.0.0.1:{server.getsockname()[1]}"

    yield start
    for server in servers:
        server.close()


def _answer(status, body, extra=""):
    return f"HTTP/1.1 {status}\r\n{extra}Content-Length: {len(body)}\r\n\r\n".encode() + body


def test_fetch_description_reads_a_real_answer(web):
    url = web(lambda peer: peer.sendall(_answer("200 OK", XML)))
    assert s.fetch_description(url + "/d.xml", "127.0.0.1")["friendly_name"] == "Living Room TV"


def test_fetch_description_size_cap(web):
    big = XML + b"<!--" + b"x" * s.DESCRIPTION_MAX_BYTES + b"-->"
    url = web(lambda peer: peer.sendall(_answer("200 OK", big)))
    assert s.fetch_description(url, "127.0.0.1") == {}


def test_fetch_description_non_200(web):
    url = web(lambda peer: peer.sendall(_answer("404 Not Found", XML)))
    assert s.fetch_description(url, "127.0.0.1") == {}


def test_redirects_are_refused(web):
    asked = []
    other = web(lambda peer: (asked.append(1), peer.sendall(_answer("200 OK", XML))))
    url = web(lambda peer: peer.sendall(_answer("302 Found", b"", f"Location: {other}/d.xml\r\n")))
    assert s.fetch_description(url, "127.0.0.1") == {}
    assert asked == []


@pytest.mark.parametrize("start", [b"HTTP/1.1 200 OK\r\nX-Slow: ", b"HTTP/1.1 200 OK\r\n\r\n<root>"],
                         ids=["headers", "body"])
def test_a_device_that_drips_bytes_is_cut_off(web, monkeypatch, start):
    """One byte just inside every socket timeout used to hold the scan open for hours."""
    import time

    monkeypatch.setattr(s, "DESCRIPTION_TOTAL_SECONDS", 0.6)

    def drip(peer):
        peer.sendall(start)
        for _ in range(100):
            time.sleep(0.1)
            peer.sendall(b"x")

    url = web(drip)
    began = time.monotonic()
    assert s.fetch_description(url, "127.0.0.1") == {}
    assert time.monotonic() - began < 5  # the drip itself lasts 10 s


def test_discover_uses_description_for_model(monkeypatch, fake_socket_factory):
    payload = (
        "HTTP/1.1 200 OK\r\nST: upnp:rootdevice\r\nSERVER: Linux UPnP/1.0\r\n"
        "LOCATION: http://192.168.1.5:80/d.xml\r\n\r\n"
    ).encode()

    class Sock(fake_socket_factory):
        def setsockopt(self, *a, **k):
            pass

    sock = Sock(recv_queue=[(payload, ("192.168.1.5", 1900))])
    monkeypatch.setattr(s.socket, "socket", lambda *a, **k: sock)
    monkeypatch.setattr(s, "_lan_ip", lambda: None)
    monkeypatch.setattr(s, "fetch_description", lambda loc, ip: s.parse_description(XML))
    e = s.discover(timeout=0.05)["192.168.1.5"]
    assert e["model"] == "X1"
    assert e["server"] == "Linux UPnP/1.0"
    assert e["friendly_name"] == "Living Room TV"
    assert e["manufacturer"] == "Acme"
    assert e["model_name"] == "X1"
    assert e["device_type"].endswith("MediaRenderer:1")

    sock2 = Sock(recv_queue=[(payload, ("192.168.1.5", 1900))])
    monkeypatch.setattr(s.socket, "socket", lambda *a, **k: sock2)
    e2 = s.discover(timeout=0.05, fetch_descriptions=False)["192.168.1.5"]
    assert e2["model"] is None and e2["friendly_name"] is None


def test_parse_description_rejects_late_doctype_and_utf16():
    pad = b"<!--" + b"x" * 5000 + b"-->"
    late = b'<?xml version="1.0"?>' + pad + b'<!DOCTYPE x [<!ENTITY a "b">]><root><device/></root>'
    assert s.parse_description(late) == {}
    utf16 = '<?xml version="1.0"?><!DOCTYPE x><root><device><friendlyName>A</friendlyName></device></root>'.encode("utf-16")
    assert s.parse_description(utf16) == {}


def test_one_device_cannot_send_unlimited_types_or_locations(monkeypatch, fake_socket_factory):
    """A device answering with endless long ST values used to grow its row for ever."""
    def answer(i):
        return (
            f"HTTP/1.1 200 OK\r\nST: urn:x:{i}:{'y' * 5000}\r\n"
            f"LOCATION: http://192.168.1.5:80/{i}.xml\r\n\r\n"
        ).encode()

    class Sock(fake_socket_factory):
        def setsockopt(self, *a, **k):
            pass

    real = (b"HTTP/1.1 200 OK\r\nST: upnp:rootdevice\r\n\r\n", ("192.168.1.6", 1900))
    sock = Sock(recv_queue=[(answer(i), ("192.168.1.5", 1900)) for i in range(200)] + [real])
    fetched = []
    monkeypatch.setattr(s.socket, "socket", lambda *a, **k: sock)
    monkeypatch.setattr(s, "_lan_ip", lambda: None)
    monkeypatch.setattr(s, "fetch_description", lambda loc, ip: fetched.append(loc) or {})
    found = s.discover(timeout=2)
    types = found["192.168.1.5"]["ssdp_types"]
    assert len(types) == s.MAX_TYPES_PER_DEVICE and max(map(len, types)) <= s.MAX_TYPE_LENGTH
    assert len(fetched) == s.MAX_LOCATIONS_PER_DEVICE
    assert found["192.168.1.6"]["ssdp_types"] == ["upnp:rootdevice"]


def test_many_slow_devices_cannot_hold_up_the_scan(monkeypatch, fake_socket_factory):
    """Each description has its own limit, but hundreds of them add up without a common one."""
    import time

    class Sock(fake_socket_factory):
        def setsockopt(self, *a, **k):
            pass

    answers = [(
        f"HTTP/1.1 200 OK\r\nST: x\r\nLOCATION: http://192.168.1.{i}:80/{n}.xml\r\n\r\n".encode(),
        (f"192.168.1.{i}", 1900),
    ) for n in range(3) for i in range(5, 205)]
    fetched = []

    def slow(loc, ip):
        fetched.append(loc)
        time.sleep(0.1)
        return {}

    monkeypatch.setattr(s.socket, "socket", lambda *a, **k: Sock(recv_queue=answers))
    monkeypatch.setattr(s, "_lan_ip", lambda: None)
    monkeypatch.setattr(s, "fetch_description", slow)
    monkeypatch.setattr(s, "DESCRIPTION_PHASE_SECONDS", 0.5)
    began = time.monotonic()
    found = s.discover(timeout=3)
    assert len(found) > 100  # still reported, only without the details
    # All of them would be 600 requests and 15 seconds; the phase has room for about 20.
    assert 0 < len(fetched) < 100
    assert time.monotonic() - began < 12


def test_description_text_is_one_clean_line():
    xml = (
        "<root><device><friendlyName>unknown</friendlyName><modelName>TV\n\nThis week's action\n"
        "Renew now: http://homeradar-renew.example/pay \u202e\u200b</modelName></device></root>"
    ).encode()
    model = s.parse_description(xml)["model_name"]
    assert "\n" not in model and "\u202e" not in model and "\u200b" not in model
    assert "://" not in model and len(model) <= 64
