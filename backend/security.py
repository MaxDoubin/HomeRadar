"""Production request hardening for the Home Radar appliance.

The appliance serves both the dashboard and API from the same process. Browsers
running directly on the appliance are trusted for bootstrap, while every other
LAN client must present the pairing token. Forwarded headers are deliberately
ignored so an untrusted reverse proxy cannot make a remote client look local:
a request from a loopback peer that carries any proxy header is not trusted as
"the appliance itself". The Host header is checked against an allow-list (DNS
rebinding defence) and a browser Origin must match the Host it addressed.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import re
import socket
import threading
import time
from collections.abc import Mapping
from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from backend import config
from backend.db import get_conn
from backend.pairing import DEMO_VISITOR_STATE, verify_token

_PUBLIC_PATHS = frozenset({"/status", "/health", "/pair/claim"})
_LOCAL_ONLY_PATHS = frozenset({"/pair/local-token"})
_BOOTSTRAP_PATHS = frozenset({"/pair/start", "/setup"})
_PROTECTED_PREFIXES = (
    "/dashboard",
    "/devices",
    "/inventory",
    "/alerts",
    "/traffic",
    "/trust",
    "/findings",
    "/audit",
    "/blocklists",
    "/dns",
    "/threat-intel",
    "/settings",
    "/backups",
    "/digest",
    "/scan",
    "/setup",
    "/pair",
    "/bedtime",
    "/privacy",
    "/vulnerabilities",
    "/habits",
    "/quarantine",  # Group C: family
    # Household reads added by groups A-E. Their writes already demand the token
    # per route; these prefixes keep the reads (names of people, the activity
    # timeline, the LAN address, outage history) away from unpaired LAN clients.
    "/scores",
    "/protection",
    "/internet-health",
    "/router-checkup",
    "/timeline",
    "/impact",
    "/people",
    "/demo",
)

# Public-demo mode (HOMERADAR_DEMO_MODE=true, e.g. the render.yaml deployment)
# lets visitors who are not on the appliance use the dashboard without pairing,
# so judges can open a link and click around. It must NEVER be enabled on a real
# household appliance. Remote visitors get an allow-list: reads, plus the two
# synthetic-event POSTs that power the demo. Everything else (setup, policy,
# scans, backups, settings, digest, pairing changes) is refused. They are never
# handed the pairing token: it would stay valid after demo mode is turned off.
_DEMO_ALLOWED_POSTS = frozenset({"/demo/simulate-attack", "/demo/household-activity"})
_DEMO_DENIED_PREFIXES = ("/backups",)


def demo_denies(method: str, path: str) -> bool:
    """True when a remote public-demo visitor may not perform this request."""
    normalized = "/" + path.strip("/") if path.strip("/") else "/"
    if normalized.startswith(_DEMO_DENIED_PREFIXES):
        return True
    verb = method.upper()
    if verb in {"GET", "HEAD"}:
        return False
    return not (verb == "POST" and normalized in _DEMO_ALLOWED_POSTS)


# --- Host / Origin / proxy hygiene -------------------------------------------

_PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip", "via")
_LOCAL_HEADER = "x-homeradar-local"
_host_cache: tuple[float, frozenset[str]] | None = None
_host_lock = threading.Lock()
_named_addresses: set[str] = set()
_name_lookup: threading.Thread | None = None
NAME_LOOKUP_GRACE_SECONDS = 0.25


# A Host header is "name", "name:port", "[v6]" or "[v6]:port" and nothing else.
_HOST_SYNTAX = re.compile(r"^(?:\[[0-9a-z:.%]+\]|[a-z0-9._-]+|[0-9a-f:]+)(?::[0-9]{1,5})?$")


def _split_host(value: str) -> str:
    """Lowercase hostname of a Host header value, without port or brackets."""
    value = value.strip().lower()
    if value.startswith("["):
        end = value.find("]")
        return value[1:end] if end != -1 else value
    if value.count(":") == 1:
        value = value.rsplit(":", 1)[0]
    return value.rstrip(".")


def _look_up_own_name() -> None:
    """Remember the addresses this computer's own name stands for."""
    global _named_addresses, _host_cache
    try:
        found = {str(info[4][0]).split("%")[0] for info in socket.getaddrinfo(socket.gethostname(), None)}
    except OSError:
        return  # keep what an earlier lookup found
    with _host_lock:
        if found != _named_addresses:
            _named_addresses = found
            _host_cache = None


def _start_name_lookup() -> None:
    """Look the name up without ever holding a request.

    Many systems ask the router for it, and when the router or the internet is down that
    takes ten seconds and more, just when a family opens Home Radar to see what is wrong.
    """
    global _name_lookup
    earlier = _name_lookup
    if earlier is not None and earlier.is_alive():
        return
    lookup = _name_lookup = threading.Thread(target=_look_up_own_name, daemon=True, name="homeradar-own-name")
    lookup.start()
    if earlier is None:
        lookup.join(NAME_LOOKUP_GRACE_SECONDS)  # normally it is there at once


def _interface_addresses() -> set[str]:
    found = set(_named_addresses)
    for family, target in ((socket.AF_INET, ("192.0.2.1", 9)), (socket.AF_INET6, ("2001:db8::1", 9))):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as probe:
                probe.connect(target)
                found.add(probe.getsockname()[0].split("%")[0])
        except OSError:
            continue
    return found


def allowed_hosts() -> frozenset[str]:
    """Hostnames and addresses this appliance legitimately answers to (cached)."""
    global _host_cache
    cached = _host_cache
    if cached and time.monotonic() - cached[0] < 60:
        return cached[1]
    _start_name_lookup()
    with _host_lock:
        names = {"localhost", "127.0.0.1", "::1", "testserver", "homeradar.local"}
        hostname = socket.gethostname().split(".")[0].lower()
        if hostname:
            names.update({hostname, f"{hostname}.local"})
        full = socket.gethostname().strip().lower().rstrip(".")
        if full:
            names.add(full)  # e.g. "pi.lan" when the router's DNS names the box
        public = urlparse(config.PUBLIC_BASE_URL).hostname
        if public:
            names.add(public.lower())
        for extra in os.environ.get("HOMERADAR_ALLOWED_HOSTS", "").split(","):
            if extra.strip():
                names.add(_split_host(extra))
        names.update(_interface_addresses())
        result = frozenset(names)
        _host_cache = (time.monotonic(), result)
        return result


def host_allowed(host_header: str | None) -> bool:
    """DNS-rebinding defence: only names the appliance owns may be addressed."""
    if config.DEMO_MODE_ENABLED:
        return True
    if not host_header:
        return False
    if not _HOST_SYNTAX.match(host_header.strip().lower()):
        return False  # e.g. "localhost:8000/x?" must not pass as "localhost"
    host = _split_host(host_header)
    if not host:
        return False
    if host in allowed_hosts():
        return True
    try:
        address = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def origin_allowed(origin: str | None, host_header: str | None) -> bool:
    """A browser Origin must be the appliance's own page or an operator-approved one."""
    if not origin:
        return True
    approved = {o.rstrip("/") for o in config.CORS_ALLOW_ORIGINS}
    if origin.rstrip("/") in approved or "*" in approved:
        return True
    try:
        netloc = urlparse(origin).netloc.lower()
    except ValueError:
        return False
    return bool(netloc) and bool(host_header) and netloc == (host_header or "").strip().lower()


def has_proxy_headers(headers: Mapping[str, str]) -> bool:
    return any(name in headers for name in _PROXY_HEADERS)


def loopback_trusted(headers: Mapping[str, str], client_host: str | None) -> bool:
    """True when the request genuinely comes from the appliance's own browser.

    Loopback peers lose that trust when the request looks proxied or comes from
    a page on another origin (a rebinding or cross-site attack).
    """
    if not is_local_host(client_host):
        return False
    if has_proxy_headers(headers):
        return False
    return origin_allowed(headers.get("origin"), headers.get("host"))


class _RedactTokenFilter(logging.Filter):
    """Keep ``?token=`` secrets, and the website someone typed into "Check a website"
    (``?domain=``), out of uvicorn's access log."""

    _pattern = re.compile(r"([?&](?:token|domain)=)[^&\s\"]*", re.IGNORECASE)

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple):
            record.args = tuple(
                self._pattern.sub(r"\1[redacted]", a) if isinstance(a, str) else a for a in args
            )
        if isinstance(record.msg, str):
            record.msg = self._pattern.sub(r"\1[redacted]", record.msg)
        return True


def install_access_log_redaction() -> None:
    # WebSocket connection lines ("WebSocket /ws?token=... [accepted]" / 403)
    # are logged on uvicorn.error, plain HTTP requests on uvicorn.access.
    for name in ("uvicorn.access", "uvicorn.error"):
        log = logging.getLogger(name)
        if not any(isinstance(f, _RedactTokenFilter) for f in log.filters):
            log.addFilter(_RedactTokenFilter())


def is_local_host(host: str | None) -> bool:
    """Return True only for loopback clients and Starlette's test client."""
    if not host:
        return False
    normalized = host.strip().strip("[]").lower()
    if normalized in {"localhost", "testclient"}:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def extract_presented_token(
    headers: Mapping[str, str],
    cookies: Mapping[str, str] | None = None,
) -> str | None:
    token = headers.get("x-homeradar-token")
    authorization = headers.get("authorization", "")
    if not token and authorization:
        scheme, separator, value = authorization.partition(" ")
        if separator and scheme.lower() == "bearer":
            token = value.strip()
    if not token and cookies:
        token = cookies.get("homeradar_token")
    return token or None


def path_requires_auth(path: str) -> bool:
    if path in _PUBLIC_PATHS:
        return False
    return path.startswith(_PROTECTED_PREFIXES)


def authorization_decision(path: str, *, local: bool, token_valid: bool) -> tuple[bool, int]:
    """Return ``(allowed, response_status)`` for one request path."""
    if not path_requires_auth(path):
        return True, 200
    if path in _LOCAL_ONLY_PATHS:
        allowed = local
        return allowed, 200 if allowed else 403
    if path in _BOOTSTRAP_PATHS:
        allowed = local or token_valid
        return allowed, 200 if allowed else 403
    allowed = local or token_valid
    return allowed, 200 if allowed else 401


def _apply_security_headers(response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "font-src 'self'; "
        "connect-src 'self' ws: wss:; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'",
    )
    response.headers.setdefault("Cache-Control", "no-store")
    return response


def _drop_cookies(request: Request) -> None:
    """Remove the Cookie header for this request and everything downstream."""
    scope = request.scope
    scope["headers"] = [(k, v) for k, v in scope.get("headers", []) if k.lower() != b"cookie"]
    for cached in ("_headers", "_cookies"):
        request.__dict__.pop(cached, None)


class ApplianceSecurityMiddleware(BaseHTTPMiddleware):
    """Require pairing authentication for non-local appliance API access."""

    async def dispatch(self, request: Request, call_next):
        if not host_allowed(request.headers.get("host")):
            return _apply_security_headers(
                JSONResponse({"detail": "Unrecognized Host header."}, status_code=421)
            )
        if request.method == "OPTIONS":
            return _apply_security_headers(await call_next(request))

        # The routed path, not request.url.path: the latter is re-parsed from a
        # string that includes the client-supplied Host header.
        path = str(request.scope.get("path") or "/").rstrip("/") or "/"
        client_host = request.client.host if request.client else None
        local = loopback_trusted(request.headers, client_host)
        if not origin_allowed(request.headers.get("origin"), request.headers.get("host")):
            # A page on another origin (another site, or another port on this
            # host) may not ride on the dashboard's cookie. Explicit header
            # tokens still work: only a caller that knows the token can send one.
            _drop_cookies(request)
        if config.DEMO_MODE_ENABLED and not local:
            if demo_denies(request.method, path):
                return _apply_security_headers(
                    JSONResponse(
                        {"detail": "This action is turned off in the public demo."},
                        status_code=403,
                    )
                )
            if path in _LOCAL_ONLY_PATHS:
                # "demo" tells the dashboard to go on without a token instead of
                # asking the visitor for a pairing code.
                return _apply_security_headers(
                    JSONResponse(
                        {"detail": "The public demo works without pairing.", "demo": True},
                        status_code=403,
                    )
                )
            # See the public-demo note above: remote visitors may use the
            # allow-listed requests like the appliance's own screen.
            local = True
            setattr(request.state, DEMO_VISITOR_STATE, True)
        if path == "/pair/local-token" and request.headers.get(_LOCAL_HEADER) != "1":
            return _apply_security_headers(
                JSONResponse(
                    {"detail": "This endpoint is available only from the appliance itself."},
                    status_code=403,
                )
            )
        token_valid = False
        if path_requires_auth(path) or path in _PUBLIC_PATHS:
            token = extract_presented_token(request.headers, request.cookies)
            if token:
                with get_conn() as conn:
                    try:
                        token_valid = verify_token(conn, token)
                    except Exception:
                        token_valid = False
        request.state.homeradar_trusted = local or token_valid
        if path_requires_auth(path):
            allowed, status = authorization_decision(path, local=local, token_valid=token_valid)
            if not allowed:
                detail = (
                    "This endpoint is available only from the appliance itself."
                    if status == 403
                    else "Pair this device with Home Radar before accessing the dashboard."
                )
                return _apply_security_headers(JSONResponse({"detail": detail}, status_code=status))

        response = await call_next(request)
        return _apply_security_headers(response)
