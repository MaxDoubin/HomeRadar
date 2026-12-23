"""Tell the phone apps where Home Radar is: the announcement on the home network (mDNS)."""
from __future__ import annotations

import contextlib
import logging
import socket
import threading

from backend import config
from backend.protection import lan_ipv4 as _lan_ipv4

logger = logging.getLogger("homeradar.mdns")


def _start_mdns_advertisement(address: str | None = None):
    """Advertise `_http._tcp` as "HomeRadar on <host>" so the phone apps can find this appliance."""
    try:
        from zeroconf import ServiceInfo, Zeroconf

        address = address or _lan_ipv4()
        if address is None:
            logger.info("mDNS advertisement skipped: no LAN address")
            return None
        hostname = socket.gethostname().split(".")[0] or "appliance"
        info = ServiceInfo(
            "_http._tcp.local.",
            f"HomeRadar on {hostname}._http._tcp.local.",
            addresses=[socket.inet_aton(address)],
            port=config.API_PORT,
            properties={"path": "/", "app": "homeradar"},
            server=f"{hostname}.local.",
        )
        zeroconf = Zeroconf()
        try:
            zeroconf.register_service(info, allow_name_change=True)
        except Exception:
            zeroconf.close()
            raise
        if not info.name.startswith(f"HomeRadar on {hostname}._http"):
            logger.warning(
                "Another device on the network already uses the name 'HomeRadar on %s'. "
                "When pairing a phone, check that it shows the address %s:%s.",
                hostname, address, config.API_PORT,
            )
        logger.info("Advertising Home Radar over mDNS at %s:%s", address, config.API_PORT)
        return zeroconf, info
    except Exception:
        logger.warning("mDNS advertisement unavailable; phone apps can still connect by IP address", exc_info=True)
        return None


def _stop_mdns_advertisement(advertisement) -> None:
    zeroconf, info = advertisement
    with contextlib.suppress(Exception):
        zeroconf.unregister_service(info)
    with contextlib.suppress(Exception):
        zeroconf.close()


class _Announcement:
    """What the phone apps are told right now, and at which address."""

    lock = threading.Lock()
    active = False
    current = None  # (zeroconf, info)
    address: str | None = None


def _begin_announcing() -> None:
    with _Announcement.lock:
        _Announcement.active = True
        _Announcement.current = _start_mdns_advertisement()
        info = _Announcement.current[1] if _Announcement.current else None
        packed = getattr(info, "addresses", None)
        _Announcement.address = socket.inet_ntoa(packed[0]) if packed else None


def _announce_address(address: str | None) -> None:
    """Announce again when the address changed, or when there was no network at start.

    The old announcement is closed first: its sockets belong to the old address.
    """
    with _Announcement.lock:
        if not _Announcement.active or address is None or address == _Announcement.address:
            return
        if _Announcement.current:
            _stop_mdns_advertisement(_Announcement.current)
        _Announcement.current = _start_mdns_advertisement(address)
        _Announcement.address = address  # also after a failure, so it isn't retried every minute


def _stop_announcing() -> None:
    with _Announcement.lock:
        _Announcement.active = False
        if _Announcement.current:
            _stop_mdns_advertisement(_Announcement.current)
        _Announcement.current = None
        _Announcement.address = None
