"""Production request hardening for the Home Radar appliance.

The appliance serves both the dashboard and API from the same process. Browsers
running directly on the appliance are trusted for bootstrap, while every other
LAN client must present the pairing token. Forwarded headers are deliberately
ignored so an untrusted reverse proxy cannot make a remote client look local:
a request from a loopback peer that carries any proxy header is not trusted as
"the appliance itself". The Host header is checked against an allow-list (DNS
rebinding defence) and a browser Origin must match the Host it addressed.

Who may use an address is written beside the feature it belongs to (``ROLES`` in
``backend/features``). ``RouteTable`` reads the addresses from the app itself, in the order
the app tries them, so one that nobody declared is closed, not forgotten: it needs the key.
Files of the dashboard are what is left when no address of the API fits. If the table cannot
be made, everything needs the key. A WebSocket of a feature stands under the same rules
("WEBSOCKET /path" in ``ROLES``); the dashboard's own, /ws, checks its visitors itself.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import math
import os
import re
import socket
import threading
import time
from collections import deque
from collections.abc import Iterable, Mapping
from typing import NamedTuple
from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute, compile_path, get_route_path
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket

from backend import config, features
from backend.db import get_conn
from backend.dns.hooks import without_words
from backend.pairing import DEMO_VISITOR_STATE, verify_token

logger = logging.getLogger("homeradar.security")

_LOCAL_ONLY_PATHS = frozenset({"/pair/local-token"})
_BOOTSTRAP_PATHS = frozenset({"/pair/start", "/setup"})


# --- who may use an address ---------------------------------------------------

_STRICTNESS = {features.PUBLIC: 0, features.HOME: 1, features.VIEWER: 2, features.PARENT: 3}


class Match(NamedTuple):
    role: str
    route: str | None  # "GET /devices/{device_id}", or None when no single address fits


class _Entry(NamedTuple):
    pattern: re.Pattern[str]
    template: str
    roles: dict[str, str]  # method -> role


class RouteTable:
    """Every address of the API with the role it needs, in the order the app tries them."""

    def __init__(self, routes: Iterable[tuple[str, Iterable[str]]]):
        declared = features.roles()
        self.entries = [
            _Entry(compile_path(path)[0], path, {
                method: declared.get(f"{method} {path}", features.PARENT) for method in methods
            })
            for path, methods in routes
        ]
        # "/devices/anything" stays closed even when no address of the API is called that. Not
        # so where every address is open: the pages in /my lie beside /my/round/{kind}.
        self.closed_parts = frozenset(
            entry.template.split("/")[1] for entry in self.entries
            if any(_STRICTNESS[role] > _STRICTNESS[features.HOME] for role in entry.roles.values())
        )

    def match(self, method: str, path: str) -> Match | None:
        """The address the app will choose, and its role; None: a file of the dashboard."""
        found = self._first(method, path)
        # The app tells "//devices" and "/devices/" from "/devices". Nobody means anything
        # else by them, so the stricter answer counts.
        plain = "/" + "/".join(part for part in path.split("/") if part)
        if plain != path:
            other = self._first(method, plain)
            if other and (found is None or _STRICTNESS[other.role] > _STRICTNESS[found.role]):
                return other
        if found is None and plain.split("/")[1] in self.closed_parts:
            return Match(features.PARENT, None)
        return found

    def _first(self, method: str, path: str) -> Match | None:
        fitting = [entry for entry in self.entries if entry.pattern.match(path)]
        for entry in fitting:
            if method in entry.roles:
                return Match(entry.roles[method], f"{method} {entry.template}")
        # The app answers "method not allowed". Under HEAD, that says as much as GET would.
        roles = [
            role for entry in fitting for own, role in entry.roles.items() if method != "HEAD" or own == "GET"
        ] or [role for entry in fitting for role in entry.roles.values()]
        return Match(max(roles, key=_STRICTNESS.__getitem__), None) if roles else None


_ANY_METHOD = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})


def app_routes(app) -> list[tuple[str, set[str] | frozenset[str]]]:
    """[(path, methods)] of the API as the app itself tries them, included routers and all.

    The pages (static files) are left out, and the WebSockets, which are in ``app_sockets``.
    Anything of another kind is refused here, so that it can never slip through as a page.
    """
    from fastapi.routing import iter_route_contexts

    found: list[tuple[str, set[str] | frozenset[str]]] = []
    for context in iter_route_contexts(app.router.routes):
        route = context.original_route
        if isinstance(route, WebSocketRoute) or isinstance(route, Mount) and isinstance(route.app, StaticFiles):
            continue
        if not isinstance(route, Route) or context.path is None:
            raise TypeError(f"no role can be given to a {type(route).__name__}")
        found.append((context.path, context.methods or _ANY_METHOD))
    return found


# The dashboard's own WebSocket (backend/api/websocket.py) asks for Host, Origin and key itself.
OWN_SOCKET = "/ws"


def app_sockets(app) -> list[str]:
    """The paths of the app's WebSockets, in the order the app tries them."""
    from fastapi.routing import iter_route_contexts

    found = []
    for context in iter_route_contexts(app.router.routes):
        route = context.original_route
        if isinstance(route, Route) or isinstance(route, Mount) and isinstance(route.app, StaticFiles):
            continue
        # The path with the prefix of its router; ``context.path`` is empty for these.
        path = getattr(getattr(context, "starlette_route", None) or route, "path", "")
        if not isinstance(route, WebSocketRoute) or not path:
            raise TypeError(f"it is not known which WebSockets a {type(route).__name__} has")
        found.append(path)
    return found


def declared_routes() -> RouteTable:
    """The addresses the feature files declare, for questions asked without an app."""
    by_path: dict[str, set[str]] = {}
    for route in features.roles():
        method, path = route.split(" ", 1)
        by_path.setdefault(path, set()).add(method)
    return RouteTable(by_path.items())


# Public-demo mode (HOMERADAR_DEMO_MODE=true, e.g. the render.yaml deployment)
# lets visitors who are not on the appliance use the dashboard without pairing,
# so judges can open a link and click around. It must NEVER be enabled on a real
# household appliance. Remote visitors get an allow-list: reads, plus the POSTs a
# feature file lists in ``DEMO_POSTS``. Everything else (setup, policy,
# scans, backups, settings, digest, pairing changes) is refused. They are never
# handed the pairing token: it would stay valid after demo mode is turned off.
_DEMO_DENIED_PREFIXES = ("/backups",)


def demo_denies(method: str, path: str, route: str | None = None) -> bool:
    """True when a remote public-demo visitor may not perform this request. ``route`` is the
    address it leads to, for those with a number in them ("POST /rounds/{id}/act")."""
    normalized = "/" + path.strip("/") if path.strip("/") else "/"
    if normalized.startswith(_DEMO_DENIED_PREFIXES):
        return True
    verb = method.upper()
    if verb in {"GET", "HEAD"}:
        return False
    allowed = features.frame().demo_posts
    return not (verb == "POST" and (normalized in allowed or (route or "").removeprefix("POST ") in allowed))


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
    """Keep ``?token=`` secrets and pairing codes, websites (``?domain=``, ``/dns/allow/…``), the
    names of checks (``?probe=``) and very long addresses out of uvicorn's access log, and the
    messages of errors, which can repeat any of these, out of its log of errors.

    Anyone on the network can ask for a 60 KB address again and again; in full, those
    lines would fill the disk."""

    _pattern = re.compile(
        r"([?&](?:token|domain|host|probe|code)=|/dns/allow/)[^&?\s\"]+", re.IGNORECASE,
    )
    _max_chars = 300

    def _clean(self, value: str) -> str:
        value = self._pattern.sub(r"\1[redacted]", value)
        return value if len(value) <= self._max_chars else value[: self._max_chars] + "...[cut]"

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple):
            record.args = tuple(
                self._clean(a) if isinstance(a, str) else a for a in args
            )
        if isinstance(record.msg, str):
            record.msg = self._pattern.sub(r"\1[redacted]", record.msg)
        if record.exc_info and isinstance(record.exc_info[1], BaseException):
            record.msg = f"{record.getMessage().rstrip()}\n{without_words(record.exc_info[1])}"
            record.args, record.exc_info, record.exc_text = (), None, None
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


def extract_presented_token(headers: Mapping[str, str]) -> str | None:
    token = headers.get("x-homeradar-token")
    authorization = headers.get("authorization", "")
    if not token and authorization:
        scheme, separator, value = authorization.partition(" ")
        if separator and scheme.lower() == "bearer":
            token = value.strip()
    return token or None


# Browsers cannot send headers with a WebSocket, so a page offers two protocols, this name
# and its token, and the server picks this one.
SOCKET_PROTOCOL = "homeradar"


def offered_protocols(websocket: WebSocket) -> list[str]:
    return [p.strip() for p in websocket.headers.get("sec-websocket-protocol", "").split(",") if p.strip()]


def socket_token(websocket: WebSocket) -> str | None:
    token = websocket.query_params.get("token") or extract_presented_token(websocket.headers)
    offered = offered_protocols(websocket)
    if not token and len(offered) == 2 and offered[0] == SOCKET_PROTOCOL:
        token = offered[1]
    return token or None


def path_requires_auth(path: str) -> bool:
    """Whether the declared addresses keep this path for people with the key."""
    match = declared_routes().match("GET", path)
    return match is not None and _STRICTNESS[match.role] > _STRICTNESS[features.HOME]


def authorization_decision(
    path: str, *, local: bool, token_valid: bool, role: str | None = None,
) -> tuple[bool, int]:
    """Return ``(allowed, response_status)`` for one request path."""
    if role is None:
        role = features.PARENT if path_requires_auth(path) else features.PUBLIC
    if role == features.PUBLIC:
        return True, 200
    if path in _LOCAL_ONLY_PATHS:
        allowed = local
        return allowed, 200 if allowed else 403
    if path in _BOOTSTRAP_PATHS:
        allowed = local or token_valid
        return allowed, 200 if allowed else 403
    allowed = local or token_valid
    return allowed, 200 if allowed else 401


# --- 'home' addresses: any device at home, without the key ------------------------

HOME_READS, HOME_READ_SECONDS = 60, 60.0
HOME_WRITES, HOME_WRITE_SECONDS = 20, 600.0
_MAX_HOME_ADDRESSES = 1024
# Not ipaddress.is_private: that also says yes to ranges no home uses.
_HOME_NETWORKS = tuple(ipaddress.ip_network(network) for network in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8",
    "fc00::/7", "fe80::/10", "::1/128",
))


def home_address(host: str | None) -> str | None:
    """The address of a device in this home in its plain form, or None."""
    try:
        address = ipaddress.ip_address((host or "").split("%")[0])
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return str(address) if any(address in network for network in _HOME_NETWORKS) else None


class _HomeLimits:
    """How often one address used the 'home' addresses lately: its reads from our own pages,
    its other reads, and its writes, each on its own.

    A foreign website that is open on a phone can have the phone's browser ask here, without
    seeing the answers. It must not use up what our own page on that phone needs."""

    def __init__(self) -> None:
        self._used: dict[tuple[str, str], deque[float]] = {}

    def wait(self, address: str, what: str) -> int:
        """0 when this request may go on (it is counted), else the seconds to wait."""
        most, seconds = (HOME_WRITES, HOME_WRITE_SECONDS) if what == "write" else (HOME_READS, HOME_READ_SECONDS)
        now = time.monotonic()
        used = self._used.pop((address, what), None) or deque(maxlen=most)
        self._used[address, what] = used  # the newest at the end; the oldest go first
        while len(self._used) > _MAX_HOME_ADDRESSES:
            del self._used[next(iter(self._used))]
        while used and now - used[0] >= seconds:
            used.popleft()
        if len(used) >= most:
            return max(1, math.ceil(seconds - (now - used[0])))
        used.append(now)
        return 0


def _refusal_at_home(request: Request, limits: _HomeLimits) -> Response | None:
    """Why a device without the key may not use a 'home' address, or None when it may."""
    headers = request.headers
    address = home_address(request.client.host if request.client else None)
    # Behind a reverse proxy everybody has the proxy's address, also from outside.
    if address is None or has_proxy_headers(headers):
        return JSONResponse({"detail": _PAIR_FIRST}, status_code=401)
    if not origin_allowed(headers.get("origin"), headers.get("host")):
        return JSONResponse({"detail": "Another website asked for this, so Home Radar did not do it."}, status_code=403)
    writes = request.method not in ("GET", "HEAD")
    # A browser lets no foreign website send this without asking us first, and we say no. Our
    # own pages send it with every request, also with those that have no body (api.js).
    ours = headers.get("content-type", "").partition(";")[0].strip().lower() == "application/json"
    if writes and not ours:
        return JSONResponse({"detail": "Home Radar accepts only JSON here."}, status_code=415)
    wait = limits.wait(address, "write" if writes else "read" if ours else "other read")
    if wait:
        return JSONResponse(
            {"detail": "This device asked too often. Wait a little and try again."},
            status_code=429, headers={"Retry-After": str(wait)},
        )
    return None


_PAIR_FIRST = "Pair this device with Home Radar before accessing the dashboard."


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


class ApplianceSecurityMiddleware(BaseHTTPMiddleware):
    """Require pairing authentication for non-local appliance API access."""

    def __init__(self, app) -> None:
        super().__init__(app)
        self._limits = _HomeLimits()
        self._table: RouteTable | None = None
        self._made_from: tuple | None = None
        self._told = False

    def _match(self, request: Request) -> Match | None:
        """The address this request leads to. The app's own list is compared each time: one
        that is added later must not be mistaken for a page."""
        try:
            made_from = (app_routes(request.scope["app"]), features.roles())
            if self._table is None or made_from != self._made_from:
                self._table, self._made_from = RouteTable(made_from[0]), made_from
            return self._table.match(request.method, get_route_path(request.scope) or "/")
        except Exception:
            if not self._told:
                self._told = True
                logger.exception("The list of addresses could not be made, so everything needs the key")
            return Match(features.PARENT, None)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "websocket":
            websocket = WebSocket(scope, receive, send)
            if await asyncio.to_thread(self._refuses, websocket):
                await websocket.close(code=4403, reason="Pairing token required")  # answered with 403
                return
        await super().__call__(scope, receive, send)

    def _refuses(self, websocket: WebSocket) -> bool:
        """Whether this visitor may not open this WebSocket. ``BaseHTTPMiddleware`` lets all
        of them pass, so a feature's one would be open to anybody."""
        try:
            path = get_route_path(websocket.scope) or "/"
            wanted = next((
                template for template in app_sockets(websocket.scope["app"]) if compile_path(template)[0].match(path)
            ), None)
        except Exception:
            logger.exception("The list of WebSockets could not be made, so all are closed")
            return True
        if wanted is None or wanted == OWN_SOCKET:
            return False  # there is none here, or it asks for all of this itself
        headers, client_host = websocket.headers, websocket.client.host if websocket.client else None
        if not host_allowed(headers.get("host")) or not origin_allowed(headers.get("origin"), headers.get("host")):
            return True
        role = features.roles().get(f"WEBSOCKET {wanted}", features.PARENT)
        if role == features.PUBLIC:
            return False
        token = socket_token(websocket)
        if token:
            with get_conn() as conn:
                return not verify_token(conn, token)
        if loopback_trusted(headers, client_host):
            return False
        address = home_address(client_host)
        return (
            role != features.HOME or address is None or has_proxy_headers(headers)
            or self._limits.wait(address, "read") > 0
        )

    async def dispatch(self, request: Request, call_next):
        if not host_allowed(request.headers.get("host")):
            return _apply_security_headers(
                JSONResponse({"detail": "Unrecognized Host header."}, status_code=421)
            )
        match = self._match(request)
        if request.method == "OPTIONS" and (match is None or match.route is None):
            return _apply_security_headers(await call_next(request))

        # The routed path, not request.url.path: the latter is re-parsed from a
        # string that includes the client-supplied Host header.
        path = "/" + "/".join(part for part in get_route_path(request.scope).split("/") if part)
        role = match.role if match else features.PUBLIC
        request.state.homeradar_route = match.route if match else None
        client_host = request.client.host if request.client else None
        local = loopback_trusted(request.headers, client_host)
        if config.DEMO_MODE_ENABLED and not local:
            if demo_denies(request.method, path, match.route if match else None):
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
        if match is not None:
            token = extract_presented_token(request.headers)
            if token:
                with get_conn() as conn:
                    try:
                        token_valid = verify_token(conn, token)
                    except Exception:
                        token_valid = False
        request.state.homeradar_trusted = local or token_valid
        if role == features.HOME and not request.state.homeradar_trusted:
            refusal = _refusal_at_home(request, self._limits)
            if refusal is not None:
                return _apply_security_headers(refusal)
        elif role != features.PUBLIC:
            allowed, status = authorization_decision(path, local=local, token_valid=token_valid, role=role)
            if not allowed:
                detail = (
                    "This endpoint is available only from the appliance itself."
                    if status == 403
                    else _PAIR_FIRST
                )
                return _apply_security_headers(JSONResponse({"detail": detail}, status_code=status))

        response = await call_next(request)
        return _apply_security_headers(response)
