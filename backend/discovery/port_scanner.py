"""Lightweight TCP-connect port scanner.

Deliberately avoids a system `nmap` dependency (not guaranteed present on
a family's repurposed laptop) in favor of plain sockets against a curated
list of ports common on consumer/IoT devices. Good enough for device
fingerprinting; not a substitute for a real vulnerability scanner.
"""
from __future__ import annotations

import ipaddress
import socket
import threading
from concurrent.futures import ThreadPoolExecutor

from backend import config

# Global cap on simultaneous connect attempts across all hosts so a scan never
# fans out into hundreds of sockets (fragile IoT radios, router IDS alarms).
_SOCKET_LIMIT = threading.BoundedSemaphore(max(4, config.MAX_PORT_SCAN_SOCKETS))
_PER_HOST_WORKERS = 8


def is_scannable_ip(ip: str) -> bool:
    """Only probe private/link-local IPv4 addresses, never public hosts."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return address.version == 4 and (address.is_private or address.is_link_local) and not (
        address.is_loopback or address.is_multicast
    )


def _is_port_open(ip: str, port: int, timeout: float) -> bool:
    with _SOCKET_LIMIT:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            try:
                return sock.connect_ex((ip, port)) == 0
            except OSError:
                return False


def scan_ports(ip: str, ports: list[int] | None = None,
                timeout: float = config.PORT_SCAN_TIMEOUT_SECONDS) -> list[int]:
    """Return the subset of `ports` that are open on `ip`."""
    ports = config.COMMON_PORTS if ports is None else ports
    if not ports or not is_scannable_ip(ip):
        return []
    with ThreadPoolExecutor(max_workers=min(_PER_HOST_WORKERS, len(ports))) as pool:
        results = pool.map(lambda p: (p, _is_port_open(ip, p, timeout)), ports)
    return [port for port, is_open in results if is_open]
