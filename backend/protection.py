"""Protection coverage, router/device setup guidance, and the DNS self-test.

Kept separate from the route module so the logic can be tested without HTTP and
so the socket use sits in one place (tests replace ``socket`` here).

Self-test design: a made-up name cannot prove blocking, because an unknown name and a
blocked name both answer NXDOMAIN. So the blocked test asks the running filter for a
*real* name that Home Radar's own lists and settings say it must block right now, and
accepts only the answer that carries Home Radar's mark (``proxy.is_own_block``). An
ordinary "no such website", or a block made by a filter further upstream, looks the
same to a person but never counts as ours. The allowed test asks for a well-known name
and expects a real address back.

These lookups are Home Radar's own, so the filter answers them without recording them:
testing the protection never raises an alert or counts as somebody's visit.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import socket
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from dnslib import DNSRecord, QTYPE, RCODE

from backend import config, services
from backend.db import models
from backend.dns.proxy import (
    decide_or_allow, is_own_block, lookup_context, own_lookup, read_snapshot,
)
from backend.insights.naming import identity_fields

logger = logging.getLogger("homeradar.protection")

# A device that asked the filter anything within this window counts as covered.
COVERAGE_WINDOW_MINUTES = 60
# Devices first seen this recently have had no time to use the new DNS yet.
NEW_DEVICE_GRACE_MINUTES = 10
# A device not seen on the network for this long is treated as offline.
OFFLINE_AFTER_MINUTES = 15
# Recent queries inside this window show the filter is actively answering.
ANSWERING_WINDOW_MINUTES = 15

SELF_TEST_ALLOWED_NAMES = ("example.com", "example.org")
STANDARD_DNS_PORT = 53
_WILDCARD_HOSTS = ("0." + "0.0.0", "", "::")


def lan_ipv4() -> str | None:
    """The appliance's LAN address (UDP connect does a route lookup, sends nothing)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            address = probe.getsockname()[0]
    except OSError:
        return None
    return None if address.startswith("127.") else address


_CONTAINER_NETWORKS = ipaddress.ip_network("172.16.0.0/12")  # where Docker puts its own networks


def _in_container() -> bool:
    return os.path.exists("/.dockerenv")


def local_only() -> bool:
    """True when the dashboard only answers on this computer (the desktop app)."""
    host = config.API_HOST
    return host == "localhost" or host.startswith("127.") or host == "::1"


def dashboard_address() -> str | None:
    """``address:port`` for a phone on the Wi-Fi, or None when this process can't know one."""
    if local_only():
        return None
    if config.API_HOST not in _WILDCARD_HOSTS:
        return f"{config.API_HOST}:{config.API_PORT}"
    ip = lan_ipv4()
    if not ip or (_in_container() and ipaddress.ip_address(ip) in _CONTAINER_NETWORKS):
        return None  # unknown, or the container's own address, which no phone can reach
    return f"{ip}:{config.API_PORT}"


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _seen_by_the_filter(devices: list[dict], proxy) -> dict[int, str]:
    """{device id: last lookup} from the filter's memory. It also knows lookups that are not
    written down; it starts empty with every start of the program."""
    if proxy is None or not hasattr(proxy, "last_seen"):
        return {}
    found = {}
    for address, device in models.devices_by_ip(devices).items():
        seen = proxy.last_seen(address, device["id"])
        if seen is not None:
            found[device["id"]] = seen.isoformat()
    return found


def compute_devices(conn, now: datetime | None = None, proxy=None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(minutes=COVERAGE_WINDOW_MINUTES)).isoformat()
    last_query = {
        row["device_id"]: row["last_at"]
        for row in conn.execute(
            "SELECT device_id, MAX(created_at) AS last_at FROM traffic_logs "
            "WHERE domain IS NOT NULL AND device_id IS NOT NULL GROUP BY device_id"
        )
    }
    result = []
    devices = [dict(row) for row in conn.execute("SELECT * FROM devices ORDER BY id")]
    in_memory = _seen_by_the_filter(devices, proxy)
    for row in devices:
        last_at = max(filter(None, (last_query.get(row["id"]), in_memory.get(row["id"]))), default=None)
        queried = _parse(last_at)
        first_seen = _parse(row["first_seen"])
        last_seen = _parse(row["last_seen"])
        if queried is not None and last_at is not None and last_at >= cutoff:
            coverage = "covered"
        elif first_seen and now - first_seen < timedelta(minutes=NEW_DEVICE_GRACE_MINUTES):
            coverage = "unknown"
        elif last_seen is None or now - last_seen > timedelta(minutes=OFFLINE_AFTER_MINUTES):
            coverage = "unknown"
        else:
            coverage = "not_covered"
        named = identity_fields(dict(row))
        result.append({
            **named,
            "device_id": row["id"],
            "name": named["display_name"],
            "ip": row["ip"],
            "coverage": coverage,
            "last_query_at": last_at,
        })
    return result


def is_blocking(proxy) -> bool:
    """True when the filter is switched on and serving, so block choices take effect."""
    failure = getattr(proxy, "failure", None) if proxy is not None else None
    return bool(config.DNS_ENABLED and proxy is not None and not failure)


def dns_state(conn, proxy, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    listening = is_blocking(proxy)
    answering = None
    if listening:
        cutoff = (now - timedelta(minutes=ANSWERING_WINDOW_MINUTES)).isoformat()
        row = conn.execute(
            "SELECT 1 FROM traffic_logs WHERE domain IS NOT NULL AND created_at >= ? LIMIT 1",
            (cutoff,),
        ).fetchone()
        answering = True if row else None  # None = nothing to go on yet, not "broken"
    return {"listening": listening, "listen": f"{config.DNS_HOST}:{config.DNS_PORT}", "answering": answering}


def uncover_since(devices: list[dict], moved_at: str) -> None:
    """After an address change only lookups made since then prove a device found the new one."""
    for device in devices:
        if device["coverage"] == "covered" and (device["last_query_at"] or "") < moved_at:
            device["coverage"] = "not_covered"


def moved_headline(address: dict) -> str:
    return (
        f"Home Radar's address changed from {address['expected']} to {address['address']}, so devices "
        "that still use the old one can't look up websites."
    )


NO_NETWORK_HEADLINE = (
    "This computer isn't connected to your home network right now, so it can't protect your devices. "
    "Check its cable or Wi-Fi."
)
WAITING_HEADLINE = "Waiting for your devices to find the new address. This can take a few minutes."
HELD_BACK_HEADLINE = "Your Mac is holding Home Radar back. It won't let Home Radar talk to the devices in your home."
HELD_BACK_IN_USE_HEADLINE = "Your Mac is holding Home Radar back, so websites may not open at home."
OVERDUE_HEADLINE = "None of your devices has asked Home Radar at its new address yet, so check your router's settings again."


def summarize(devices: list[dict], dns: dict) -> tuple[str, str]:
    """Return (level, plain-English headline). Never 'protected' while filtering is off."""
    total = len(devices)
    covered = sum(1 for d in devices if d["coverage"] == "covered")
    if not config.DNS_ENABLED:
        return "off", "Web filtering is turned off, so none of your devices are being protected by Home Radar."
    if not dns["listening"]:
        return "unprotected", "Web filtering is switched on but isn't running right now, so your devices are not protected."
    if total == 0:
        return "unprotected", "No devices have been found on your network yet, so nothing is protected yet."
    if total == 1:  # "All 1 of your devices are protected" is no way to say it
        if covered:
            return "protected", "Your only device so far is protected."
        return "unprotected", "Your only device so far isn't using Home Radar's protection yet."
    if covered == total:
        return "protected", f"All {total} of your devices are protected."
    if covered == 0:
        return "unprotected", f"None of your {total} devices are using Home Radar's protection yet."
    return "partial", f"{covered} of your {total} devices {'is' if covered == 1 else 'are'} protected. The rest still need to be pointed at Home Radar."


def protection_status(conn, proxy, now: datetime | None = None, *, past_the_mac: bool = False) -> dict:
    """The whole answer to "Am I protected?".

    ``past_the_mac`` leaves out that a Mac may hold Home Radar back (the grade asks that
    way: a switch in the Mac's settings makes a home no more dangerous).
    """
    from backend.monitor import address_guard, lan_access  # imported late: address_guard uses lan_ipv4() above

    devices = compute_devices(conn, now, proxy)
    dns = dns_state(conn, proxy, now)
    address = address_guard.describe(conn, now)
    access = lan_access.describe(conn, address["address"], now)
    offline = address["state"] == address_guard.NO_NETWORK
    if address["count_from"]:
        uncover_since(devices, address["count_from"])
    if offline:  # nobody can reach this computer, whatever they asked a while ago
        uncover_since(devices, (now or datetime.now(timezone.utc)).isoformat())
    if any(d["coverage"] == "covered" and d["ip"] != address["address"] for d in devices):
        address["waiting"] = None
    level, headline = summarize(devices, dns)
    if not dns["listening"]:
        pass  # a filter that isn't running comes first: no address would work
    elif offline:
        level, headline = "unprotected", NO_NETWORK_HEADLINE
    elif address["moved_at"]:
        # Never "protected" until the family says the router has the new address.
        level = "partial" if any(d["coverage"] == "covered" for d in devices) else "unprotected"
        headline = moved_headline(address)
    elif address["waiting"]:
        headline = OVERDUE_HEADLINE if address["waiting"]["overdue"] else WAITING_HEADLINE
    if not config.DNS_ENABLED:
        # Past logs must never make a disabled filter look like it is working.
        for d in devices:
            if d["coverage"] == "covered":
                d["coverage"] = "not_covered"
    if access["state"] == lan_access.HELD_BACK and not past_the_mac:
        # Comes before everything else. Questions still arrive, but the answers may not get
        # out, so nobody can say who is protected.
        headline = HELD_BACK_IN_USE_HEADLINE if access["in_use"] else HELD_BACK_HEADLINE
        level = "off" if level == "off" else "unprotected"
        for d in devices:
            if d["coverage"] == "covered":
                d["coverage"] = "unknown"
    return {
        "protected_devices": 0 if not config.DNS_ENABLED else sum(1 for d in devices if d["coverage"] == "covered"),
        "total_devices": len(devices),
        "dns_filtering_enabled": config.DNS_ENABLED,
        "dns": dns,
        "lan_ip": address["address"],
        "headline": headline,
        "level": level,
        "address": address,
        "lan_access": access,
        "devices": devices,
    }


# ---- setup guidance -------------------------------------------------------

NO_ADDRESS = "this appliance's IP address"
_NO_ROUTER_PAGE = "If the page doesn't open, unplug the router, plug it back in and wait five minutes."


def undo_steps(typed: str, router: str | None) -> dict[str, list[str]]:
    """How to undo each setup path: "router", then every key of ``os_steps`` below."""
    return {
        "router": [
            f"In a web browser, type {router} and sign in. The password is often on a sticker on the router. {_NO_ROUTER_PAGE}"
            if router else
            "In a web browser, type your router's address and sign in. The address (often 192.168.0.1 or 192.168.1.1) "
            f"and the password are usually on a sticker on the router. {_NO_ROUTER_PAGE}",
            f"Find the DNS settings, usually under Internet, WAN, LAN or DHCP, where {typed} was typed in.",
            "Put back the old DNS value written on this card. If there is none, choose Automatic or leave the boxes empty.",
            "Save, then turn Wi-Fi off and back on, on every device.",
        ],
        "windows": [
            "Open Settings, then Network & internet, then Wi-Fi (or Ethernet) and your network.",
            "Next to DNS server assignment choose Edit, then Automatic (DHCP), and save.",
        ],
        "macos": [
            "Open System Settings, then Network, and choose Wi-Fi (or Ethernet), then Details.",
            f"Choose DNS, select {typed}, click the minus button, and click OK.",
        ],
        "ios": [
            "Open Settings, then Wi-Fi, and tap the (i) next to your network.",
            "Tap Configure DNS, choose Automatic and tap Save.",
        ],
        "android": [
            "Open Settings, then Network & internet, then Wi-Fi, and tap the gear next to your network.",
            "Tap Edit, then Advanced options, change IP settings back to DHCP, and save.",
        ],
        "chromeos": [
            "Open Settings, then Network, and select your Wi-Fi network.",
            "Open Network, then Name servers, and choose Automatic name servers.",
        ],
        "game_consoles": [
            "Open the console's network settings and choose to set up the connection manually.",
            "Set DNS back to Automatic and test the connection.",
        ],
    }


def setup_data(address: dict | None = None) -> dict:
    """Setup steps, and the steps that undo each one (the rescue card prints those).

    ``address`` is ``address_guard.describe()``. Its address wins over a plain route
    lookup: it is the one the family already uses, even while a VPN is on.
    """
    ip = address["address"] if address else lan_ipv4()
    # What the router and devices still hold: after a move that is the old address.
    known = address if address and address["state"] != "unknown" else None
    typed = (known["expected"] if known else None) or ip
    port = config.DNS_PORT
    shown = ip or NO_ADDRESS
    router = address["router"] if address else None
    port_note = None
    if port != STANDARD_DNS_PORT:
        port_note = (
            f"Home Radar is listening for DNS on port {port}, not the standard port 53. "
            "Routers and phones can only send DNS to port 53, so they can't use it yet. "
            "Ask whoever set up the appliance to run it on port 53, or forward port 53 to "
            f"port {port} on this machine."
        )
    return {
        "lan_ip": ip,
        "recommended_dns": ip,
        "dns_port": port,
        # Where the rescue card tells people to look first: this dashboard, by number, not by name.
        "dashboard_port": config.API_PORT,
        "dashboard_on_network": config.API_HOST.strip().lower() not in ("127.0.0.1", "localhost", "::1"),
        "port_note": port_note,
        "router_steps": [
            "Open your router's settings page (often 192.168.0.1 or 192.168.1.1) and sign in.",
            "Find the DNS settings. They are usually under Internet, WAN, LAN or DHCP.",
            f"Set the primary DNS server to {shown}. Leave the second DNS box empty, because a second server lets devices skip Home Radar.",
            "Save, then restart your devices (or turn Wi-Fi off and on) so they pick up the change.",
            "Come back to this page and run the self-test to confirm it works.",
        ],
        "os_steps": {
            "windows": [
                "Open Settings, then Network & internet, then Wi-Fi (or Ethernet) and your network.",
                "Next to DNS server assignment choose Edit, then Manual, and turn on IPv4.",
                f"Enter {shown} as the Preferred DNS and save.",
            ],
            "macos": [
                "Open System Settings, then Network, and choose Wi-Fi (or Ethernet), then Details.",
                "Choose DNS and click the plus button.",
                f"Add {shown}, remove other entries, and click OK.",
            ],
            "ios": [
                "Open Settings, then Wi-Fi, and tap the (i) next to your network.",
                "Tap Configure DNS, choose Manual, and remove the existing servers.",
                f"Add {shown} and tap Save.",
            ],
            "android": [
                "Open Settings, then Network & internet, then Wi-Fi, and tap the gear next to your network.",
                "Tap Edit, then Advanced options, and change IP settings to Static.",
                f"Enter {shown} as DNS 1, leave DNS 2 empty, and save. Also turn off Private DNS in Settings if it is on.",
            ],
            "chromeos": [
                "Open Settings, then Network, and select your Wi-Fi network.",
                "Open Network, then Name servers, and choose Custom name servers.",
                f"Enter {shown} as the first server and clear the others.",
            ],
            "game_consoles": [
                "Open the console's network settings and choose to set up the connection manually.",
                "Keep IP settings on Automatic and choose Manual for DNS.",
                f"Enter {shown} as the primary DNS, leave the secondary blank or repeat the same address, and test the connection.",
            ],
        },
        "undo_steps": undo_steps(typed or NO_ADDRESS, router),
        "undo_address": typed,
        "address": address,
        "isp_notes": [
            {
                "title": "Cox Panoramic and other ISP gateways that lock DNS",
                "note": (
                    "Gateways such as the Cox Panoramic Wifi gateway (common in Las Vegas) often don't let you "
                    "change the DNS servers they hand out. Home Radar can't override that from here. "
                    "You still have honest options:"
                ),
                "alternatives": [
                    "Set the DNS by hand on each device (see the steps for Windows, Mac, phones and consoles). This works with any gateway, but you have to do it per device.",
                    "Put the gateway into bridge mode (sometimes called IP passthrough) and use your own router, where you can set DNS. Cox support can help turn this on.",
                    "Or plug your own router into the gateway and join your devices to the new router. This creates a double NAT (two routers), which is fine for most homes but can bother some games and hosting.",
                    "If your router can hand out DNS through its own DHCP, point that setting at Home Radar. Home Radar does not currently run its own DHCP service, so it can't do this for you: the router has to.",
                ],
            }
        ],
    }


# ---- self-test ------------------------------------------------------------

def probe_host() -> str:
    return "127.0.0.1" if config.DNS_HOST in _WILDCARD_HOSTS else config.DNS_HOST


@dataclass(frozen=True)
class SelfTestReply:
    rcode: int
    addresses: tuple[str, ...]  # A and AAAA records
    own_block: bool             # carries Home Radar's mark: we blocked it, nobody else


# Addresses other filters answer with when they block a name.
_NOWHERE = frozenset({"0." + "0.0.0", "::", "127.0.0.1"})


def self_test_timeout() -> float:
    """Longer than the filter itself waits for the internet, so a slow connection is
    reported as that and not as a filter that never answered."""
    return config.DNS_TIMEOUT_SECONDS + 1.0


def query_dns(name: str) -> SelfTestReply:
    """Send one real UDP query to the local filter, as a device would, and read the reply."""
    request = DNSRecord.question(name, "A")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(self_test_timeout())
        sock.connect((probe_host(), config.DNS_PORT))  # nothing listening is an error at once
        # The filter must not record this as a visit: see ``own_lookup``.
        with own_lookup(sock.getsockname()[0], request.header.id, name.lower().rstrip(".")):
            sock.send(request.pack())
            data = sock.recv(4096)
    reply = DNSRecord.parse(data)
    if reply.header.id != request.header.id:
        raise ValueError("reply to another question")
    addresses = tuple(str(rr.rdata) for rr in reply.rr if rr.rtype in (QTYPE.A, QTYPE.AAAA))
    return SelfTestReply(reply.header.rcode, addresses, is_own_block(reply))


def _filter_is_running() -> bool:
    from backend import services

    return services.dns_proxy is not None and not getattr(services.dns_proxy, "failure", None)


BLOCKED_CANDIDATES = 3
_SAMPLE_SIZE = 25  # listed names looked at to find ones the settings really block
_self_test_lock = threading.Lock()


def listed_names(blocklist, categories=None) -> list[str]:
    """A few names from the lists that are loaded: the community list, then dangerous sites."""
    names = blocklist.sample_domains(_SAMPLE_SIZE)
    if categories is not None:
        names = [*names, *categories.sample_domains("threat", _SAMPLE_SIZE)]
    return [name for name in names if name not in SELF_TEST_ALLOWED_NAMES]


def pick_blocked_names(names: list[str]) -> list[str]:
    """The names that must be blocked for a lookup from this machine under today's settings.

    A listed site the household allows, or a list it switched off, proves nothing.
    """
    from backend.db import get_conn

    with get_conn() as conn:
        household = read_snapshot(conn)
    device = household.devices_by_ip.get(probe_host())
    sources = services.block_sources()
    picked: list[str] = []
    for name in names:
        if decide_or_allow(lookup_context(household, device, name, "A", sources)).blocked:
            picked.append(name)
            if len(picked) == BLOCKED_CANDIDATES:
                break
    return picked


_TOO_LATE = "No answer came back in time."
_NOT_RESOLVED = "A normal website didn't resolve. Check the appliance's internet connection."
_NOT_ANSWERING = "The filter isn't answering on this computer. Restart Home Radar, then try again."


def _ask(name: str) -> tuple[SelfTestReply | None, str]:
    """(reply, "") or (None, why there is none)."""
    try:
        return query_dns(name), ""
    except (socket.timeout, TimeoutError):
        return None, _TOO_LATE
    except ConnectionRefusedError:
        return None, _NOT_ANSWERING
    except Exception:  # any failure is a failed test
        logger.warning("Self-test lookup failed", exc_info=True)
        return None, _NOT_ANSWERING


def run_self_test(blocklist, categories=None) -> dict | None:
    """Run the self-test; returns None if another test is already running."""
    if not _self_test_lock.acquire(blocking=False):
        return None
    try:
        return _run_self_test(blocklist, categories)
    finally:
        _self_test_lock.release()


def _test_allowed(name: str) -> dict:
    reply, problem = _ask(name)
    if reply is None:
        detail = problem
    elif reply.own_block:
        detail = ("Home Radar blocked this normal website itself. A pause or a block rule "
                  "applies to the machine it runs on.")
    elif reply.rcode == RCODE.NOERROR and reply.addresses:
        return {"name": name, "passed": True, "detail": "A normal website looked up fine."}
    else:
        detail = _NOT_RESOLVED
    return {"name": name, "passed": False, "detail": detail}


def _test_blocked(blocklist, categories) -> dict:
    listed = listed_names(blocklist, categories)
    if not listed:
        return {"name": None, "passed": False,
                "detail": "There is no blocklist loaded yet, so blocking can't be tested. Update the blocklists first."}
    names = pick_blocked_names(listed)
    if not names:
        return {"name": None, "passed": False,
                "detail": "Your settings allow every website this test could use, so blocking can't be tested. "
                          "Turn on ad and tracker blocking, or update the blocklists."}
    attempt: dict = {}
    for name in names:
        reply, problem = _ask(name)
        if reply is not None and reply.own_block:
            return {"name": name, "passed": True, "detail": "A known bad website was blocked."}
        attempt = {"name": name, "passed": False}
        if reply is None:
            attempt["detail"] = problem
            break
        if any(address not in _NOWHERE for address in reply.addresses):
            attempt["detail"] = "A known bad website was NOT blocked. It resolved normally."
            break
        attempt["detail"] = (
            "A known bad website didn't open, but it wasn't Home Radar that stopped it, so this "
            "proves nothing. Another DNS service may be answering instead."
        )
    return attempt


def _run_self_test(blocklist, categories) -> dict:
    if not config.DNS_ENABLED:
        return {
            "ok": False,
            "allowed_test": None,
            "blocked_test": None,
            "summary": "Web filtering is turned off, so there is nothing to test. Turn it on first.",
            "filtering_enabled": False,
        }
    allowed = _test_allowed(SELF_TEST_ALLOWED_NAMES[0])
    blocked = _test_blocked(blocklist, categories)

    ok = allowed["passed"] and blocked["passed"]
    if ok:
        summary = "Filtering works: normal sites load and known bad sites are blocked."
    elif allowed["detail"] in (_TOO_LATE, _NOT_RESOLVED) and blocked["name"] is None and _filter_is_running():
        summary = (
            "Home Radar is running, but it can't look up websites right now. "
            "Check your internet connection, then test again."
        )
    elif not allowed["passed"] and not blocked["passed"]:
        summary = "Home Radar's filter isn't answering as expected. Make sure it is running and listening."
    elif not allowed["passed"]:
        summary = "Blocking looks fine, but normal websites didn't load through the filter."
    else:
        summary = "Normal websites load, but the blocking check didn't pass."
    return {"ok": ok, "allowed_test": allowed, "blocked_test": blocked,
            "summary": summary, "filtering_enabled": True}
