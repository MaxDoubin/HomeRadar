"""Does this Mac let Home Radar talk to the devices at home?

Since macOS 15 a Mac asks the family before an app may talk to devices on their network.
Whoever chose "Don't Allow", or never saw the question, has a Home Radar that finds
almost nothing. No system call tells whether that happened (Apple, TN3179), so this module
looks for its marks, and speaks up only when nothing else explains them:

* this Mac has an address and a gateway in one and the same private network,
* the Mac itself knows the gateway's hardware address, so the gateway is there,
* and yet one empty datagram to that gateway is refused at once, twice, two seconds apart.

A refused multicast proves nothing (a Mac can simply have no route for it), and a gateway
that keeps silent proves nothing either: a send that works is enough. Everything unclear is
``unknown``, and then the dashboard says nothing.

Never held back, so never asked: Linux and Windows, macOS 14 and older, and programs
running as root (a launchd daemon, for example).

The state lives in memory. Only the start and the end of a time in which the Mac held Home
Radar back are written down, as one line each in "What happened". It is no alert and no
danger: nobody attacked anything.
"""
from __future__ import annotations

import errno
import ipaddress
import json
import logging
import os
import platform
import re
import socket
import subprocess  # nosec B404 - fixed argv, no shell
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from backend import config
from backend.activity import record_event
from backend.db import models
from backend.discovery.neighbor_scanner import parse_neighbor_output

logger = logging.getLogger("homeradar.lan_access")

OK, HELD_BACK, NO_NETWORK, UNKNOWN = "ok", "held_back", "no_network", "unknown"

STATE_KEY = "lan_access"
# Not "protection_changed": nobody changed a setting, and the weekly email counts those.
EVENT_TYPE = "lan_access"
BEGAN = "Your Mac is holding Home Radar back, so it can't look for the devices in your home"
HOW_TO_END_IT = "Open Protection to see how to fix it."
ENDED = "Your Mac lets Home Radar look for your devices again"

FIRST_DARWIN_THAT_ASKS = 24  # macOS 15
SECOND_TRY_SECONDS = 2.0
COMMAND_TIMEOUT_SECONDS = 3
DISCARD_PORT = 9
# While the Mac's question is still on the screen it refuses too. That is no story to tell.
WORTH_A_LINE_AFTER = timedelta(seconds=45)
# Looks come every few seconds while it is held back. After a longer pause (the app was closed,
# the Mac slept) nobody knows what happened in between, so the time starts again.
LONGEST_PAUSE = timedelta(minutes=5)
IN_USE_WINDOW = timedelta(hours=24)

_REFUSED = "refused"
_REFUSED_ERRORS = frozenset({errno.EHOSTUNREACH, errno.EPERM, errno.EACCES})
_NO_NETWORK_ERRORS = frozenset({errno.ENETUNREACH, errno.ENETDOWN})

_GATEWAY = re.compile(r"^\s*gateway:\s*(\d+\.\d+\.\d+\.\d+)\s*$", re.MULTILINE)
_INTERFACE = re.compile(r"^\s*interface:\s*([A-Za-z0-9]{1,32})\s*$", re.MULTILINE)
_INET = re.compile(r"^\s*inet (\d+\.\d+\.\d+\.\d+) netmask 0x([0-9a-f]{8})\b", re.MULTILINE)


class Home(NamedTuple):
    address: str
    gateway: str


def asks_first() -> bool:
    """True where the system asks the family before Home Radar may talk to their devices."""
    if sys.platform != "darwin" or config.DEMO_MODE_ENABLED or os.geteuid() == 0:
        return False
    try:
        return int(platform.release().split(".")[0]) >= FIRST_DARWIN_THAT_ASKS
    except ValueError:
        return False


# ---------------------------------------------------------------- looking

def _output(*command: str) -> str | None:
    """What one fixed system command prints, or None when it can't be run."""
    try:
        return subprocess.run(  # nosec B603 - fixed argv; the only variables are checked below
            command, capture_output=True, text=True, errors="replace",
            timeout=COMMAND_TIMEOUT_SECONDS, check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def _home() -> Home | str:
    """This Mac's address and gateway in one private network, or why there is none to go by."""
    route = _output("/sbin/route", "-n", "get", "default")
    if route is None:
        return UNKNOWN
    interface = _INTERFACE.search(route)
    if not interface:
        return NO_NETWORK
    gateway = _GATEWAY.search(route)
    if not gateway:
        return UNKNOWN  # a VPN took over the default route, so it says nothing about the home
    config_text = _output("/sbin/ifconfig", interface.group(1))
    if config_text is None:
        return UNKNOWN
    try:
        router = ipaddress.IPv4Address(gateway.group(1))
        mine = [ipaddress.IPv4Interface((address, bin(int(mask, 16)).count("1")))
                for address, mask in _INET.findall(config_text)]
    except ValueError:
        return UNKNOWN
    mine = [item for item in mine if not item.ip.is_link_local]
    if not mine:
        return NO_NETWORK
    at_home = next((item for item in mine if router in item.network and item.ip != router), None)
    if at_home is None or not router.is_private:
        return UNKNOWN
    return Home(str(at_home.ip), str(router))


def _send(gateway: str) -> str:
    """Send one empty datagram to the gateway. Whether it answers doesn't matter."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(1.0)
            sock.sendto(b"", (gateway, DISCARD_PORT))
    except OSError as exc:
        if exc.errno in _REFUSED_ERRORS:
            return _REFUSED
        return NO_NETWORK if exc.errno in _NO_NETWORK_ERRORS else UNKNOWN
    return OK


def _gateway_is_there(gateway: str) -> bool:
    """Does the Mac itself know the gateway's hardware address?"""
    entries = parse_neighbor_output(_output("/usr/sbin/arp", "-n", gateway) or "")
    return any(entry["ip"] == gateway for entry in entries)


def check() -> str:
    """One look: ``ok``, ``held_back``, ``no_network`` or ``unknown``."""
    if not asks_first():
        return UNKNOWN
    home = _home()
    if isinstance(home, str):
        return home
    answer = _send(home.gateway)
    if answer != _REFUSED:
        return answer
    if not _gateway_is_there(home.gateway):
        return UNKNOWN
    time.sleep(SECOND_TRY_SECONDS)
    answer = _send(home.gateway)
    if answer != _REFUSED:
        return answer
    # Waking up or changing networks looks like this for a moment, so the home must be the same.
    return HELD_BACK if _home() == home else UNKNOWN


# ---------------------------------------------------------------- what is remembered

_state = UNKNOWN
_looks = 0
_look_lock = threading.Lock()


def state() -> str:
    """What the last look found. Costs nothing."""
    return _state


def held_back() -> bool:
    return _state == HELD_BACK


def forget() -> None:
    """Back to how it is before the first look."""
    global _state
    _state = UNKNOWN


def look(conn, now: datetime | None = None) -> str:
    """Look now and write down when it starts or ends. Whoever comes while somebody else
    is looking gets that answer."""
    global _state, _looks
    before = _looks
    with _look_lock:
        if _looks == before:
            _state = check()
            _looks += 1
            _write_down(conn, _state, now or datetime.now(timezone.utc))
        return _state


def _load(conn) -> dict:
    try:
        saved = json.loads(models.get_setting(conn, STATE_KEY) or "{}")
    except ValueError:
        return {}
    return saved if isinstance(saved, dict) else {}


def _write_down(conn, found: str, now: datetime) -> None:
    if found not in (OK, HELD_BACK):
        return  # away from home, or unclear: that is no end and no beginning
    before = _load(conn)
    after = dict(before)
    if found == HELD_BACK:
        if not after.get("told"):
            if after.get("last", "") < (now - LONGEST_PAUSE).isoformat():
                after["since"] = now.isoformat()
            after["last"] = now.isoformat()
            if after["since"] <= (now - WORTH_A_LINE_AFTER).isoformat():
                record_event(conn, EVENT_TYPE, BEGAN, created_at=after["since"])
                after = {"told": True}
                logger.warning("This Mac does not let Home Radar talk to the devices at home "
                               "(System Settings, Privacy & Security, Local Network)")
    else:
        if after.get("told"):
            record_event(conn, EVENT_TYPE, ENDED, created_at=now.isoformat())
            logger.info("This Mac lets Home Radar talk to the devices at home again")
        after = {}
    if after != before:
        models.set_settings(conn, {STATE_KEY: json.dumps(after, sort_keys=True)})
        conn.commit()  # before the next look reads it, so that no line is written twice


# ---------------------------------------------------------------- what the dashboard shows

def _in_use(conn, own_address: str | None, now: datetime) -> bool:
    """Has another device asked Home Radar for a website lately? Its questions still arrive
    while the answers may be held back. The history knows the devices that were found before.
    A home that was never seen has none, so the filter says whether anybody else asked."""
    if not config.DNS_ENABLED:
        return False
    from backend import services  # imported late: it loads the block lists

    proxy = services.dns_proxy
    if proxy is not None and proxy.strangers_asked_lately(own_address):
        return True
    row = conn.execute(
        """SELECT 1 FROM traffic_logs t JOIN devices d ON d.id = t.device_id
           WHERE t.domain IS NOT NULL AND t.created_at >= ? AND COALESCE(d.ip, '') NOT IN (?, '127.0.0.1') LIMIT 1""",
        ((now - IN_USE_WINDOW).isoformat(), own_address or ""),
    ).fetchone()
    return row is not None


def describe(conn, own_address: str | None = None, now: datetime | None = None) -> dict:
    """The ``lan_access`` block of /protection/status."""
    held = held_back()
    return {
        "state": _state,
        "in_use": held and _in_use(conn, own_address, now or datetime.now(timezone.utc)),
    }
