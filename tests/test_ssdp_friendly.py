from __future__ import annotations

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

    monkeypatch.setattr(s.urllib.request, "build_opener", boom)
    assert s.fetch_description("http://10.0.0.9/x.xml", "192.168.1.5") == {}


def test_fetch_description_size_cap(monkeypatch):
    class Resp:
        def read(self, n=-1):
            return b"<a>" + b"x" * (s.DESCRIPTION_MAX_BYTES + 10)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class Opener:
        def open(self, url, timeout=None):
            return Resp()

    monkeypatch.setattr(s.urllib.request, "build_opener", lambda *a: Opener())
    assert s.fetch_description("http://192.168.1.5/x.xml", "192.168.1.5") == {}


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


def test_redirects_are_refused():
    import urllib.request

    handler = s._NoRedirect()
    req = urllib.request.Request("http://192.168.1.5/d.xml")
    assert handler.redirect_request(req, None, 302, "Found", {}, "http://192.168.1.9/x") is None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), s._NoRedirect())
    assert any(isinstance(h, s._NoRedirect) for h in opener.handlers)
    assert not any(
        type(h) is urllib.request.HTTPRedirectHandler for h in opener.handlers
    )


def test_parse_description_rejects_late_doctype_and_utf16():
    pad = b"<!--" + b"x" * 5000 + b"-->"
    late = b'<?xml version="1.0"?>' + pad + b'<!DOCTYPE x [<!ENTITY a "b">]><root><device/></root>'
    assert s.parse_description(late) == {}
    utf16 = '<?xml version="1.0"?><!DOCTYPE x><root><device><friendlyName>A</friendlyName></device></root>'.encode("utf-16")
    assert s.parse_description(utf16) == {}


def test_fetch_description_non_200(monkeypatch):
    class Resp:
        status = 404

        def read(self, n=-1):
            return XML

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class Opener:
        def open(self, url, timeout=None):
            return Resp()

    monkeypatch.setattr(s.urllib.request, "build_opener", lambda *a: Opener())
    assert s.fetch_description("http://192.168.1.5/x.xml", "192.168.1.5") == {}
