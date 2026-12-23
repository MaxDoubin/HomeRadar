"""Watches the one address the whole home depends on.

The family types this computer's address into the router as the DNS server. If that
address changes, every device keeps asking the old one, no website opens anywhere and
nobody can see why. This module notices, says exactly what to change, and helps the
family stop it from happening again. It never changes any network setting itself.

Where the facts come from
-------------------------
* Linux: ``ip -j -d -4 addr show`` and ``ip -j -4 route show default``. Fixed
  arguments, no shell, a short timeout. (``-d`` matters: without it ``ip -4`` leaves
  the hardware address out.) That also tells whether the address is on loan from the
  router, and lets a VPN or a Docker network be recognised.
* Anywhere else, or without ``ip``: ``protection.lan_ipv4()``. Then the hardware
  address and the kind of address are unknown, and the dashboard says so.

What must not raise a false alarm
---------------------------------
* A cable and Wi-Fi at once, or a VPN: as long as this computer still *holds* the
  expected address on a working connection, devices reach it, so nothing moved,
  whatever the default route says. Which of two addresses the router has can't be seen
  from here, so with two of them the family is asked instead of guessing.
* Sleep, wake and a restarting router: no address (or only a self-assigned 169.254 one)
  is "no network", never "moved", and a new address counts only after two readings in a
  row agree.
* A plain ``docker run`` (bridge mode): the container only sees Docker's private
  network, so the check is not possible and the state is ``unknown``. The same goes for
  Docker Desktop, where even host networking means the network of its virtual machine.

After "Yes, I moved it"
-----------------------
The family's word closes the alert, but only lookups made since the move prove that a
device found the new address. Until one does, the answer is "waiting", never "protected".

What is remembered lives in one row of the settings table, written only when it changes.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import platform
import re
import socket
import subprocess  # nosec B404 - fixed argv, no shell
import sys
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from backend import config
from backend.activity import record_event
from backend.db import models

logger = logging.getLogger("homeradar.address")

STATE_KEY = "address_guard"
ALERT_KEY = "address-moved"
ALERT_TITLE = "Home Radar's address changed"

IP_TIMEOUT_SECONDS = 3
READING_CACHE_SECONDS = 20
CONFIRM_READINGS = 2
FOREVER = 4294967295  # how `ip` prints an address that never expires
CHANGE_WINDOW = timedelta(days=90)
KEEPS_CHANGING_AT = 2  # this many changes inside the window is a pattern, not an accident
MAX_CHANGES_KEPT = 10
IN_USE_WINDOW = timedelta(minutes=10)
WAIT_AFTER_CONFIRM = timedelta(minutes=10)  # no device asked by then: show the router steps again
MAX_IPV6_SERVERS = 3
MAX_OTHER_ADDRESSES = 3

STEADY, MAY_CHANGE, MOVED, NO_NETWORK, UNKNOWN = "steady", "may_change", "moved", "no_network", "unknown"

_CONTAINER_MARKERS = ("/.dockerenv", "/run/.containerenv")
_TUNNEL_KINDS = frozenset({"wireguard", "tun", "ppp", "ipip", "gre", "gretap", "sit", "vti", "xfrm", "ip6tnl", "nlmon"})
_TUNNEL_NAMES = ("tun", "tap", "wg", "ppp", "tailscale", "zt", "utun")
_PRIVATE_NETWORK_KINDS = frozenset({"veth", "dummy"})  # what a container sees in bridge mode
_LOCAL_BRIDGE_KINDS = frozenset({"bridge", "veth", "dummy"})  # docker0, virbr0: not the home network
_VM_KERNELS = ("linuxkit", "microsoft", "orbstack")  # Docker Desktop and the like, by kernel name
_RESOLVER_FILES = (
    "/run/systemd/resolve/resolv.conf", "/run/NetworkManager/no-stub-resolv.conf", "/etc/resolv.conf",
)
_MAC = re.compile(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$", re.IGNORECASE)

# Demo mode never looks at the machine it runs on (it may be a public server). The MAC is
# from the range set aside for documentation.
DEMO_ADDRESS, DEMO_ROUTER, DEMO_MAC = "192.168.1.50", "192.168.1.1", "00:00:5E:00:53:50"


@dataclass(frozen=True)
class Reading:
    """One look at the network. ``status`` is ``ok``, ``no_network`` or ``hidden``."""

    status: str
    address: str | None = None
    mac: str | None = None
    interface: str | None = None
    temporary: bool | None = None  # None: this system does not tell us
    router: str | None = None
    prefix: int | None = None
    ipv6_name_servers: tuple[str, ...] = ()
    others: tuple[str, ...] = ()  # further addresses this computer holds: cable and Wi-Fi at once


@dataclass(frozen=True)
class _Candidate:
    address: str
    prefix: int | None
    interface: str
    mac: str | None
    kind: str | None
    dynamic: bool


# ---------------------------------------------------------------- reading the network

def _usable_ipv4(value: Any) -> str | None:
    try:
        address = ipaddress.IPv4Address(str(value))
    except ValueError:
        return None
    if address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast:
        return None
    return str(address)


def _is_tunnel(link: dict, name: str, kind: str | None) -> bool:
    return (
        "POINTOPOINT" in (link.get("flags") or [])
        or link.get("link_type") not in (None, "ether")
        or kind in _TUNNEL_KINDS
        or name.startswith(_TUNNEL_NAMES)
    )


def _candidates(links: list) -> list[_Candidate]:
    """Every usable IPv4 address on a connection that is up and plugged in, VPNs left out."""
    found = []
    for link in links:
        if not isinstance(link, dict):
            continue
        name = str(link.get("ifname") or "")
        flags = link.get("flags") or []
        kind = (link.get("linkinfo") or {}).get("info_kind")
        # An address left behind on an unplugged cable cannot be reached, so it does not count.
        if not name or "LOOPBACK" in flags or not {"UP", "LOWER_UP"} <= set(flags) or _is_tunnel(link, name, kind):
            continue
        mac = str(link.get("address") or "")
        for info in link.get("addr_info") or []:
            address = _usable_ipv4(info.get("local")) if info.get("family") == "inet" else None
            if address is None or info.get("scope") == "link":
                continue
            lifetime = info.get("valid_life_time", FOREVER)
            found.append(_Candidate(
                address=address,
                prefix=info.get("prefixlen") if isinstance(info.get("prefixlen"), int) else None,
                interface=name,
                mac=mac.upper() if _MAC.match(mac) else None,
                kind=kind,
                dynamic=bool(info.get("dynamic")) or (isinstance(lifetime, int) and lifetime < FOREVER),
            ))
    return found


def _default_routes(routes: list) -> list[dict]:
    """Default routes, the one in use first, with multi-path routes flattened."""
    found = []
    for route in routes:
        if not isinstance(route, dict) or route.get("dst") not in ("default", "0.0.0.0/0"):
            continue
        for hop in route.get("nexthops") or [route]:
            found.append({**route, **hop})
    return sorted(found, key=lambda r: ("linkdown" in (r.get("flags") or []), r.get("metric") or 0))


def reading_from_ip(links: list, routes: list, prefer: Iterable[str] = (), *, container: bool = False) -> Reading:
    """Turn the two ``ip -j`` answers into one reading.

    ``prefer`` lists addresses worth keeping, best first: the one the router points at,
    then the one seen last. If this computer still holds one of them, that is its address,
    so plugging in a cable next to the Wi-Fi changes nothing.
    """
    candidates = _candidates(links)
    defaults = _default_routes(routes)

    chosen = next((c for wanted in prefer for c in candidates if c.address == wanted), None)
    if chosen is None:
        for route in defaults:
            on_link = [c for c in candidates if c.interface == route.get("dev")]
            chosen = next((c for c in on_link if c.address == route.get("prefsrc")), on_link[0] if on_link else None)
            if chosen:
                break
    if chosen is None and defaults:  # a VPN took over the default route: use the real connection under it
        chosen = next((c for c in candidates if c.kind not in _LOCAL_BRIDGE_KINDS), None)
    if container and (chosen is None or chosen.kind in _PRIVATE_NETWORK_KINDS):
        return Reading("hidden")
    if chosen is None:
        return Reading("no_network")
    mine = [r for r in defaults if r.get("dev") == chosen.interface]
    return Reading(
        "ok",
        address=chosen.address,
        mac=chosen.mac,
        interface=chosen.interface[:32],
        temporary=chosen.dynamic or any(r.get("protocol") == "dhcp" for r in mine),
        router=next((gateway for r in mine if (gateway := _usable_ipv4(r.get("gateway")))), None),
        prefix=chosen.prefix,
        others=tuple(dict.fromkeys(
            c.address for c in candidates if c.address != chosen.address and c.kind not in _LOCAL_BRIDGE_KINDS
        ))[:MAX_OTHER_ADDRESSES],
    )


def _ip_json(*args: str) -> list | None:
    """Output of one fixed ``ip -j`` command, or None when it can't be had."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        done = subprocess.run(  # nosec B603 B607 - constant arguments
            ["ip", "-j", *args], capture_output=True, text=True, timeout=IP_TIMEOUT_SECONDS, check=False,
        )
        answer = json.loads(done.stdout or "[]") if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return answer if isinstance(answer, list) else None


def _in_container() -> bool:
    return any(Path(marker).exists() for marker in _CONTAINER_MARKERS)


def _in_virtual_machine_of_docker() -> bool:
    return any(name in platform.release().lower() for name in _VM_KERNELS)


def _is_ours(address: str) -> bool:
    """True when this computer holds ``address`` right now (binding sends nothing)."""
    try:
        wanted = ipaddress.ip_address(address)
        if wanted.is_unspecified:  # "every address" can always be bound, so it would prove nothing
            return False
        with socket.socket(socket.AF_INET6 if wanted.version == 6 else socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind((str(wanted), 0))
    except (OSError, ValueError):
        return False
    return True


def _others_nearby(address: str) -> tuple[str, ...]:
    """Further addresses of this computer in the same range, where ``ip`` can't list them."""
    nearby = (str(host) for host in ipaddress.ip_network(f"{address}/24", strict=False).hosts())
    return tuple(host for host in nearby if host != address and _is_ours(host))[:MAX_OTHER_ADDRESSES]


def read_network(prefer: Iterable[str] = ()) -> Reading:
    prefer = [p for p in prefer if p]
    if config.DEMO_MODE_ENABLED:
        return Reading("ok", DEMO_ADDRESS, DEMO_MAC, "demo", True, DEMO_ROUTER, 24)
    container = _in_container()
    if container and _in_virtual_machine_of_docker():
        return Reading("hidden")
    links = _ip_json("-d", "-4", "addr", "show")
    if links is not None:
        routes = _ip_json("-4", "route", "show", "default") or []
        reading = reading_from_ip(links, routes, prefer, container=container)
        return replace(reading, ipv6_name_servers=tuple(ipv6_name_servers())) if reading.status == "ok" else reading
    if container:
        return Reading("hidden")
    from backend import protection

    # A VPN can answer the route lookup, so first ask whether a known address is still held.
    address = next((p for p in prefer if _is_ours(p)), None) or _usable_ipv4(protection.lan_ipv4())
    return Reading("ok", address=address, others=_others_nearby(address)) if address else Reading("no_network")


def ipv6_name_servers() -> list[str]:
    """IPv6 name servers this computer was given, a hint that other devices get them too."""
    found: list[str] = []
    for path in _RESOLVER_FILES:
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                lines = handle.read(16_384).splitlines()
        except OSError:
            continue
        for line in lines:
            words = line.split()
            if len(words) < 2 or words[0] != "nameserver":
                continue
            try:
                server = ipaddress.IPv6Address(words[1].split("%")[0])
            except ValueError:
                continue
            text = str(server)
            if server.is_loopback or server.ipv4_mapped or text in found or _is_ours(text):
                continue
            found.append(text)
    return found[:MAX_IPV6_SERVERS]


# ---------------------------------------------------------------- what is remembered

_cache_lock = threading.Lock()
_cache: tuple[float, Reading] | None = None


def forget_reading() -> None:
    """Drop the cached reading, so the next answer looks at the network again."""
    global _cache
    with _cache_lock:
        _cache = None


def _remember_reading(reading: Reading) -> Reading:
    global _cache
    with _cache_lock:
        _cache = (time.monotonic(), reading)
    return reading


def _recent_reading(state: dict) -> Reading:
    with _cache_lock:
        cached = _cache
    if cached and time.monotonic() - cached[0] < READING_CACHE_SECONDS:
        return cached[1]
    return _remember_reading(read_network(_preferred(state)))


def _load(conn) -> dict:
    try:
        state = json.loads(models.get_setting(conn, STATE_KEY) or "{}")
    except ValueError:
        state = {}
    return state if isinstance(state, dict) else {}


def _save(conn, state: dict) -> None:
    models.set_settings(conn, {STATE_KEY: json.dumps(state, sort_keys=True)})


def _locked_state(conn) -> dict:
    """The stored state, held against the other writers until this connection commits."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    return _load(conn)


def _preferred(state: dict) -> list[str]:
    return [a for a in (state.get("expected"), state.get("address")) if a]


def _now(now: datetime | None = None) -> datetime:
    return now or datetime.now(timezone.utc)


def _serves_the_home() -> bool:
    """False when only this computer can use the filter, so its address matters to nobody else."""
    host = config.DNS_HOST.strip().lower()
    return config.DNS_ENABLED and host not in ("127.0.0.1", "localhost", "::1")


def _expect(state: dict, reading: Reading, how: str, now: datetime) -> None:
    state["expected"] = reading.address
    state["expected_mac"] = reading.mac
    state["expected_prefix"] = reading.prefix
    state["expected_at"] = now.isoformat()
    state["expected_by"] = how
    state.setdefault("address", reading.address)
    state.pop("alone", None)


def _used_by_another_device(conn, address: str, now: datetime, since: str = "") -> bool:
    """Has a device other than this computer asked for a website lately, and not before ``since``?"""
    row = conn.execute(
        """SELECT 1 FROM traffic_logs t JOIN devices d ON d.id = t.device_id
           WHERE t.domain IS NOT NULL AND t.created_at >= ? AND COALESCE(d.ip, '') != ? LIMIT 1""",
        (max((now - IN_USE_WINDOW).isoformat(), since), address),
    ).fetchone()
    return row is not None


def _ever_used(conn, *own: str) -> bool:
    """Has any other device asked for a website, as far back as the history goes?"""
    row = conn.execute(
        """SELECT 1 FROM traffic_logs t JOIN devices d ON d.id = t.device_id
           WHERE t.domain IS NOT NULL AND COALESCE(d.ip, '') NOT IN (?, ?) LIMIT 1""",
        own,
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------- the check

def _same_network(old: str, new: str, prefix: int | None = None) -> bool:
    return ipaddress.ip_address(new) in ipaddress.ip_network(f"{old}/{prefix or 24}", strict=False)


def _at_home(state: dict, address: str) -> bool:
    """Is ``address`` on the network of the address the family uses?"""
    return _same_network(str(state["expected"]), address, state.get("expected_prefix"))


def alert_text(
    old: str, new: str, *, other_connection: bool = False, other_network: bool = False, used: bool = True,
) -> str:
    parts = [f"This computer was at {old} and is now at {new}."]
    if other_network:
        parts += [
            "This is a different network than before.",
            "If this computer is away from home or using a VPN, change nothing: bring it back home or turn the VPN off.",
            f"If it is at home and you have a new router, set the DNS server in the router's settings to {new}.",
        ]
    else:
        parts += [
            f"Any router or device still set to {old} can't look up websites, so the internet may seem down at home."
            if used else
            f"No other device has used Home Radar yet, so this only matters if your router or a device is set to {old}.",
            "If this computer is away from home right now, change nothing.",
            f"To fix it, open your router's settings, find the DNS server {old} and change it to {new}.",
        ]
    parts += [
        "Then turn Wi-Fi off and back on, on all your devices.",
        "When that is done, open Protection in Home Radar and choose \"Yes, I moved it\".",
    ]
    if other_connection:
        parts.append("It is also using a different connection than before (cable or Wi-Fi). Going back to that one fixes it too.")
    return " ".join(parts)


def _open_alerts(conn) -> list[int]:
    return [row["id"] for row in conn.execute(
        "SELECT id FROM alerts WHERE alert_key = ? AND is_resolved = 0 ORDER BY id", (ALERT_KEY,)
    ).fetchall()]


def _resolve_alerts(conn) -> None:
    for alert_id in _open_alerts(conn):
        models.resolve_alert(conn, alert_id)


def _mark_moved(conn, state: dict, reading: Reading, since: str, now: datetime) -> None:
    old, new = state["expected"], str(reading.address)
    at_home = _at_home(state, new)
    used = _ever_used(conn, old, new)
    text = alert_text(old, new, other_connection=_other_connection(state, reading), other_network=not at_home, used=used)
    still_open = _open_alerts(conn)
    if still_open:  # it moved again before anyone fixed it: one problem, one alert
        conn.execute("UPDATE alerts SET description = ?, last_seen = ? WHERE id = ?",
                     (text, now.isoformat(), still_open[-1]))
    else:
        models.create_alert(conn, None, "critical", ALERT_TITLE, text, alert_key=ALERT_KEY)
    if at_home:  # a trip to another network and back is not the router giving out a new address
        state["changes"] = [*_recent_changes(state, now), now.isoformat()][-MAX_CHANGES_KEPT:]
    state["moved"] = {"to": new, "at": since, "used": used}
    logger.warning("This computer's address changed; the router still needs the new one")


def _other_connection(state: dict, reading: Reading) -> bool:
    before = state.get("expected_mac")
    return bool(before and reading.mac and before != reading.mac)


def _change_to(state: dict, reading: Reading) -> None:
    kept, new = state.get("reserved") or {}, str(reading.address)
    if kept and kept.get("mac") == reading.mac and kept.get("address") != new and _same_network(
        kept["address"], new, kept.get("prefix")
    ):
        state.pop("reserved")  # the same connection got another address at home, so the router did not keep it
    state["address"] = reading.address
    state.pop("pending", None)


def _recent_changes(state: dict, now: datetime) -> list[str]:
    cutoff = (now - CHANGE_WINDOW).isoformat()
    return [c for c in state.get("changes") or [] if isinstance(c, str) and c >= cutoff]


def check(conn, now: datetime | None = None, reading: Reading | None = None) -> str | None:
    """One pass of the health loop. Returns the address to announce, once it is certain."""
    if config.DEMO_MODE_ENABLED:
        return None
    now = _now(now)
    if reading is None:
        reading = read_network(_preferred(_load(conn)))
    _remember_reading(reading)
    before = _locked_state(conn)
    state = json.loads(json.dumps(before))

    if reading.status != "ok":
        state.pop("pending", None)  # a gap in the network starts the counting again
    elif reading.address in (state.get("address"), state.get("expected")) or not state.get("address"):
        if reading.address != state.get("address"):
            _change_to(state, reading)
        state.pop("pending", None)
    else:
        pending = state.get("pending") or {}
        count = pending.get("count", 0) + 1 if pending.get("address") == reading.address else 1
        since = pending.get("since") if count > 1 else None
        state["pending"] = {"address": reading.address, "count": count, "since": since or now.isoformat()}

    pending = state.get("pending") or {}
    certain = reading.status == "ok" and (not pending or pending["count"] >= CONFIRM_READINGS)
    if certain:
        since = pending.get("since") or now.isoformat()
        if pending:
            _change_to(state, reading)
        if _serves_the_home():
            _follow_expected(conn, state, reading, since, now)
    if state != before:
        _save(conn, state)
    return state.get("address") if certain else None


def _follow_expected(conn, state: dict, reading: Reading, since: str, now: datetime) -> None:
    expected, address = state.get("expected"), str(reading.address)
    if not expected:
        _learn_expected(conn, state, reading, now)
    elif address == expected:
        if state.pop("moved", None):
            logger.info("This computer is back at the address the router uses")
            _resolve_alerts(conn)
        if reading.mac:
            state["expected_mac"] = reading.mac
        if reading.prefix:
            state["expected_prefix"] = reading.prefix
        accepted = state.get("accepted") or {}
        if accepted and not accepted["seen"]:
            accepted["seen"] = _used_by_another_device(conn, address, now, accepted["moved_at"])
    elif (state.get("moved") or {}).get("to") != address:
        _mark_moved(conn, state, reading, since, now)


def _learn_expected(conn, state: dict, reading: Reading, now: datetime) -> None:
    """Homes set up before this check existed: a device asking us for websites proves it uses this address.

    A lookup doesn't say which address it was sent to. So it only counts while this computer
    holds a single one, and has held just that one since before the lookup.
    """
    if reading.others:
        state.pop("alone", None)
        return
    if (state.get("alone") or {}).get("address") != reading.address:
        state["alone"] = {"address": reading.address, "since": now.isoformat()}
    if _used_by_another_device(conn, str(reading.address), now, state["alone"]["since"]):
        _expect(state, reading, "in_use", now)


# ---------------------------------------------------------------- what the family tells us

class CannotConfirm(ValueError):
    """The address can't be confirmed right now; the message says why."""


def _confirmable(conn, address: str | None) -> tuple[dict, Reading]:
    # The address the person saw comes first: with a cable and Wi-Fi this computer holds two.
    reading = _remember_reading(read_network([address or "", *_preferred(_load(conn))]))
    if reading.status == "hidden":
        raise CannotConfirm("Home Radar runs inside a container here, so it can't see this computer's address.")
    if reading.status != "ok":
        raise CannotConfirm("This computer isn't connected to your network right now. Connect it, then try again.")
    if address and address != reading.address:
        raise CannotConfirm("The address changed again. Reload this page and check it before you confirm.")
    return _locked_state(conn), reading


def confirm(conn, address: str | None = None, now: datetime | None = None) -> None:
    """The family says their router and devices use the address this computer has now."""
    now = _now(now)
    state, reading = _confirmable(conn, address)
    old, moved = state.get("expected"), state.get("moved")
    _expect(state, reading, "confirmed", now)
    if state.get("address") != reading.address:
        _change_to(state, reading)
    state.pop("pending", None)
    state.pop("moved", None)
    if old and old != reading.address:
        since = moved["at"] if moved else now.isoformat()
        nobody_asks = moved is not None and not moved.get("used", True)
        state["accepted"] = {"old": old, "moved_at": since, "at": now.isoformat(), "seen": nobody_asks}
    _resolve_alerts(conn)
    _save(conn, state)
    if moved or old != reading.address:
        record_event(conn, "protection_changed", f"Home Radar's address was confirmed as {reading.address}",
                     meta={"setting": "address", "value": reading.address})


def set_reserved(conn, reserved: bool, address: str | None = None) -> None:
    """The family says whether the router keeps this address for this computer."""
    state, reading = _confirmable(conn, address)
    if reserved:
        state["reserved"] = {"address": reading.address, "mac": reading.mac, "prefix": reading.prefix}
    else:
        state.pop("reserved", None)
    _save(conn, state)


def note_self_test_passed(conn, now: datetime | None = None) -> None:
    """Remember today's address as the one the family uses.

    The self-test runs inside this computer, so it passes just as well after a move. It
    therefore never replaces an address that is already remembered: only the family (or
    the old address coming back) can settle a move. With a cable and Wi-Fi at once it says
    nothing about which of the two addresses the router has, so the family is asked.
    """
    if config.DEMO_MODE_ENABLED or not _serves_the_home():
        return
    reading = _recent_reading(_load(conn))
    if reading.status != "ok":
        return
    state = _locked_state(conn)
    if state.get("expected") == reading.address or (not state.get("expected") and not reading.others):
        _expect(state, reading, "self_test", _now(now))
        _save(conn, state)


# ---------------------------------------------------------------- what the dashboard shows

def _netmask(prefix: int | None) -> str | None:
    if prefix is None or not 0 < prefix <= 32:
        return None
    return str(ipaddress.ip_network(f"0.0.0.0/{prefix}").netmask)


def _waiting(accepted: dict, now: datetime) -> dict | None:
    """The family said they moved it, and no device has asked at the new address yet."""
    if accepted["seen"]:
        return None
    overdue = accepted["at"] < (now - WAIT_AFTER_CONFIRM).isoformat()
    return {"old": accepted["old"], "since": accepted["at"], "overdue": overdue}


def describe(conn, now: datetime | None = None) -> dict:
    """The ``address`` block of /protection/status and /protection/setup."""
    now = _now(now)
    state = _load(conn)
    reading = _recent_reading(state)
    ok = reading.status == "ok"
    expected = state.get("expected")
    # A move stays unsettled while the network is gone: that proves nothing about the router.
    moved = state.get("moved") if reading.status != "hidden" and reading.address != expected else None
    accepted = state.get("accepted") if not moved else None
    reserved = state.get("reserved") or {}
    kept = ok and reserved.get("address") == reading.address and reserved.get("mac") == reading.mac
    if reading.status == "hidden":
        name = UNKNOWN
    elif not ok:
        name = NO_NETWORK
    elif moved:
        name = MOVED
    else:
        name = STEADY if kept or reading.temporary is False else MAY_CHANGE
    changes = len(_recent_changes(state, now))
    return {
        "state": name,
        "address": reading.address,
        "expected": expected,
        # Two addresses and nobody said which one the router has: the page asks.
        "choices": [reading.address, *reading.others] if ok and not expected and reading.others else [],
        "mac": reading.mac,
        "temporary": reading.temporary,
        "reserved": bool(kept),
        "router": reading.router,
        "netmask": _netmask(reading.prefix),
        "reason": "container" if reading.status == "hidden" else None,
        "moved_at": moved["at"] if moved else None,
        # Lookups made before this moment went to an address that is no longer the right one.
        "count_from": moved["at"] if moved else accepted["moved_at"] if accepted else None,
        "waiting": _waiting(accepted, now) if ok and accepted else None,
        "in_use": bool(moved.get("used", True)) if moved else None,
        "other_connection": bool(moved and ok) and _other_connection(state, reading),
        "other_network": bool(moved and ok) and not _at_home(state, str(reading.address)),
        "changes": changes,
        "keeps_changing": changes >= KEEPS_CHANGING_AT,
        "ipv6_name_servers": list(reading.ipv6_name_servers),
        "simulated": bool(config.DEMO_MODE_ENABLED),
    }
