"""The household as the DNS proxy sees it: devices, rules and settings, read in one go.

A lookup never touches the database. Every couple of seconds, or right after somebody
changed a rule, ``read_snapshot`` loads everything the decision needs with a fixed number
of queries, however many devices there are.
"""
from __future__ import annotations

import ipaddress
import json
import time
from dataclasses import dataclass, field
from typing import Any

from backend import config, features, quarantine
from backend.db import models
from backend.dns import hooks, safesearch
from backend.dns.category_lists import all_device_modes


def normalize_custom_records(custom_records: str | None) -> dict[str, str]:
    """Parse the household's custom DNS records into {lowercase name: ip}.

    Keys are case-insensitive and may be written with a trailing dot; entries
    whose value is not an IP address are ignored.
    """
    if not custom_records:
        return {}
    try:
        records = json.loads(custom_records)
    except (TypeError, ValueError):
        return {}
    if not isinstance(records, dict):
        return {}
    normalized: dict[str, str] = {}
    for name, value in records.items():
        if not isinstance(name, str) or not isinstance(value, str):
            continue
        key = name.strip().lower().rstrip(".")
        try:
            ipaddress.ip_address(value.strip())
        except ValueError:
            continue
        if key:
            normalized[key] = value.strip()
    return normalized


@dataclass
class Snapshot:
    """What the fast path needs to decide a lookup, loaded once per few seconds."""
    settings: dict
    devices: list
    devices_by_ip: dict
    policies: dict
    modes: dict
    custom: dict
    quarantined: frozenset = frozenset()  # device ids waiting for approval (Group C)
    held: frozenset = frozenset()  # addresses of new devices that are not in the list yet
    safesearch: dict = field(default_factory=dict)  # {device id: its own (SafeSearch, YouTube level)}
    extras: dict[str, Any] = field(default_factory=dict)  # {feature: what its DnsHooks.load returned}
    expires: float = 0.0
    invalidated: bool = False


def read_snapshot(conn) -> Snapshot:
    """The household's devices, rules and settings as a lookup sees them right now."""
    settings = models.get_settings(conn)
    devices = models.list_devices(conn)
    try:
        waiting = frozenset(
            row["device_id"] for row in conn.execute(
                "SELECT device_id FROM device_quarantine WHERE quarantined = 1"
            ).fetchall()
        )
    except Exception:
        waiting = frozenset()
    policies = models.get_device_policies(conn)
    if hooks.policies:
        # A feature may make a rule for a device nobody made one for.
        policies = {device["id"]: policies.get(device["id"]) or models.no_policy(device["id"]) for device in devices}
        features.shape_policies(conn, policies)
    return Snapshot(
        settings=settings,
        devices=devices,
        devices_by_ip=models.devices_by_ip(devices),
        policies=policies,
        modes=all_device_modes(conn),
        quarantined=waiting,
        held=quarantine.held_addresses(conn),
        safesearch=safesearch.device_overrides(conn),
        extras=features.load_extras(conn) if hooks.load else {},
        custom=normalize_custom_records(settings.get("custom_dns_records")),
        expires=time.monotonic() + config.DNS_SNAPSHOT_TTL_SECONDS,
    )
