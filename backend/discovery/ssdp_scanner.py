"""SSDP/UPnP discovery for routers, TVs, consoles, cameras, and IoT devices."""
from __future__ import annotations

import ipaddress
import logging
import re
import socket
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from xml.etree import ElementTree

from backend import config

logger = logging.getLogger("homeradar.ssdp")

SSDP_ADDRESS = ("239.255.255.250", 1900)
M_SEARCH = (
    'M-SEARCH * HTTP/1.1\r\n'
    'HOST: 239.255.255.250:1900\r\n'
    'MAN: "ssdp:discover"\r\n'
    'MX: 1\r\n'
    'ST: ssdp:all\r\n'
    '\r\n'
).encode("ascii")
M_SEARCH_ROOT = M_SEARCH.replace(b"ST: ssdp:all", b"ST: upnp:rootdevice")
SEND_ROUNDS = 3
SEND_INTERVAL = 0.3
DESCRIPTION_TIMEOUT = 2.0
DESCRIPTION_MAX_BYTES = 64 * 1024
DESCRIPTION_WORKERS = 4

try:  # optional hardened parser
    from defusedxml import ElementTree as _safe_et  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - depends on environment
    _safe_et = None


def parse_response(payload: bytes) -> dict[str, str]:
    """Parse a UPnP response into lower-case HTTP-style headers."""
    text = payload.decode("utf-8", "replace")
    lines = text.replace("\r\n", "\n").split("\n")
    headers: dict[str, str] = {}
    if lines and lines[0].strip():
        headers["_status"] = lines[0].strip()
    for line in lines[1:]:
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        headers[key.strip().lower()] = value.strip()
    return headers


def _lan_ip() -> str | None:
    """Best-effort local LAN address via a routing lookup (no packets sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            ip = probe.getsockname()[0]
        return None if ipaddress.ip_address(ip).is_loopback else ip
    except Exception:
        return None


def _bind_to_lan(sock) -> None:
    ip = _lan_ip()
    if not ip:
        return
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
    except Exception:
        logger.debug("Could not set IP_MULTICAST_IF", exc_info=True)
    try:
        sock.bind((ip, 0))
    except Exception:
        logger.debug("Could not bind SSDP socket to %s", ip, exc_info=True)


def _location_allowed(location: str, responder_ip: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(location)
        if parsed.scheme != "http" or not parsed.hostname:
            return False
        host = ipaddress.ip_address(parsed.hostname)
        responder = ipaddress.ip_address(responder_ip)
    except ValueError:
        return False
    return host == responder and host.version == 4 and host.is_private and not host.is_loopback


def parse_description(xml_bytes: bytes) -> dict[str, str]:
    """Parse UPnP device-description XML; returns {} on bad or hostile input."""
    upper = xml_bytes.upper()
    # NUL bytes mean a UTF-16/32 document, which would hide DOCTYPE from the
    # byte-level check below; UPnP descriptions are ASCII-compatible.
    if b"\x00" in xml_bytes or b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        return {}
    try:
        parser = _safe_et if _safe_et is not None else ElementTree
        root = parser.fromstring(xml_bytes)
    except Exception:
        return {}
    device = None
    for element in root.iter():
        if re.sub(r"^\{.*\}", "", element.tag) == "device":
            device = element
            break
    if device is None:
        return {}
    wanted = {
        "friendlyname": "friendly_name",
        "manufacturer": "manufacturer",
        "modelname": "model_name",
        "modelnumber": "model_number",
        "devicetype": "device_type",
    }
    out: dict[str, str] = {}
    for child in device:
        key = wanted.get(re.sub(r"^\{.*\}", "", child.tag).lower())
        if key and child.text and child.text.strip() and key not in out:
            out[key] = child.text.strip()[:160]
    return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: a responder must not bounce us to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def fetch_description(location: str, responder_ip: str) -> dict[str, str]:
    """Fetch and parse a device description from the responder itself only."""
    if not _location_allowed(location, responder_ip):
        return {}
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        deadline = time.monotonic() + DESCRIPTION_TIMEOUT * 2
        chunks: list[bytes] = []
        total = 0
        with opener.open(location, timeout=DESCRIPTION_TIMEOUT) as response:  # noqa: S310
            if getattr(response, "status", 200) != 200:
                return {}
            while total <= DESCRIPTION_MAX_BYTES and time.monotonic() < deadline:
                chunk = response.read(min(8192, DESCRIPTION_MAX_BYTES + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
            else:
                if total <= DESCRIPTION_MAX_BYTES:
                    return {}  # overall deadline hit (slow trickle)
        data = b"".join(chunks)
    except Exception:
        logger.debug("SSDP description fetch failed for %s", location, exc_info=True)
        return {}
    if len(data) > DESCRIPTION_MAX_BYTES:
        return {}
    return parse_description(data)


def discover(
    timeout: float = config.SSDP_DISCOVERY_TIMEOUT_SECONDS,
    fetch_descriptions: bool = True,
) -> dict[str, dict]:
    """Send SSDP M-SEARCHes and return observations keyed by IPv4 address."""
    results: dict[str, dict] = defaultdict(
        lambda: {"ssdp_types": set(), "server": None, "usn": None, "location": None}
    )
    locations: dict[str, list[str]] = defaultdict(list)
    window = max(0.05, timeout)
    deadline = time.monotonic() + window
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        except Exception:
            logger.debug("Could not set multicast TTL", exc_info=True)
        _bind_to_lan(sock)
        sock.settimeout(min(0.25, window))
        rounds_sent = 0
        next_send = time.monotonic()
        while time.monotonic() < deadline:
            if rounds_sent < SEND_ROUNDS and time.monotonic() >= next_send:
                try:
                    sock.sendto(M_SEARCH, SSDP_ADDRESS)
                    sock.sendto(M_SEARCH_ROOT, SSDP_ADDRESS)
                except OSError:
                    if rounds_sent == 0:
                        logger.warning("SSDP discovery could not send on the local network", exc_info=True)
                        return {}
                rounds_sent += 1
                next_send = time.monotonic() + SEND_INTERVAL
            try:
                payload, address = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            headers = parse_response(payload)
            result = results[address[0]]
            if headers.get("st"):
                result["ssdp_types"].add(headers["st"])
            for key in ("server", "usn", "location"):
                if headers.get(key) and not result.get(key):
                    result[key] = headers[key][:512]
            loc = headers.get("location")
            if loc and loc[:512] not in locations[address[0]]:
                locations[address[0]].append(loc[:512])

    descriptions: dict[str, dict[str, str]] = {}
    if fetch_descriptions and locations:
        def _fetch(ip: str) -> tuple[str, dict[str, str]]:
            for loc in locations[ip]:
                info = fetch_description(loc, ip)
                if info:
                    return ip, info
            return ip, {}

        with ThreadPoolExecutor(max_workers=DESCRIPTION_WORKERS) as pool:
            for ip, info in pool.map(_fetch, list(locations)):
                if info:
                    descriptions[ip] = info

    output: dict[str, dict] = {}
    for ip, observation in results.items():
        entry = {**observation, "ssdp_types": sorted(observation["ssdp_types"])}
        info = descriptions.get(ip, {})
        entry["ssdp_description"] = info
        entry["friendly_name"] = info.get("friendly_name")
        entry["manufacturer"] = info.get("manufacturer")
        entry["model_name"] = info.get("model_name")
        entry["model_number"] = info.get("model_number")
        entry["device_type"] = info.get("device_type")
        entry["model"] = info.get("model_name")
        output[ip] = entry
    return output
