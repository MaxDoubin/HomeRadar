"""Protection coverage, router/device setup guidance, and the DNS self-test.

Kept separate from the route module so the logic can be tested without HTTP and
so the socket use sits in one place (tests replace ``socket`` here).

Self-test design: the proxy has no reserved "always blocked" test name and
``backend/dns/proxy.py`` is owned by another group. A made-up name cannot prove
blocking either, because an unknown name and a blocked name both answer
NXDOMAIN. So the blocked test asks for a *real* domain taken from the loaded
community blocklist: upstream would normally resolve it, so an NXDOMAIN answer
can only mean Home Radar blocked it. With an empty blocklist the blocked test is
reported as not passed with an explanation. The allowed test asks for a
well-known name and expects a real address back.
"""
from __future__ import annotations

import ipaddress
import os
import socket
import threading
from datetime import datetime, timedelta, timezone

from dnslib import DNSRecord, QTYPE, RCODE

from backend import config
from backend.dns.proxy import BLOCK_SOA_NAME
from backend.insights.naming import identity_fields

# A device that asked the filter anything within this window counts as covered.
COVERAGE_WINDOW_MINUTES = 60
# Devices first seen this recently have had no time to use the new DNS yet.
NEW_DEVICE_GRACE_MINUTES = 10
# A device not seen on the network for this long is treated as offline.
OFFLINE_AFTER_MINUTES = 15
# Recent queries inside this window show the filter is actively answering.
ANSWERING_WINDOW_MINUTES = 15

SELF_TEST_ALLOWED_NAMES = ("example.com", "example.org")
SELF_TEST_TIMEOUT_SECONDS = 3.0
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


def compute_devices(conn, now: datetime | None = None) -> list[dict]:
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
    for row in conn.execute("SELECT * FROM devices ORDER BY id"):
        last_at = last_query.get(row["id"])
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


def protection_status(conn, proxy, now: datetime | None = None) -> dict:
    from backend.monitor import address_guard  # imported late: it uses lan_ipv4() above

    devices = compute_devices(conn, now)
    dns = dns_state(conn, proxy, now)
    address = address_guard.describe(conn, now)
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
    return {
        "protected_devices": 0 if not config.DNS_ENABLED else sum(1 for d in devices if d["coverage"] == "covered"),
        "total_devices": len(devices),
        "dns_filtering_enabled": config.DNS_ENABLED,
        "dns": dns,
        "lan_ip": address["address"],
        "headline": headline,
        "level": level,
        "address": address,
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


def query_dns(name: str) -> tuple[int, int, int]:
    """Send one real UDP query to the local proxy; return (rcode, answers, foreign authority records).

    The SOA record that signs Home Radar's own "blocked" answer is not counted."""
    request = DNSRecord.question(name, "A")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(SELF_TEST_TIMEOUT_SECONDS)
        sock.sendto(request.pack(), (probe_host(), config.DNS_PORT))
        data, _ = sock.recvfrom(4096)
    reply = DNSRecord.parse(data)
    answers = sum(1 for rr in reply.rr if rr.rtype in (QTYPE.A, QTYPE.AAAA, QTYPE.CNAME))
    foreign = sum(
        1 for rr in reply.auth if str(getattr(rr.rdata, "mname", "")).lower() != BLOCK_SOA_NAME
    )
    return reply.header.rcode, answers, foreign


BLOCKED_CANDIDATES = 3
_self_test_lock = threading.Lock()


def pick_blocked_names(blocklist) -> list[str]:
    names = blocklist.sample_domains(BLOCKED_CANDIDATES + len(SELF_TEST_ALLOWED_NAMES))
    return [n for n in names if n not in SELF_TEST_ALLOWED_NAMES][:BLOCKED_CANDIDATES]


def _ask(name: str) -> tuple[int | None, int, int, str | None]:
    try:
        rcode, answers, authority = query_dns(name)
    except (socket.timeout, TimeoutError):
        return None, 0, 0, "No answer came back in time."
    except Exception as exc:  # any failure is a failed test
        return None, 0, 0, f"The test lookup failed ({type(exc).__name__})."
    return rcode, answers, authority, None


def run_self_test(blocklist) -> dict | None:
    """Run the self-test; returns None if another test is already running."""
    if not _self_test_lock.acquire(blocking=False):
        return None
    try:
        return _run_self_test(blocklist)
    finally:
        _self_test_lock.release()


def _run_self_test(blocklist) -> dict:
    if not config.DNS_ENABLED:
        return {
            "ok": False,
            "allowed_test": None,
            "blocked_test": None,
            "summary": "Web filtering is turned off, so there is nothing to test. Turn it on first.",
            "filtering_enabled": False,
        }
    allowed_name = SELF_TEST_ALLOWED_NAMES[0]
    blocked_names = pick_blocked_names(blocklist)

    rcode, answers, _auth, error = _ask(allowed_name)
    allowed: dict[str, object]
    if error:
        allowed = {"name": allowed_name, "passed": False, "detail": error}
    elif rcode == RCODE.NOERROR and answers > 0:
        allowed = {"name": allowed_name, "passed": True, "detail": "A normal website looked up fine."}
    else:
        allowed = {"name": allowed_name, "passed": False,
                   "detail": "A normal website didn't resolve. Check the appliance's internet connection."}

    blocked: dict[str, object]
    if not blocked_names:
        blocked = {"name": None, "passed": False,
                   "detail": "There is no blocklist loaded yet, so blocking can't be tested. Update the blocklists first."}
    else:
        found: dict[str, object] | None = None
        attempt: dict[str, object] = {}
        for blocked_name in blocked_names:
            rcode, answers, authority, error = _ask(blocked_name)
            # Home Radar's own "blocked" answer carries only its own SOA record; a
            # genuine upstream "no such domain" (a dead listed site) carries its zone's,
            # so it must not count as proof of blocking.
            if error:
                attempt = {"name": blocked_name, "passed": False, "detail": error}
            elif rcode == RCODE.NXDOMAIN and answers == 0 and authority == 0:
                found = {"name": blocked_name, "passed": True, "detail": "A known bad website was blocked."}
                break
            elif rcode == RCODE.NXDOMAIN and answers == 0:
                attempt = {"name": blocked_name, "passed": False,
                           "detail": "That listed website doesn't seem to exist any more, so it proves nothing."}
            else:
                attempt = {"name": blocked_name, "passed": False,
                           "detail": "A known bad website was NOT blocked. It resolved normally."}
                break
        blocked = found or attempt

    ok = allowed["passed"] and blocked["passed"]
    if ok:
        summary = "Filtering works: normal sites load and known bad sites are blocked."
    elif not allowed["passed"] and not blocked["passed"]:
        summary = "Home Radar's filter isn't answering as expected. Make sure it is running and listening."
    elif not allowed["passed"]:
        summary = "Blocking looks fine, but normal websites didn't load through the filter."
    else:
        summary = "Normal websites load, but the blocking check didn't pass."
    return {"ok": ok, "allowed_test": allowed, "blocked_test": blocked,
            "summary": summary, "filtering_enabled": True}
