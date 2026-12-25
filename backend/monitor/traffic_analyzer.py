"""Record outbound connection observations and raise reputation-based alerts."""
from __future__ import annotations

import ipaddress
import logging
import socket
import threading
from collections import defaultdict

from backend import config
from backend.db import get_conn, models
from backend.dns import essential
from backend.monitor.threat_intel import check_ip, prefetch, reputation_without_network

logger = logging.getLogger("homeradar.traffic")

# Access points send a few deauthentication frames when devices roam or time
# out, so only a sustained burst inside one flush window is worth mentioning.
DEAUTH_FRAME_THRESHOLD = 30

# How often the addresses of help sites are looked up again (they are remembered for a day).
HELP_REFRESH_SECONDS = 6 * 3600
HELP_RETRY_SECONDS = 60


def deauth_description(frames: int, total: int, many_victims: bool) -> str:
    scope = "aimed at many devices or broadcast to all of them" if many_victims else "from one source"
    return (
        f"Home Radar saw {frames} Wi-Fi disconnect (deauthentication) frames {scope} "
        f"in a short window ({total} in all). This can be ordinary roaming or a router "
        "restarting its Wi-Fi, but a sustained burst can also mean something is trying to "
        "knock devices off the network. If devices keep dropping, restart the router and "
        "check that its Wi-Fi password and firmware are up to date."
    )


def record_connection(
    conn,
    *,
    source_ip: str,
    destination_ip: str,
    bytes_sent: int = 0,
    bytes_received: int = 0,
    reputation=None,
) -> dict:
    device = models.find_device_by_ip(conn, source_ip)
    if reputation is None:
        reputation = check_ip(conn, destination_ip)
    level = "critical" if reputation.malicious and reputation.confidence >= 90 else (
        "warning" if reputation.malicious else "none"
    )
    models.log_traffic(
        conn,
        device_id=device["id"] if device else None,
        dest_ip=destination_ip,
        bytes_sent=bytes_sent,
        bytes_received=bytes_received,
        threat_level=level,
        threat_reason=reputation.detail if reputation.malicious else None,
    )
    if reputation.malicious:
        who = device["display_name"] if device else source_ip
        models.create_alert_once(
            conn,
            device_id=device["id"] if device else None,
            severity=level,
            title=f"Suspicious connection: {destination_ip}",
            alert_key=f"suspicious-connection:{destination_ip}",
            description=(
                f"{who} contacted {destination_ip}; "
                f"{reputation.source} confidence {reputation.confidence}%."
            ),
        )
    return {
        "device_id": device["id"] if device else None,
        "destination_ip": destination_ip,
        "reputation": reputation,
        "threat_level": level,
    }


class PassiveTrafficMonitor:
    """Aggregate observed IPv4 flows before writing compact connection metadata."""

    def __init__(self, interface: str | None = config.TRAFFIC_INTERFACE):
        self.interface = interface
        self._flows: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
        self._deauths: dict[str, int] = defaultdict(int)
        self._deauth_victims: dict[str, set[str]] = defaultdict(set)
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def _packet(self, packet) -> None:
        try:
            from scapy.layers.dot11 import Dot11Deauth
            from scapy.layers.inet import IP

            if packet.haslayer(Dot11Deauth):
                mac = packet.addr2
                if mac:
                    with self._lock:
                        self._deauths[mac] += 1
                        if packet.addr1:
                            self._deauth_victims[mac].add(str(packet.addr1).lower())
                return

            if IP not in packet:
                return
            source, destination = packet[IP].src, packet[IP].dst
            source_private = ipaddress.ip_address(source).is_private
            destination_private = ipaddress.ip_address(destination).is_private
            if source_private == destination_private:
                return
            with self._lock:
                if source_private:
                    self._flows[(source, destination)][0] += len(packet)
                else:
                    # Inbound: attribute the bytes to the local device's flow.
                    self._flows[(destination, source)][1] += len(packet)
        except (ValueError, TypeError, ImportError):
            return

    def _flush(self) -> None:
        with self._lock:
            flows, self._flows = self._flows, defaultdict(lambda: [0, 0])
            deauths, self._deauths = self._deauths, defaultdict(int)
            victims, self._deauth_victims = self._deauth_victims, defaultdict(set)

        # A help site's address says as much as its name, so it is never stored and never
        # sent to a reputation service (backend/dns/essential.py).
        flows = {
            pair: sizes for pair, sizes in flows.items() if not essential.is_help_address(pair[1])
        }

        if not flows and not deauths:
            return

        # Reputation lookups use the network, so run them before opening the
        # write transaction below; record_connection then answers from the cache.
        if flows:
            try:
                prefetch({destination for _, destination in flows}, get_conn)
            except Exception:
                logger.exception("Reputation prefetch failed")

        with get_conn() as conn:
            total = sum(deauths.values())
            noisy = {mac: count for mac, count in deauths.items() if count >= DEAUTH_FRAME_THRESHOLD}
            if noisy:
                many_victims = any(
                    len(victims.get(mac, ())) > 1 or "ff:ff:ff:ff:ff:ff" in victims.get(mac, ())
                    for mac in noisy
                )
                models.create_alert_once(
                    conn,
                    device_id=None,
                    severity="warning",
                    title="Many Wi-Fi disconnect frames seen",
                    description=deauth_description(max(noisy.values()), total, many_victims),
                    alert_key="wifi-deauth",
                )

            if not flows:
                return

            for (source, destination), (sent, received) in flows.items():
                record_connection(
                    conn,
                    source_ip=source,
                    destination_ip=destination,
                    bytes_sent=sent,
                    bytes_received=received,
                    # No network while this write transaction is open: if the
                    # prefetch above failed, the IP is simply reported unchecked.
                    reputation=reputation_without_network(conn, destination),
                )

    def _learn_help_addresses(self) -> None:
        """Keep the addresses of help sites known from the start, so a restart, or a phone
        that uses another DNS service, can't put one of them in the history."""
        from backend import services

        def resolve(name: str) -> list[str]:
            if services.dns_proxy is not None:
                return services.dns_proxy.addresses_of(name)
            return [str(info[4][0]) for info in socket.getaddrinfo(name, 443, socket.AF_INET)]

        while not self._stop.is_set():
            learned = essential.learn_addresses(resolve, self._stop.is_set)
            self._stop.wait(HELP_REFRESH_SECONDS if learned else HELP_RETRY_SECONDS)

    def run(self) -> None:
        threading.Thread(
            target=self._learn_help_addresses, daemon=True, name="homeradar-help-addresses"
        ).start()
        try:
            from scapy.sendrecv import AsyncSniffer

            sniffer = AsyncSniffer(iface=self.interface, prn=self._packet, store=False)
            sniffer.start()
            logger.info("Passive traffic monitor started on %s", self.interface or "default interface")
            while not self._stop.wait(max(5, config.TRAFFIC_FLUSH_SECONDS)):
                self._flush()
            sniffer.stop()
            self._flush()
        except Exception:
            logger.exception("Passive traffic monitor failed")

    def stop(self) -> None:
        self._stop.set()
