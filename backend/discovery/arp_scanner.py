"""Active IPv4 LAN discovery with a privilege-free fallback.

When raw packet access is available, Home Radar sends a conventional ARP
broadcast through Scapy. On locked-down desktop systems it instead primes the
operating system neighbor cache with ordinary UDP traffic and reads the cache
through platform tools. The fallback never needs root, packet-capture access, or
special capabilities.
"""
from __future__ import annotations

import ipaddress
import itertools
import logging
import re
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from backend.discovery.neighbor_scanner import scan as neighbor_scan

logger = logging.getLogger("homeradar.arp_scanner")


_EXCLUDED_IFACE_PREFIXES = ("docker", "br-", "veth", "tun", "tailscale", "wg", "virbr", "lo")
MAX_SWEEP_ADDRESSES = 1024
# Scapy's srp() treats timeout=None as "wait forever" and, with 0, can spin in its
# receive loop when it has raw-socket privileges. Every caller goes through this range.
MIN_ARP_TIMEOUT_SECONDS = 0.2
MAX_ARP_TIMEOUT_SECONDS = 10.0
DEFAULT_ARP_TIMEOUT_SECONDS = 1.0


def arp_timeout(timeout: float | None) -> float:
    """A wait the raw ARP scan can safely use, whatever the caller asked for."""
    try:
        seconds = float(timeout)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return DEFAULT_ARP_TIMEOUT_SECONDS
    if seconds != seconds:  # NaN
        return DEFAULT_ARP_TIMEOUT_SECONDS
    return max(MIN_ARP_TIMEOUT_SECONDS, min(seconds, MAX_ARP_TIMEOUT_SECONDS))


def _run_ip(*args: str) -> str | None:
    try:
        completed = subprocess.run(
            ("ip", *args), capture_output=True, text=True, timeout=2, check=False
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None
    return completed.stdout if completed.returncode == 0 else None


def _default_route_source() -> str | None:
    out = _run_ip("-o", "-4", "route", "get", "1.1.1.1")
    if not out:
        return None
    match = re.search(r"\bsrc\s+(\d+\.\d+\.\d+\.\d+)", out)
    return match.group(1) if match else None


def default_route_iface() -> str | None:
    """Name of the interface used to reach the internet, if discoverable."""
    out = _run_ip("-o", "-4", "route", "get", "1.1.1.1")
    match = re.search(r"\bdev\s+(\S+)", out or "")
    return match.group(1) if match else None


def detect_local_subnet() -> str | None:
    """Detect the primary IPv4 subnet, preferring the default-route interface."""
    addr_out = _run_ip("-o", "-4", "addr", "show", "scope", "global")
    if addr_out:
        entries = re.findall(
            r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+/\d+)", addr_out, re.MULTILINE
        )
        if not entries:
            entries = [
                ("", cidr) for cidr in re.findall(r"\binet\s+(\d+\.\d+\.\d+\.\d+/\d+)", addr_out)
            ]
        try:
            src = _default_route_source()
            if src:
                for _iface, cidr in entries:
                    if cidr.split("/")[0] == src:
                        return str(ipaddress.ip_interface(cidr).network)
            for iface, cidr in entries:
                if not iface.startswith(_EXCLUDED_IFACE_PREFIXES):
                    return str(ipaddress.ip_interface(cidr).network)
            if entries:
                return str(ipaddress.ip_interface(entries[0][1]).network)
        except ValueError:
            pass

    # UDP connect performs a routing-table lookup without transmitting payload.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route_socket:
            route_socket.connect(("192.0.2.1", 9))
            local_ip = route_socket.getsockname()[0]
        if ipaddress.ip_address(local_ip).is_loopback:
            return None
        return str(ipaddress.ip_network(f"{local_ip}/24", strict=False))
    except OSError:
        logger.warning("Could not auto-detect local subnet")
        return None


def _probe_host(address: str) -> None:
    """Trigger normal neighbor resolution without requiring a privileged socket."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.settimeout(0.2)
            probe.sendto(b"\x00", (address, 9))
    except OSError:
        # Closed ports and unreachable hosts are expected; the routing attempt is
        # enough to ask the operating system to resolve a local neighbor.
        return


def _active_neighbor_scan(
    network: ipaddress.IPv4Network, timeout: float, sweep: bool = True
) -> list[dict]:
    addresses = (
        [str(address) for address in itertools.islice(network.hosts(), MAX_SWEEP_ADDRESSES)]
        if sweep
        else []
    )
    if sweep and network.num_addresses - 2 > MAX_SWEEP_ADDRESSES:
        logger.info("Active sweep capped at the first %d hosts of %s", MAX_SWEEP_ADDRESSES, network)
    if addresses:
        with ThreadPoolExecutor(max_workers=min(64, len(addresses))) as pool:
            list(pool.map(_probe_host, addresses))
        time.sleep(max(0.05, min(timeout, 2.0)))

    devices: dict[str, dict] = {}
    for device in neighbor_scan():
        try:
            address = ipaddress.ip_address(device["ip"])
        except (KeyError, ValueError):
            continue
        if address.version != 4 or address not in network:
            continue
        mac = str(device.get("mac", "")).upper()
        if not mac:
            continue
        devices[mac] = {
            "ip": str(address),
            "mac": mac,
            "source": "active_neighbor",
        }
    return list(devices.values())


def _raw_arp_scan(
    network: ipaddress.IPv4Network, timeout: float, iface: str | None = None
) -> list[dict]:
    try:
        from scapy.layers.l2 import ARP, Ether
        from scapy.sendrecv import srp
    except ImportError:
        logger.info("Scapy is unavailable; using active neighbor discovery")
        return []

    try:
        answered, _ = srp(
            Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=str(network)),
            timeout=arp_timeout(timeout),
            verbose=False,
            retry=2,
            **({"iface": iface} if iface else {}),  # type: ignore[arg-type]
        )
    except Exception as exc:  # scapy can raise nearly anything without privileges
        logger.info("Raw ARP discovery unavailable (%s); using neighbor-cache fallback", exc)
        return []

    devices: dict[str, dict] = {}
    for _sent, received in answered:
        try:
            address = ipaddress.ip_address(received.psrc)
            mac = str(received.hwsrc).upper()
        except (AttributeError, ValueError):
            continue
        if address.version == 4 and address in network and mac:
            devices[mac] = {"ip": str(address), "mac": mac, "source": "arp"}
    return list(devices.values())


def scan(
    subnet: str | None = None,
    timeout: float = 1.0,
    iface: str | None = None,
    sweep: bool = True,
) -> list[dict]:
    """Discover IPv4 devices using raw ARP plus a no-root neighbor fallback.

    ``sweep=False`` skips the per-host UDP probe of the subnet (cheap presence tick).
    """
    target_subnet = subnet or detect_local_subnet()
    if not target_subnet:
        return []

    try:
        parsed = ipaddress.ip_network(target_subnet, strict=False)
    except ValueError:
        logger.error("Invalid LAN subnet: %s", target_subnet)
        return []
    if not isinstance(parsed, ipaddress.IPv4Network):
        logger.error("ARP discovery only supports IPv4 subnets")
        return []
    if parsed.num_addresses > 4096:
        logger.error(
            "Refusing to scan %s addresses at once; set HOMERADAR_LAN_SUBNET "
            "to a /20 or smaller network",
            parsed.num_addresses,
        )
        return []

    merged: dict[str, dict] = {}
    for device in (
        _active_neighbor_scan(parsed, timeout) if sweep else _active_neighbor_scan(parsed, timeout, False)
    ):
        merged[device["mac"]] = device
    # Prefer direct ARP observations when both paths find the same device.
    try:
        raw_devices = _raw_arp_scan(parsed, timeout, iface) if iface else _raw_arp_scan(parsed, timeout)
    except Exception:
        logger.info("Raw ARP scan failed; using active neighbor results", exc_info=True)
        raw_devices = []
    for device in raw_devices:
        merged[device["mac"]] = device
    return sorted(merged.values(), key=lambda item: ipaddress.ip_address(item["ip"]))
