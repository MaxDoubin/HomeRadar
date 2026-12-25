"""Multi-signal device fingerprinting for consumer and smart-home networks.

No single signal is trustworthy enough to identify a device. Home Radar combines
vendor, reverse DNS, open ports, mDNS services, SSDP device types, advertised model
names, and discovery source into a scored classification with human-readable evidence.
"""
from __future__ import annotations

import re
import socket
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Iterable

from backend import config
from backend.insights.naming import clean_announced
from backend.discovery.naming import best_friendly_name, is_junk_hostname
from backend.discovery.oui_lookup import is_randomized_mac, lookup_vendor
from backend.discovery.port_scanner import scan_ports
from backend.discovery.classifier_data import (  # noqa: F401  (tables re-exported)
    CATEGORY_PRIORITY,
    CLASS_RAW_CAP,
    CLASS_WEIGHT,
    MOBILE_HINT_PATTERNS,
    MOBILE_HINT_SERVICES,
    NAME_RULES as _NAME_RULES,
    PORT_RULES as _PORT_RULES,
    SERVICE_RULES as _SERVICE_RULES,
    SSDP_RULES as _SSDP_RULES,
    TV_MAKERS,
    VENDOR_INFO,
    compile_pattern,
    normalize_vendor,
    tokenize,
)

_MODEL_KEYS = ("model", "modelname", "md", "am", "ty", "product")


# Reverse DNS cannot be interrupted, so it runs in a small shared pool and the
# caller only waits a bounded time; a slow resolver can no longer stall a scan.
_RDNS_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="homeradar-rdns")
RDNS_TIMEOUT_SECONDS = 1.5
MAX_HOSTNAME = 253
# A device's list of services: enough for any real one, too little to fill a disk.
MAX_SERVICES = 64
MAX_SERVICE_LENGTH = 128


def _reverse_lookup(ip: str) -> str | None:
    try:
        return socket.gethostbyaddr(ip)[0]
    except (socket.herror, socket.gaierror, OSError):
        return None


def lookup_hostname(ip: str) -> str | None:
    """Reverse-DNS name for ``ip`` within a short deadline; junk names are dropped."""
    try:
        name = _RDNS_POOL.submit(_reverse_lookup, ip).result(timeout=RDNS_TIMEOUT_SECONDS)
    except FutureTimeout:
        return None
    return None if is_junk_hostname(name) else clean_announced(name, MAX_HOSTNAME) or None



class _Collector:
    """Accumulates weighted, class-tagged evidence per device category."""

    def __init__(self) -> None:
        self.scores: dict[str, float] = defaultdict(float)
        self.evidence: dict[str, list[str]] = defaultdict(list)
        self.classes: dict[str, set[str]] = defaultdict(set)
        self.used: dict[tuple[str, str], int] = defaultdict(int)
        self.hits: list[tuple[str, str, int, str | None, str | None]] = []

    def add(
        self,
        category: str,
        points: int,
        klass: str,
        reason: str,
        brand: str | None = None,
        family: str | None = None,
    ) -> None:
        room = CLASS_RAW_CAP - self.used[(category, klass)]
        granted = min(points, room)
        if granted <= 0:
            return
        self.used[(category, klass)] += granted
        self.scores[category] += granted * CLASS_WEIGHT[klass]
        self.classes[category].add(klass)
        if reason not in self.evidence[category]:
            self.evidence[category].append(reason)
        self.hits.append((category, klass, granted, brand, family))


def _fields(*values: str | None) -> list[list[str]]:
    fields = [tokenize(value) for value in values if value]
    return [tokens for tokens in fields if tokens]


def _apply_rules(
    fields: list[list[str]],
    rules: Iterable[tuple],
    source: str,
    klass: str,
    collector: _Collector,
) -> None:
    """Apply token-pattern rules; each rule scores at most once."""
    for patterns, category, points, brand, family in rules:
        for pattern_text in patterns:
            pattern = compile_pattern(pattern_text)
            if any(pattern.matches(tokens) for tokens in fields):
                collector.add(
                    category, points, klass, f"{source}: {pattern.label()}", brand, family
                )
                break


def _apply_service_rules(
    services: list[str], rules: Iterable[tuple], collector: _Collector
) -> None:
    for patterns, category, points, brand, family in rules:
        matched = next(
            (p for p in patterns if any(p in service for service in services)), None
        )
        if matched:
            collector.add(category, points, "mdns", f"mDNS: {matched}", brand, family)


def _priority(category: str) -> int:
    try:
        return CATEGORY_PRIORITY.index(category)
    except ValueError:
        return len(CATEGORY_PRIORITY)


def classify_details(
    vendor: str | None,
    hostname: str | None,
    open_ports: list[int],
    *,
    mdns_services: list[str] | None = None,
    service_names: list[str] | None = None,
    ssdp_types: list[str] | None = None,
    ssdp_server: str | None = None,
    model: str | None = None,
    friendly_name: str | None = None,
    ssdp_model: str | None = None,
    ssdp_manufacturer: str | None = None,
    ssdp_device_type: str | None = None,
    randomized_mac: bool = False,
) -> dict:
    """Return a scored device classification and the evidence behind it."""
    col = _Collector()
    vendor_key = normalize_vendor(vendor)
    manu_key = normalize_vendor(ssdp_manufacturer)
    vendor_brand = VENDOR_INFO[vendor_key][0] if vendor_key else None
    manu_brand = VENDOR_INFO[manu_key][0] if manu_key else None

    name_fields = _fields(hostname, model, friendly_name, *(service_names or []))
    ssdp_fields = _fields(ssdp_server, ssdp_device_type, *(ssdp_types or []))
    services = [s.lower() for s in (mdns_services or []) if s]

    if vendor_key:
        for category, points in VENDOR_INFO[vendor_key][1]:
            col.add(category, points, "vendor", f"vendor: {vendor_brand}", vendor_brand)
    if manu_key:
        for category, points in VENDOR_INFO[manu_key][1]:
            col.add(category, min(points + 2, 12), "ssdp",
                    f"SSDP manufacturer: {manu_brand}", manu_brand)

    _apply_rules(name_fields, _NAME_RULES, "name/model", "name", col)
    _apply_rules(_fields(ssdp_model), _NAME_RULES, "SSDP model", "ssdp", col)
    _apply_service_rules(services, _SERVICE_RULES, col)
    _apply_rules(ssdp_fields, _SSDP_RULES, "SSDP", "ssdp", col)

    # Samsung/LG media renderers are TVs; the renderer type alone is generic.
    tv_maker = next((k for k in (vendor_key, manu_key) if k in TV_MAKERS), None)
    if tv_maker and any("mediarenderer" in tokens for tokens in ssdp_fields):
        col.add("smart_tv", 6, "ssdp", "SSDP: MediaRenderer from TV maker",
                VENDOR_INFO[tv_maker][0])

    port_set = set(open_ports)
    for port in sorted(port_set):
        rule = _PORT_RULES.get(port)
        if rule:
            category, points, service, brand, family = rule
            col.add(category, points, "port", f"port {port}: {service}", brand, family)
    if {139, 445} <= port_set:
        col.add("computer", 5, "port", "ports 139/445: SMB host")
    if {3000, 3001} <= port_set:
        col.add("smart_tv", 4, "port", "ports 3000/3001: LG webOS", "LG", "webOS")
    if 22 in port_set:
        col.add("server", 3, "port", "port 22: SSH")
    if {53, 80} <= port_set or {53, 443} <= port_set:
        col.add("router", 3, "port", "DNS plus web management")
    if {5000, 5001} & port_set and (
        vendor_key == "synology" or any("nas" in tokens for tokens in name_fields)
    ):
        col.add("nas", 8, "port", "NAS management service")

    # The OUI vendor corroborates a rule whose brand matches it (Apple + iPhone name).
    if vendor_brand:
        for category, klass, _pts, brand, _family in list(col.hits):
            if (
                klass != "vendor"
                and brand == vendor_brand
                and "vendor" not in col.classes[category]
            ):
                col.add(category, 2, "vendor", f"vendor: {vendor_brand} (consistent)", brand)

    if not col.scores and randomized_mac:
        hint_patterns = [compile_pattern(p) for p in MOBILE_HINT_PATTERNS]
        if any(p.matches(tokens) for tokens in name_fields for p in hint_patterns):
            col.add("phone", 6, "name", "randomized MAC with mobile-looking name")
        elif any(hint in s for hint in MOBILE_HINT_SERVICES for s in services):
            col.add("phone", 5, "mdns", "randomized MAC with mobile mDNS service")

    fallback_brand = vendor_brand or manu_brand
    if not col.scores:
        return {
            "device_type": "unknown", "confidence": 0.0, "evidence": [], "scores": {},
            "brand": fallback_brand, "product_family": None,
        }

    ranked = sorted(col.scores.items(), key=lambda item: (-round(item[1], 4), _priority(item[0])))
    category, top_score = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
    confidence = min(0.99, 0.35 + top_score * 0.035 + (top_score - runner_up) * 0.015)
    if len(col.classes[category]) < 2:
        confidence = min(confidence, 0.75)

    brand_points: dict[str, int] = defaultdict(int)
    family_points: dict[str, int] = defaultdict(int)
    for hit_category, _klass, points, brand, family in col.hits:
        if hit_category != category:
            continue
        if brand:
            brand_points[brand] += points
        if family:
            # Names/models identify the exact product; ports only the family of devices.
            family_points[family] += points + (20 if _klass in ("name", "ssdp") else 0)
    brand_out = max(brand_points, key=lambda b: brand_points[b]) if brand_points else fallback_brand
    family_out = max(family_points, key=lambda f: family_points[f]) if family_points else None

    return {
        "device_type": category,
        "confidence": round(confidence, 2),
        "evidence": col.evidence[category],
        "scores": {name: round(score, 2) for name, score in ranked},
        "brand": brand_out,
        "product_family": family_out,
    }


def classify(vendor: str | None, hostname: str | None, open_ports: list[int]) -> str:
    """Backward-compatible category-only classifier."""
    return classify_details(vendor, hostname, open_ports)["device_type"]


def _clean_service_name(name: str) -> str:
    return re.sub(r"\._[^.]+\._(?:tcp|udp)\.local\.?$", "", name, flags=re.IGNORECASE)


def _advertised_model(observation: dict) -> str | None:
    if observation.get("model"):
        return clean_announced(observation["model"]) or None
    properties = observation.get("properties") or {}
    for key in _MODEL_KEYS:
        if properties.get(key):
            return clean_announced(properties[key]) or None
    return None


def _stable_classification(prior: dict, classification: dict) -> dict:
    """Keep a known type unless the new evidence is clearly stronger (no flapping)."""
    prior_type = prior.get("device_type")
    prior_conf = float(prior.get("confidence") or 0.0)
    new_type = classification["device_type"]
    if not prior_type or prior_type == "unknown" or new_type == prior_type:
        return classification
    if new_type == "unknown" or classification["confidence"] >= prior_conf + 0.1:
        if new_type == "unknown":
            return {**classification, "device_type": prior_type, "confidence": prior_conf}
        return classification
    return {
        **classification,
        "device_type": prior_type,
        "confidence": prior_conf,
        "evidence": [*classification["evidence"], f"kept earlier type {prior_type}"],
    }


def _bounded_services(*groups: Iterable[str]) -> list[str]:
    """The service names in ``groups``, earlier groups first, cut to a fixed size.

    What was stored before is added last, so a list that grew too large in the past
    shrinks on the next scan instead of being carried along for ever.
    """
    kept: dict[str, None] = {}
    for group in groups:
        for value in sorted(set(group)):
            kept.setdefault(str(value)[:MAX_SERVICE_LENGTH])
            if len(kept) >= MAX_SERVICES:
                return sorted(kept)
    return sorted(kept)


def fingerprint_device(ip: str | None, mac: str, observation: dict | None = None) -> dict:
    """Run active and advertised fingerprinting signals for one discovered host.

    ``observation["prior"]`` (stored device row fields) and
    ``observation["full_scan"]`` (default True) let the scan runner skip the
    expensive port scan for already-known devices and accumulate evidence
    across scans instead of replacing it.
    """
    observation = observation or {}
    prior = observation.get("prior") or {}
    # Without an address (another device has it now) there is nothing to look up or scan.
    full_scan = bool(ip) and bool(observation.get("full_scan", True))
    vendor = lookup_vendor(mac)
    randomized = is_randomized_mac(mac)

    if ip and (full_scan or not prior.get("hostname")):
        hostname = lookup_hostname(ip)
    else:
        hostname = None  # stored hostname is kept by the upsert's COALESCE
    known_hostname = hostname or prior.get("hostname")

    service_names = [_clean_service_name(name) for name in observation.get("service_names", [])]
    model = _advertised_model(observation)
    prior_ports = [int(port) for port in prior.get("open_ports") or []]
    if ip and full_scan and config.PORT_SCAN_ENABLED:
        open_ports = scan_ports(ip) or prior_ports  # a sleeping device keeps its ports
    else:
        open_ports = prior_ports
    seen_mdns = observation.get("mdns_services", [])
    prior_services = prior.get("services") or []
    mdns_services = _bounded_services(seen_mdns, prior_services)
    ssdp_types = observation.get("ssdp_types", [])
    friendly_name, name_source = best_friendly_name(observation, known_hostname)

    classification = classify_details(
        vendor,
        known_hostname,
        open_ports,
        mdns_services=[value for value in mdns_services if value.startswith("_")],
        service_names=service_names,
        ssdp_types=ssdp_types,
        ssdp_server=observation.get("server"),
        model=model,
        **_extra_classifier_kwargs(observation, friendly_name, randomized),
    )
    classification = _stable_classification(prior, classification)
    services = _bounded_services(seen_mdns, ssdp_types, prior_services)
    sources = sorted(set(observation.get("sources", ["arp"])) | set(prior.get("discovery_sources") or []))
    return {
        "ip": ip,
        "mac": mac.upper(),
        "vendor": vendor,
        "hostname": hostname,
        "model": model,
        "friendly_name": friendly_name,
        "name_source": name_source,
        "mac_randomized": randomized,
        "brand": classification.get("brand"),
        "product_family": classification.get("product_family"),
        "full_scan": full_scan,
        "open_ports": open_ports,
        "services": services,
        "discovery_sources": sources,
        "device_type": classification["device_type"],
        "confidence": classification["confidence"],
        "fingerprint": {
            "evidence": classification["evidence"],
            "scores": classification["scores"],
            "service_names": service_names,
            "ssdp_server": observation.get("server"),
            "ssdp_usn": observation.get("usn"),
            "randomized_mac": randomized,
            "friendly_name": friendly_name,
        },
    }


def _extra_classifier_kwargs(observation: dict, friendly_name: str | None, randomized: bool) -> dict:
    """Optional classifier inputs derived from the discovery observation."""
    return {
        "friendly_name": friendly_name,
        "ssdp_model": observation.get("model_name"),
        "ssdp_manufacturer": observation.get("manufacturer"),
        "ssdp_device_type": observation.get("device_type"),
        "randomized_mac": randomized,
    }
