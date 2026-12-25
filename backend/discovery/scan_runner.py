"""Orchestrate multi-source LAN discovery, fingerprinting, persistence, and alerts."""
from __future__ import annotations

import ipaddress
import json
import logging
import secrets
import threading
import time
from typing import Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address

from backend import config, quarantine
from backend.activity import record_event
from backend.db import models
from backend.discovery.arp_scanner import detect_local_subnet
from backend.discovery.arp_scanner import scan as arp_scan
from backend.discovery.device_fingerprint import fingerprint_device
from backend.discovery.mdns_scanner import discover as mdns_discover
from backend.discovery.neighbor_scanner import STATE_RANK
from backend.discovery.neighbor_scanner import scan as neighbor_scan
from backend.monitor.trust_scoring import refresh_device_trust
from backend.discovery.oui_lookup import RANDOMIZED_LABEL, is_placeholder_vendor
from backend.discovery.ssdp_scanner import discover as ssdp_discover
from backend.insights.naming import compute_display_name, type_words, with_article

logger = logging.getLogger("homeradar.scan_runner")

# Only one scan may write at a time (periodic loop vs. POST /api/scan).
_SCAN_LOCK = threading.Lock()
_scan_counter = 0
# First scan of an empty database: summarize instead of one alert per device.
FIRST_SCAN_SUMMARY_MIN = 3

# One machine can answer for every free address with an invented MAC. After the first
# scan only so many new devices are taken in per scan, fewer while a flood goes on.
MAX_NEW_PER_SCAN = 30
MAX_NEW_PER_SCAN_IN_FLOOD = 5
FLOOD_NEW_PER_DAY = 200
FLOOD_TITLE = "Many unknown devices appeared at once"
FLOOD_DESCRIPTION = (
    "Home Radar found more new devices in one scan than a home normally gets, so it is "
    "adding them a few at a time. A real new device can take an hour or more to appear in "
    "your list. One device pretending to be many can cause this. If "
    "you do not have a lot of visitors, change your Wi-Fi password."
)
FLOOD_HOLD_NOTE = "New devices that are not in your list yet have no internet, because you approve new devices first."
# New devices that are not stored yet, by MAC address: when they joined the queue, a random
# place among those that joined with them, when they were last seen, and their addresses.
# Only changed by the one scan that is running.
_waiting: dict[str, dict[str, Any]] = {}
KEEP_WAITING_SCANS = 3  # a device can miss a scan without losing its place


class ScanBusyError(RuntimeError):
    """Another scan is running and enough callers are already waiting for it."""


# A person pressing "Scan" while the periodic scan runs just waits for it (seconds). Only
# a couple may wait, so a stuck scan can never use up the server's request threads.
_waiting_callers = threading.BoundedSemaphore(2)
SCAN_WAIT_SECONDS = 25.0

# Monotonic time since when no scan has finished; None while no scan loop is running.
_quiet_since: float | None = None
STALLED_AFTER_INTERVALS = 5


def watch_for_stalls(running: bool = True) -> None:
    """Called when the periodic scan loop starts and stops, so a stuck scan can be reported."""
    global _quiet_since
    _quiet_since = time.monotonic() if running else None


def scans_stalled() -> bool:
    """True when the loop is running but no scan has finished for several intervals."""
    limit = max(300.0, STALLED_AFTER_INTERVALS * float(config.ARP_SCAN_INTERVAL_SECONDS))
    return _quiet_since is not None and time.monotonic() - _quiet_since > limit

# Higher wins when sources disagree about a MAC's current IP.
SOURCE_PRIORITY = {"arp": 3, "active_neighbor": 2, "neighbor_cache": 1}
# Neighbor states ranked below this (STALE, NOARP) only say the device was here once.
_ANSWERED_NOW = STATE_RANK["DELAY"]


def _run_source(name: str, function):
    try:
        return function()
    except Exception:
        logger.exception("%s discovery failed", name)
        return {} if name in {"mDNS", "SSDP"} else []


def _merge_observation(target: dict, incoming: dict) -> None:
    for key in ("mdns_services", "service_names", "ssdp_types", "friendly_names", "ipv6"):
        if incoming.get(key):
            merged = set(target.get(key, [])) | set(incoming[key])
            # friendly_names is priority-ordered; keep first-seen order.
            target[key] = (
                list(dict.fromkeys([*target.get(key, []), *incoming[key]]))
                if key == "friendly_names"
                else sorted(merged)
            )
    if incoming.get("properties"):
        for prop_key, prop_value in incoming["properties"].items():
            target.setdefault("properties", {}).setdefault(prop_key, prop_value)
    if incoming.get("properties_by_service"):
        target.setdefault("properties_by_service", {}).update(incoming["properties_by_service"])
    for key in (
        "model", "server", "usn", "location", "server_name", "friendly_name",
        "manufacturer", "model_name", "model_number", "device_type",
        "ssdp_description",
    ):
        if incoming.get(key) and not target.get(key):
            target[key] = incoming[key]


def _candidate_rank(host: dict, default_source: str) -> tuple[int, int]:
    source = str(host.get("source") or default_source)
    return (
        SOURCE_PRIORITY.get(source, 0),
        STATE_RANK.get(str(host.get("state") or ""), 2),
    )


def _in_networks(ip: str, networks: list) -> bool:
    if not networks:
        return True
    try:
        address = ip_address(ip)
    except ValueError:
        return False
    return any(address in network for network in networks)


def merge_discovery_results(
    arp_hosts: list[dict],
    neighbor_hosts: list[dict],
    mdns_results: dict[str, dict],
    ssdp_results: dict[str, dict],
    networks: list | None = None,
) -> list[dict]:
    """Combine discovery sources into fingerprintable hosts.

    MAC address remains the stable identity. When sources disagree on a MAC's IP
    the best source wins (ARP > active neighbor probe > OS neighbor cache, and a
    REACHABLE neighbor beats a STALE one). Every candidate IP is remembered so
    mDNS/SSDP observations attach no matter which address they answered from.

    One address belongs to one device. When two MACs claim it, the best source wins the
    same way and only the winner carries it. A device left with nothing but an old cache
    entry for an address somebody else now has is not here any more and is dropped; one
    that did answer just now is kept, without an address.
    Hosts outside ``networks`` (Docker/VPN/other interfaces) are dropped.
    """
    by_mac: dict[str, dict] = {}
    ranks: dict[str, dict[str, tuple[int, int]]] = {}  # mac -> ip -> best evidence
    claims: dict[str, tuple[tuple[int, int], str]] = {}  # ip -> (rank, mac)

    for default_source, hosts in (("arp", arp_hosts), ("neighbor_cache", neighbor_hosts)):
        for host in hosts:
            mac = str(host.get("mac", "")).upper()
            ip = host.get("ip")
            if not mac or not ip or not _in_networks(str(ip), networks or []):
                continue
            source_name = str(host.get("source") or default_source)
            rank = _candidate_rank(host, default_source)
            entry = by_mac.setdefault(
                mac, {"ip": ip, "mac": mac, "observation": {"sources": []}}
            )
            entry["observation"]["sources"] = sorted(
                set(entry["observation"]["sources"]) | {source_name}
            )
            seen = ranks.setdefault(mac, {})
            seen[ip] = max(rank, seen.get(ip, rank))
            # The MAC breaks a tie, so the answer never depends on who replied first.
            if ip not in claims or (rank, mac) > claims[ip]:
                claims[ip] = (rank, mac)

    for source_name, observations in (("mdns", mdns_results), ("ssdp", ssdp_results)):
        for ip, observation in observations.items():
            claim = claims.get(ip)
            if claim is None:
                logger.debug("Skipping %s-only host %s because no MAC address is known", source_name, ip)
                continue
            target = by_mac[claim[1]]["observation"]
            target["sources"] = sorted(set(target["sources"]) | {source_name})
            _merge_observation(target, observation)

    hosts = []
    for mac, entry in by_mac.items():
        own = {ip: rank for ip, rank in ranks[mac].items() if claims[ip][1] == mac}
        if own:
            entry["ip"] = max(own, key=lambda ip: own[ip])
        elif max(rank[1] for rank in ranks[mac].values()) >= _ANSWERED_NOW:
            entry["ip"] = None
        else:
            logger.debug("Dropping %s: its last known address belongs to another device now", mac)
            continue
        if len(ranks[mac]) > 1:
            entry["ips"] = sorted(ranks[mac], key=ip_address)
        hosts.append(entry)
    return sorted(hosts, key=_address_order)


def _address_order(item: dict) -> tuple:
    """Sort key: by address, then devices without one."""
    return (item["ip"] is None, ip_address(item["ip"] or "0.0.0.0"), item["mac"])  # nosec B104


def _lan_networks() -> list:
    try:
        subnet = config.LAN_SUBNET if config.LAN_SUBNET != "auto" else detect_local_subnet()
        return [ipaddress.ip_network(subnet, strict=False)] if subnet else []
    except Exception:  # detection failure or bad config: do not filter
        return []


def _discover_hosts(*, full_sweep: bool = True) -> list[dict]:
    subnet = None if config.LAN_SUBNET == "auto" else config.LAN_SUBNET
    arp_kwargs: dict[str, Any] = {"subnet": subnet}
    if not full_sweep:
        arp_kwargs["sweep"] = False  # presence tick: neighbor cache + one ARP broadcast
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {
            "ARP": pool.submit(_run_source, "ARP", lambda: arp_scan(**arp_kwargs)),
            "neighbors": pool.submit(_run_source, "neighbors", neighbor_scan),
            "mDNS": pool.submit(_run_source, "mDNS", mdns_discover),
            "SSDP": pool.submit(_run_source, "SSDP", ssdp_discover),
        }
        results = {name: future.result() for name, future in futures.items()}

    hosts = merge_discovery_results(
        results["ARP"],
        results["neighbors"],
        results["mDNS"],
        results["SSDP"],
        networks=_lan_networks(),
    )
    logger.info(
        "Discovery found %d host(s): ARP=%d neighbor=%d mDNS=%d SSDP=%d",
        len(hosts),
        len(results["ARP"]),
        len(results["neighbors"]),
        len(results["mDNS"]),
        len(results["SSDP"]),
    )
    return hosts


def _fingerprint_hosts(hosts: list[dict]) -> list[dict]:
    if not hosts:
        return []
    workers = max(1, min(config.MAX_FINGERPRINT_WORKERS, len(hosts)))
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(
                fingerprint_device,
                host["ip"],
                host["mac"],
                host["observation"],
            ): host
            for host in hosts
        }
        for future in as_completed(futures):
            host = futures[future]
            try:
                results.append(future.result())
            except Exception:
                logger.exception("Fingerprinting failed for %s", host["ip"])
    return sorted(results, key=_address_order)


def _json_list(value) -> list:
    try:
        loaded = json.loads(value or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return loaded if isinstance(loaded, list) else []


def _needs_full_fingerprint(row, host: dict, now: datetime) -> bool:
    """Port-scan only new devices, moved devices, and devices not scanned recently."""
    if row is None:
        return True
    if row["ip"] != host["ip"]:
        return True
    stamp = row["last_fingerprinted_at"]
    if not stamp:
        return True
    try:
        last = datetime.fromisoformat(stamp)
    except ValueError:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return now - last >= timedelta(hours=config.FINGERPRINT_INTERVAL_HOURS)


def _prior_from_row(row) -> dict:
    return {
        "hostname": row["hostname"],
        "device_type": row["device_type"],
        "confidence": row["fingerprint_confidence"],
        "open_ports": _json_list(row["open_ports"]),
        "services": _json_list(row["services"]),
        "discovery_sources": _json_list(row["discovery_sources"]),
    }


def clean_legacy_vendors(conn) -> int:
    """Blank the old 'Private / randomized MAC' vendor and flag those rows as randomized."""
    cur = conn.execute(
        "UPDATE devices SET vendor = NULL, mac_randomized = 1 WHERE vendor = ?",
        (RANDOMIZED_LABEL,),
    )
    return cur.rowcount or 0


# Higher wins; a weaker source (e.g. reverse DNS on a presence tick when mDNS stayed
# silent) must not overwrite a better stored name (e.g. a Cast name).
NAME_SOURCE_RANK = {"cast": 5, "ssdp": 4, "mdns": 3, "mdns_host": 2, "hostname": 1}
# Names from mDNS are filed under whatever address the announcement mentions, so any
# device can announce one for another. (An SSDP name is read from the device itself.)
_UNPROVEN_NAME_SOURCES = {"cast", "mdns", "mdns_host"}


def _note_new_name(conn, device_id: int, name: str, now_iso: str) -> None:
    """One timeline entry per new name, not one per scan."""
    detail = f"This device now calls itself {name}. Rename it if that is right."
    known = conn.execute(
        "SELECT 1 FROM events WHERE device_id = ? AND event_type = 'name_announced'"
        " AND (detail = ? OR created_at > ?) LIMIT 1",
        (device_id, detail, (datetime.fromisoformat(now_iso) - timedelta(days=1)).isoformat()),
    ).fetchone()
    if known is None:
        record_event(conn, "name_announced", detail, device_id=device_id, created_at=now_iso)


def _hold_waiting(listed: set[str]) -> None:
    """Tell the DNS filter where new devices wait. ``listed``: addresses at which this scan
    found a stored device; the state of that device counts there."""
    quarantine.hold_unlisted({ip for entry in _waiting.values() for ip in entry["ips"]} - listed)


def _limit_new_devices(conn, hosts: list[dict], known: set[str]) -> tuple[list[dict], bool]:
    """Leave new devices beyond the per-scan limit for later. Returns (hosts, limit was hit).

    The longest waiting go first, in random order among equals. Sorting by address would let
    a device hide behind invented ones at lower addresses for ever.
    """
    for mac, entry in list(_waiting.items()):
        if mac in known or _scan_counter - entry["seen"] > KEEP_WAITING_SCANS:
            del _waiting[mac]
    new = [host for host in hosts if host["mac"] not in known]
    for host in new:
        entry = _waiting.setdefault(host["mac"], {"place": (_scan_counter, secrets.randbits(32))})
        entry.update(seen=_scan_counter, ips={host["ip"], *host.get("ips", ())} - {None})
    _hold_waiting({host["ip"] for host in hosts if host["mac"] in known})
    day_ago = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    recent = conn.execute(
        "SELECT COUNT(*) FROM devices WHERE is_authorized = 0 AND custom_name IS NULL AND first_seen > ?",
        (day_ago,),
    ).fetchone()[0]
    limit = MAX_NEW_PER_SCAN_IN_FLOOD if recent >= FLOOD_NEW_PER_DAY else MAX_NEW_PER_SCAN
    if len(new) <= limit:
        return hosts, False
    new.sort(key=lambda host: _waiting[host["mac"]]["place"])
    later = {host["mac"] for host in new[limit:]}
    return [host for host in hosts if host["mac"] not in later], True


def _store_extras(conn, device_id: int, info: dict, now_iso: str) -> None:
    """Persist Group E naming/identity columns next to the base device upsert."""
    stored = conn.execute(
        "SELECT friendly_name, name_source, is_authorized FROM devices WHERE id = ?", (device_id,)
    ).fetchone()
    if (
        stored is not None
        and stored["friendly_name"]
        and NAME_SOURCE_RANK.get(str(info.get("name_source")), 0)
        < NAME_SOURCE_RANK.get(str(stored["name_source"]), 0)
    ):
        info = {**info, "friendly_name": None, "name_source": None}
    elif (
        stored is not None
        and stored["is_authorized"] == 1
        and stored["friendly_name"]
        and info.get("friendly_name")
        and info["friendly_name"] != stored["friendly_name"]
        and info.get("name_source") in _UNPROVEN_NAME_SOURCES
    ):
        # The family approved this device under a name: keep it, and mention the new one.
        _note_new_name(conn, device_id, info["friendly_name"], now_iso)
        info = {**info, "friendly_name": None, "name_source": None}
    conn.execute(
        """UPDATE devices SET
               friendly_name = COALESCE(?, friendly_name),
               name_source = CASE WHEN ? IS NULL THEN name_source ELSE ? END,
               mac_randomized = ?,
               brand = COALESCE(?, brand),
               product_family = COALESCE(?, product_family),
               last_fingerprinted_at = CASE WHEN ? THEN ? ELSE last_fingerprinted_at END
           WHERE id = ?""",
        (
            info.get("friendly_name"),
            info.get("friendly_name"),
            info.get("name_source"),
            1 if info.get("mac_randomized") else 0,
            info.get("brand"),
            info.get("product_family"),
            1 if info.get("full_scan", True) else 0,
            now_iso,
            device_id,
        ),
    )
    if is_placeholder_vendor(info.get("vendor")):
        conn.execute(
            "UPDATE devices SET vendor = NULL WHERE id = ? AND vendor = ?",
            (device_id, RANDOMIZED_LABEL),
        )


@contextmanager
def _exclusive_scan(wait: bool):
    if wait:
        _SCAN_LOCK.acquire()
    elif not _SCAN_LOCK.acquire(blocking=False):
        if not _waiting_callers.acquire(blocking=False):
            raise ScanBusyError
        try:
            if not _SCAN_LOCK.acquire(timeout=SCAN_WAIT_SECONDS):
                raise ScanBusyError
        finally:
            _waiting_callers.release()
    try:
        yield
    finally:
        _SCAN_LOCK.release()


def run_discovery_scan(conn, *, force_full: bool = False, wait: bool = True) -> list[dict]:
    """Perform one discovery pass and return fingerprinted devices.

    Scans are serialized; with ``wait=False`` a caller waits only briefly for a running
    scan and gets ``ScanBusyError`` instead of queueing without limit. Known devices get a cheap presence refresh; port
    scanning runs only for new/moved devices or when the slow fingerprint
    interval has elapsed (or ``force_full``). In a demo with the sample household it
    does nothing: the network around the demo belongs to someone else.
    """
    global _scan_counter, _quiet_since
    if config.simulated_home():
        return []
    with _exclusive_scan(wait):
        _scan_counter += 1
        known_count = conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]
        full_sweep = force_full or known_count == 0 or (_scan_counter - 1) % config.FULL_SWEEP_EVERY_N_SCANS == 0
        hosts = _discover_hosts(full_sweep=full_sweep)

        now = datetime.now(timezone.utc)
        rows = {
            row["mac"]: row
            for row in conn.execute(
                "SELECT id, mac, ip, hostname, device_type, fingerprint_confidence, open_ports,"
                " services, discovery_sources, last_fingerprinted_at, friendly_name, vendor"
                " FROM devices"
            ).fetchall()
        }
        flooded = False
        if known_count:
            hosts, flooded = _limit_new_devices(conn, hosts, set(rows))
        for host in hosts:
            row = rows.get(host["mac"])
            full = force_full or _needs_full_fingerprint(row, host, now)
            host["observation"]["full_scan"] = full
            if row is not None:
                host["observation"]["prior"] = _prior_from_row(row)
        results = _fingerprint_hosts(hosts)

        clean_legacy_vendors(conn)
        first_run = known_count == 0
        created: list[dict] = []
        now_iso = now.isoformat()
        for info in results:
            is_new = info["mac"] not in rows
            conn.execute("SAVEPOINT discovery_device")
            try:
                device_id = models.upsert_device(
                    conn,
                    mac=info["mac"],
                    ip=info["ip"],
                    hostname=info["hostname"],
                    vendor=info["vendor"],
                    model=info["model"],
                    device_type=info["device_type"],
                    confidence=info["confidence"],
                    open_ports=info["open_ports"],
                    services=info["services"],
                    discovery_sources=info["discovery_sources"],
                    fingerprint=info["fingerprint"],
                )
                _store_extras(conn, device_id, info, now_iso)
                refresh_device_trust(conn, device_id)
                conn.execute("RELEASE SAVEPOINT discovery_device")
            except Exception:
                logger.exception("Could not store device %s", info.get("mac"))
                conn.execute("ROLLBACK TO SAVEPOINT discovery_device")
                conn.execute("RELEASE SAVEPOINT discovery_device")
                continue
            info["id"] = device_id
            if is_new:
                created.append(info)

        if first_run and len(created) >= FIRST_SCAN_SUMMARY_MIN:
            create_first_scan_summary(conn, created)
        else:
            for info in created:
                lookalike = _find_rotation_candidate(conn, info)
                create_new_device_alert(conn, info["id"], info, rotation_hint=lookalike)

        if flooded:
            create_flood_alert(conn)

        # Commit before the scan lock is released: under WAL a waiting scan on
        # another connection reads the last *committed* state, so without this it
        # would not see the devices stored above and would announce them again.
        conn.commit()
        for info in created:
            _waiting.pop(info["mac"], None)  # from here on the stored device decides
        _hold_waiting({info["ip"] for info in results if "id" in info})
        if _quiet_since is not None:
            _quiet_since = time.monotonic()

    return results


ROTATION_AWAY_SCANS = 5


def _find_rotation_candidate(conn, info: dict) -> str | None:
    """Name of a known private-address device that announces the same name as this new one
    and has been away for a while, so it may be the same device with a new address.

    The name is only a hint: anyone can copy it, and the alert says so.
    """
    name = info.get("friendly_name")
    if not info.get("mac_randomized") or not name:
        return None
    away_since = datetime.now(timezone.utc) - timedelta(
        seconds=ROTATION_AWAY_SCANS * config.ARP_SCAN_INTERVAL_SECONDS
    )
    row = conn.execute(
        """SELECT * FROM devices
           WHERE mac != ? AND mac_randomized = 1 AND last_seen < ?
             AND (friendly_name = ? OR hostname = ?)
           ORDER BY last_seen DESC LIMIT 1""",
        (info["mac"], away_since.isoformat(), name, name),
    ).fetchone()
    return compute_display_name(dict(row)) if row else None


def create_flood_alert(conn) -> None:
    """One open alert for the whole flood, not one per scan."""
    sentences = [FLOOD_DESCRIPTION]
    if quarantine.get_mode(conn) == "block":
        sentences.append(FLOOD_HOLD_NOTE)
    models.create_alert_once(
        conn, None, "warning", FLOOD_TITLE, " ".join(sentences), alert_key="new-device-flood"
    )


def create_first_scan_summary(conn, devices: list[dict]) -> int:
    """One info alert instead of N warnings when the network is first learned."""
    count = len(devices)
    noun = "device" if count == 1 else "devices"
    return models.create_alert(
        conn,
        device_id=None,
        severity="info",
        title=f"Home Radar found {count} {noun} on your network",
        description=(
            f"Home Radar found {count} {noun} on your network. Review the list and "
            "approve the ones you recognize. From now on you'll get an alert when a new device joins."
        ),
    )


def create_new_device_alert(
    conn, device_id: int, info: dict, note: str = "", rotation_hint: str | None = None
) -> int:
    label = compute_display_name(info)
    kind = info.get("device_type") or "unknown"
    if kind == "unknown":
        classified = "and could not be identified yet"
    else:
        classified = f"and looks like {with_article(type_words(kind))}"
        if info.get("confidence"):
            classified += f" ({round(info['confidence'] * 100)}% sure)"
    where = f"at {info['ip']} ({info['mac']})" if info.get("ip") else f"({info['mac']})"
    description = f"{label} joined the network {where} {classified}."
    severity = "warning"
    if info.get("mac_randomized"):
        severity = "info"
        description += " It uses a private (randomized) Wi-Fi address, which phones and laptops do by default."
        if rotation_hint:
            description += (
                f" It uses the same name as {rotation_hint}, but names can be copied, so check that "
                "device before you approve this one."
            )
    title, description = quarantine.new_device_alert_text(conn, device_id, label, description)  # Group C: family
    let_in_as_router = kind == "router" and quarantine.get_mode(conn) != "off"
    if title != quarantine.NEW_DEVICE_TITLE or let_in_as_router:
        severity = "warning"  # a device held for approval always needs the household's attention
    return models.create_alert(
        conn,
        device_id=device_id,
        severity=severity,
        title=title,
        description=f"{description} {note}".strip(),
    )
