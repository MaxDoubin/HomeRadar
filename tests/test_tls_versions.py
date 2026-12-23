"""No connection offers encryption older than TLS 1.2, and each brings its own list of certificates."""
from __future__ import annotations

import ast
import socket
import ssl
import threading
import urllib.request
from pathlib import Path

import certifi
import pytest

from backend import lan_http, tls
from backend.monitor import internet_health

BACKEND = Path(__file__).resolve().parents[1] / "backend"
OLD = {0x0300, 0x0301, 0x0302}  # SSL 3.0, TLS 1.0, TLS 1.1


@pytest.fixture
def lax_computer(monkeypatch):
    """A Python that follows the system's policy, on a system that still allows TLS 1.0."""
    real = ssl.create_default_context

    def lax(*args, **kwargs):
        context = real(*args, **kwargs)
        context.minimum_version = ssl.TLSVersion.TLSv1
        context.set_ciphers("DEFAULT:@SECLEVEL=0")
        return context

    monkeypatch.setattr(ssl, "create_default_context", lax)
    monkeypatch.setattr(ssl, "_create_default_https_context", lax)
    monkeypatch.setattr(urllib.request, "_opener", None)
    return lax


def offered(greeting: bytes) -> set[int]:
    """The versions named in the first message of a TLS connection (extension 43)."""
    at = 5 + 4 + 2 + 32  # record header, message header, old version field, random bytes
    at += 1 + greeting[at]  # session id
    at += 2 + int.from_bytes(greeting[at : at + 2], "big")  # ciphers
    at += 1 + greeting[at] + 2  # compression, then the length of all extensions
    while at < len(greeting):
        kind, size = (int.from_bytes(greeting[at + i : at + i + 2], "big") for i in (0, 2))
        if kind == 43:
            versions = greeting[at + 5 : at + 4 + size]
            found = {int.from_bytes(versions[i : i + 2], "big") for i in range(0, len(versions), 2)}
            return {v for v in found if v >> 8 == 3}  # the others are deliberate nonsense (RFC 8701)
        at += 4 + size
    raise AssertionError("no list of versions in this greeting")


def greeting_of(context: ssl.SSLContext) -> bytes:
    out = ssl.MemoryBIO()
    with pytest.raises(ssl.SSLWantReadError):
        context.wrap_bio(ssl.MemoryBIO(), out, server_hostname="example.com").do_handshake()
    return out.read()


def greeting_sent_by(visit) -> bytes:
    """What ``visit(address)`` sends first to a computer that hangs up right after it."""
    seen: list[bytes] = []
    with socket.create_server(("127.0.0.1", 0)) as server:
        def answer():
            conn, _ = server.accept()
            with conn:
                seen.append(conn.recv(8192))

        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        visit(f"https://127.0.0.1:{server.getsockname()[1]}/")
        thread.join(5)
    return seen[0]


def test_the_test_itself_would_notice_an_old_version(lax_computer):
    assert offered(greeting_of(lax_computer())) & OLD


def test_downloads_never_offer_old_encryption(lax_computer):
    assert offered(greeting_of(tls.https_context())) == {0x0303, 0x0304}


def test_requests_to_a_device_at_home_never_offer_old_encryption(lax_computer):
    def visit(url):
        with pytest.raises(OSError):
            lan_http.lan_request("GET", url, timeout=5, total_seconds=5, max_bytes=100)

    assert offered(greeting_sent_by(visit)) == {0x0303, 0x0304}


def test_the_internet_check_never_offers_old_encryption(lax_computer):
    def visit(url):
        assert internet_health.probe_https(url) == (False, None)

    assert offered(greeting_sent_by(visit)) == {0x0303, 0x0304}


def test_the_internet_check_works_on_a_computer_without_certificates(monkeypatch, tmp_path):
    """The Mac app: Python finds no list of certificates there, so the app brings its own."""
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "none.pem"))
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path))
    used = []

    class Answer:
        status = 204

        def __enter__(self): return self
        def __exit__(self, *exc): pass
        def read(self, n): return b""

    def fake_open(request, timeout, context):
        used.append(context)
        return Answer()

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    ok, ms = internet_health.probe_https("https://example.com/")
    assert ok and ms is not None
    assert used[0].verify_mode == ssl.CERT_REQUIRED
    bundled = ssl.create_default_context(cafile=certifi.where()).get_ca_certs(binary_form=True)
    assert len(bundled) > 50
    assert set(bundled) <= set(used[0].get_ca_certs(binary_form=True))


def test_every_secure_connection_names_its_settings():
    """Without context= Python falls back to certificates and versions of the computer it runs on."""
    openers = {"urlopen", "HTTPSHandler", "HTTPSConnection", "SMTP_SSL", "starttls"}
    calls, forgotten = 0, []
    for path in sorted(BACKEND.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, "attr", getattr(node.func, "id", "")) in openers:
                calls += 1
                if "context" not in {word.arg for word in node.keywords}:
                    forgotten.append(f"{path.relative_to(BACKEND)}:{node.lineno}")
    assert calls >= 7
    assert forgotten == []
