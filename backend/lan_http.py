"""One small HTTP request to a device on the home network, with a hard time limit.

A socket timeout only limits the wait for the *next* byte, so a device that
sends one byte a second can hold a request open for hours. Here a timer closes
the connection when the whole request (TLS handshake, headers and body) has taken
too long. Redirects are never followed and no proxy is used.
"""
from __future__ import annotations

import contextlib
import http.client
import socket
import ssl
import threading
from urllib.parse import urlsplit


def lan_request(
    method: str,
    url: str,
    *,
    body: str | None = None,
    headers: dict[str, str] | None = None,
    timeout: float,
    total_seconds: float,
    max_bytes: int,
) -> tuple[int, dict[str, str], bytes]:
    """Return (status, lower-case headers, at most ``max_bytes`` of the body).

    Raises ``OSError`` (``TimeoutError`` when the time limit was hit),
    ``http.client.HTTPException`` or ``ValueError``.
    """
    parts = urlsplit(url)
    host = parts.hostname or ""
    secure = parts.scheme == "https"
    port = parts.port or (443 if secure else 80)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    expired = threading.Event()

    raw = socket.create_connection((host, port), timeout=timeout)
    # The duplicate still reaches the connection after TLS has taken over ``raw``.
    cutter = raw.dup()

    def cut() -> None:
        expired.set()
        with contextlib.suppress(OSError):
            cutter.shutdown(socket.SHUT_RDWR)

    timer = threading.Timer(total_seconds, cut)
    timer.daemon = True
    timer.start()
    conn: http.client.HTTPConnection | None = None
    try:
        if secure:
            # A device's own web page has a self-signed certificate; nothing
            # secret is ever sent over these requests.
            context = ssl.create_default_context()
            context.minimum_version = ssl.TLSVersion.TLSv1_2  # some Linux builds of Python allow older ones
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE  # nosec B501
            conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=context)
            conn.sock = context.wrap_socket(raw)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
            conn.sock = raw
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        data = response.read(max_bytes)
        answer = response.status, {k.lower(): v for k, v in response.getheaders()}, data
    except (OSError, http.client.HTTPException, ValueError):
        if expired.is_set():
            raise TimeoutError("the device took too long to answer") from None
        raise
    finally:
        timer.cancel()
        if conn is not None:
            conn.close()
        raw.close()
        cutter.close()
    if expired.is_set():
        raise TimeoutError("the device took too long to answer")
    return answer
