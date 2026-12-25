"""mDNS/DNS-SD discovery for devices that advertise services on the LAN.

ARP tells us that a host exists; mDNS often tells us what it is. Browsing a
curated set of service types reveals printers, AirPlay targets, Google Cast
devices, HomeKit accessories, media servers, workstations, and smart-home hubs
without sending device-specific probes.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Any

from zeroconf import ServiceListener

from backend import config
from backend.insights.naming import clean_announced

logger = logging.getLogger("homeradar.mdns")

SERVICE_TYPES = (
    "_airplay._tcp.local.",
    "_raop._tcp.local.",
    "_googlecast._tcp.local.",
    "_spotify-connect._tcp.local.",
    "_sonos._tcp.local.",
    "_hap._tcp.local.",
    "_homekit._tcp.local.",
    "_ipp._tcp.local.",
    "_ipps._tcp.local.",
    "_printer._tcp.local.",
    "_pdl-datastream._tcp.local.",
    "_scanner._tcp.local.",
    "_smb._tcp.local.",
    "_workstation._tcp.local.",
    "_device-info._tcp.local.",
    "_http._tcp.local.",
    "_https._tcp.local.",
    "_rtsp._tcp.local.",
    "_axis-video._tcp.local.",
    "_plexmediasvr._tcp.local.",
    "_amzn-wplay._tcp.local.",
    "_matter._tcp.local.",
    "_matterc._udp.local.",
    "_hue._tcp.local.",
    "_home-assistant._tcp.local.",
    "_companion-link._tcp.local.",
    "_apple-mobdev2._tcp.local.",
    "_androidtvremote2._tcp.local.",
    "_nvstream._tcp.local.",
    "_ssh._tcp.local.",
    "_sleep-proxy._udp.local.",
)

MAX_RESOLVE_WORKERS = 8
RESOLVE_DRAIN_SECONDS = 3.0
# Limits on what one device can put into its record.
MAX_ITEMS = 32
MAX_VALUE_LENGTH = 160

# Services whose TXT records describe the device itself, best first.
_MODEL_SERVICE_PRIORITY = (
    "_googlecast._tcp.local.",
    "_airplay._tcp.local.",
    "_ipp._tcp.local.",
    "_ipps._tcp.local.",
    "_hap._tcp.local.",
    "_homekit._tcp.local.",
)
_LOW_PRIORITY_SERVICES = ("_http._tcp.local.", "_https._tcp.local.")
_HEX_SUFFIX_RE = re.compile(r"[-_ ]?(?:[0-9a-fA-F]{8}-?(?:[0-9a-fA-F]{4}-?){3}[0-9a-fA-F]{12}|[0-9a-fA-F]{16,})$")


def _clean_server_name(server: str | None) -> str | None:
    if not server:
        return None
    name = str(server).strip().rstrip(".")
    if name.lower().endswith(".local"):
        name = name[:-6]
    return name.strip() or None


def _clean_instance_name(name: str, service_type: str) -> str | None:
    cleaned = name.removesuffix(f".{service_type}")
    cleaned = re.sub(r"\._[a-z0-9-]+\._(?:tcp|udp)(?:\.local)?\.?$", "", cleaned)
    cleaned = _HEX_SUFFIX_RE.sub("", cleaned).strip()
    return cleaned or None


def _friendly_candidates(
    service_type: str, instance: str, properties: dict[str, str]
) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    if properties.get("fn"):
        found.append((0, properties["fn"]))
    for key in ("name", "am"):
        if properties.get(key):
            found.append((1, properties[key]))
    cleaned = _clean_instance_name(instance, service_type)
    if cleaned:
        found.append((2, cleaned))
    if service_type in ("_sonos._tcp.local.", "_hue._tcp.local."):
        for key in ("room", "friendlyname", "bridgeid"):
            if properties.get(key):
                found.append((3, properties[key]))
    cleaned_names = [(rank, clean_announced(value)) for rank, value in found]
    return [(rank, value) for rank, value in cleaned_names if value]


def _service_rank(service_type: str) -> int:
    if service_type in _MODEL_SERVICE_PRIORITY:
        return _MODEL_SERVICE_PRIORITY.index(service_type)
    if service_type in _LOW_PRIORITY_SERVICES:
        return 1000
    return 100


def _decode_properties(properties: dict[Any, Any] | None) -> dict[str, str]:
    decoded: dict[str, str] = {}
    for raw_key, raw_value in list((properties or {}).items())[:MAX_ITEMS]:
        key = raw_key.decode("utf-8", "replace") if isinstance(raw_key, bytes) else str(raw_key)
        value = raw_value.decode("utf-8", "replace") if isinstance(raw_value, bytes) else str(raw_value)
        decoded[key.lower()[:MAX_VALUE_LENGTH]] = clean_announced(value, MAX_VALUE_LENGTH)
    return decoded


def _model_from_properties(properties: dict[str, str]) -> str | None:
    for key in ("model", "modelname", "md", "am", "ty", "product"):
        value = properties.get(key)
        if value:
            return value[:MAX_VALUE_LENGTH]
    return None


def _new_observation() -> dict:
    return {
        "mdns_services": set(),
        "service_names": set(),
        "properties": {},
        "properties_by_service": {},
        "model": None,
        "server_name": None,
        "friendly": [],
        "ipv6": [],
    }


class _Listener(ServiceListener):
    def __init__(self, zeroconf, results: dict[str, dict], lock: threading.Lock, executor=None):
        self.zeroconf = zeroconf
        self.results = results
        self.lock = lock
        self.executor = executor
        self.futures: list[Future] = []

    def add_service(self, zeroconf, service_type: str, name: str) -> None:
        if self.executor is None:
            self._resolve(zeroconf, service_type, name)
            return
        try:
            self.futures.append(self.executor.submit(self._resolve, zeroconf, service_type, name))
        except RuntimeError:  # executor already shut down
            return

    def _resolve(self, zeroconf, service_type: str, name: str) -> None:
        try:
            info = zeroconf.get_service_info(service_type, name, timeout=750)
            if info is None:
                return
            addresses = info.parsed_scoped_addresses()
            properties = _decode_properties(info.properties)
            server = _clean_server_name(clean_announced(getattr(info, "server", None)))
            instance = clean_announced(name.removesuffix(f".{service_type}"), MAX_VALUE_LENGTH)
            candidates = _friendly_candidates(service_type, name, properties)
            ipv4 = [ip for ip in addresses if ":" not in ip]
            ipv6 = [ip for ip in addresses if ":" in ip]
            for ip in ipv4:
                with self.lock:
                    result = self.results[ip]
                    result["mdns_services"].add(service_type)
                    if len(result["service_names"]) < MAX_ITEMS:
                        result["service_names"].add(instance)
                    for key, value in properties.items():
                        if len(result["properties"]) < MAX_ITEMS:
                            result["properties"].setdefault(key, value)
                    details = result["properties_by_service"].setdefault(service_type, {})
                    for key, value in properties.items():
                        if key in details or len(details) < MAX_ITEMS:
                            details[key] = value
                    if server and not result["server_name"]:
                        result["server_name"] = server
                    if len(result["friendly"]) < MAX_ITEMS:
                        result["friendly"].extend(candidates)
                    for addr in ipv6:
                        if addr not in result["ipv6"] and len(result["ipv6"]) < MAX_ITEMS:
                            result["ipv6"].append(addr)
        except Exception:
            logger.debug("Could not resolve mDNS service %s", name, exc_info=True)

    def update_service(self, zeroconf, service_type: str, name: str) -> None:
        self.add_service(zeroconf, service_type, name)

    def remove_service(self, zeroconf, service_type: str, name: str) -> None:
        return


def _finalize(observation: dict) -> dict:
    by_service = observation["properties_by_service"]
    model = None
    for service_type in sorted(by_service, key=lambda st: (_service_rank(st), st)):
        model = _model_from_properties(by_service[service_type])
        if model:
            break
    ordered = sorted(enumerate(observation["friendly"]), key=lambda item: (item[1][0], item[0]))
    friendly: list[str] = []
    seen: set[str] = set()
    for _idx, (_rank, value) in ordered:
        if value.lower() not in seen:
            seen.add(value.lower())
            friendly.append(value)
    out = {k: v for k, v in observation.items() if k != "friendly"}
    out.update(
        mdns_services=sorted(observation["mdns_services"]),
        service_names=sorted(observation["service_names"]),
        model=model,
        friendly_names=friendly,
        ipv6=sorted(observation["ipv6"]),
    )
    return out


def discover(timeout: float = config.MDNS_DISCOVERY_TIMEOUT_SECONDS) -> dict[str, dict]:
    """Return mDNS observations keyed by IPv4 address."""
    try:
        from zeroconf import ServiceBrowser, Zeroconf
    except ImportError:
        logger.warning("zeroconf is not installed; mDNS discovery is unavailable")
        return {}

    raw_results: dict[str, dict] = defaultdict(_new_observation)
    lock = threading.Lock()
    zeroconf = None
    browsers: list = []
    executor = ThreadPoolExecutor(max_workers=MAX_RESOLVE_WORKERS, thread_name_prefix="mdns-resolve")
    listener = None
    try:
        zeroconf = Zeroconf()
        listener = _Listener(zeroconf, raw_results, lock, executor)
        browsers = [ServiceBrowser(zeroconf, service_type, listener) for service_type in SERVICE_TYPES]
        time.sleep(max(0.05, timeout))
    except OSError as error:
        logger.warning("mDNS discovery could not bind to the local network: %s", error)
    finally:
        if listener is not None:
            wait(list(listener.futures), timeout=RESOLVE_DRAIN_SECONDS)
        for browser in browsers:
            browser.cancel()
        executor.shutdown(wait=False, cancel_futures=True)
        if zeroconf is not None:
            zeroconf.close()

    with lock:
        return {ip: _finalize(observation) for ip, observation in raw_results.items()}
