"""Read-only router checkup.

Only unauthenticated GETs of the router's public pages, UPnP discovery, the
UPnP device description and the read-only SOAP action
GetGenericPortMappingEntry are used. This module never logs in, never guesses
passwords and never changes router settings.

Findings are stored against the gateway's ``devices`` row. If the gateway is
not in the device inventory yet there is nowhere to store them (the table
requires a device), so the report is still returned and saved as the last
report, but no ``exposure_findings`` rows are written.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess  # nosec B404 - fixed argv, no shell, used only to read the route table
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPException
from ipaddress import IPv4Address, ip_address
from urllib.parse import urlsplit
from xml.etree import ElementTree  # nosec B405 - DOCTYPE/ENTITY rejected before parsing

from backend import config
from backend.db import models
from backend.lan_http import lan_request
from backend.insights.naming import UNKNOWN_NAME, identity_fields
from backend.monitor.internet_health import probe_gateway

logger = logging.getLogger("homeradar.router_checkup")

SETTINGS_KEY = "router_checkup_last"
KEY_PREFIX = "router-"
MAX_MAPPINGS = 64
HTTP_TIMEOUT = 3.0
REQUEST_SECONDS = 6.0  # one whole request, however slowly the router sends it
MAPPING_SECONDS = 30.0  # reading the whole list of open ports
TITLE_SEARCH_CHARS = 16384
MAX_BODY = 262144
RISKY_PORTS = {22, 23, 445, 3389, 5900, 554}
WEB_PORTS = {80, 443}
SENSITIVE_TYPES = {"camera", "nas", "storage"}
DEFAULT_PAGE_WORDS = (
    "login", "router", "gateway", "panoramic", "netgear", "tp-link", "tplink",
    "linksys", "asus", "d-link", "dlink", "zyxel", "huawei", "fritz", "ubiquiti",
    "mikrotik", "actiontec", "arris", "technicolor", "sagemcom",
)
SEVERITY_ORDER = {"critical": 3, "warning": 2, "info": 1}

# str.lower() can change the length of a text; this keeps every position the same.
_ASCII_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}

ROUTER_STEPS = (
    "1. Open your router's admin page in a browser (often the address printed on the router's label).\n"
    "2. Sign in with your admin account.\n"
)


# ---------------------------------------------------------------- gateway

def _gateway_from_proc(path: str = "/proc/net/route") -> str | None:
    try:
        with open(path, encoding="ascii") as handle:
            lines = handle.read().splitlines()[1:]
    except OSError:
        return None
    for line in lines:
        fields = line.split()
        try:
            if len(fields) >= 4 and fields[1] == "00000000" and int(fields[3], 16) & 2:
                return str(IPv4Address(bytes.fromhex(fields[2])[::-1]))
        except ValueError:
            continue
    return None


def _gateway_from_ip_route() -> str | None:
    try:
        out = subprocess.run(  # nosec B603 B607 - fixed argv, read-only
            ["ip", "route", "show", "default"],
            capture_output=True, text=True, timeout=3, check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"default via (\d+\.\d+\.\d+\.\d+)", out)
    return match.group(1) if match else None


def find_gateway_ip() -> str | None:
    """Default gateway, only if it is a private LAN address (never probe the internet)."""
    candidate = _gateway_from_proc() or _gateway_from_ip_route()
    if not candidate:
        return None
    try:
        addr = ip_address(candidate)
    except ValueError:
        return None
    if addr.version != 4 or not addr.is_private or addr.is_loopback or addr.is_unspecified:
        return None
    return str(addr)


# ---------------------------------------------------------------- HTTP seam

def http_request(
    method: str,
    url: str,
    *,
    body: str | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = HTTP_TIMEOUT,
) -> dict:
    """One HTTP(S) request, no redirects followed. Tests replace this.

    Returns {"status", "headers", "body", "error"}. HTTPS to a LAN router
    usually has a self-signed certificate, so the certificate is not verified;
    nothing secret is ever sent over these probes.
    """
    try:
        status, answered, data = lan_request(
            method, url, body=body, headers=headers,
            timeout=timeout, total_seconds=REQUEST_SECONDS, max_bytes=MAX_BODY,
        )
    except (OSError, HTTPException, ValueError) as exc:
        return {"status": None, "headers": {}, "body": "", "error": str(exc)[:200]}
    return {"status": status, "headers": answered, "body": data.decode("utf-8", "replace"), "error": None}


def _title(html: str) -> str | None:
    """The page's title. Plain searches, so a hostile page cannot make this slow."""
    page = (html or "")[:TITLE_SEARCH_CHARS]
    lower = page.translate(_ASCII_LOWER)
    start = lower.find("<title")
    opened = lower.find(">", start) if start >= 0 else -1
    end = lower.find("</title>", opened) if opened >= 0 else -1
    if end < 0:
        return None
    return " ".join(page[opened + 1:end].split())[:120]


def _is_redirect_to_https(resp: dict) -> bool:
    return (
        resp.get("status") in (301, 302, 303, 307, 308)
        and str(resp.get("headers", {}).get("location", "")).lower().startswith("https://")
    )


def check_admin_page(gateway_ip: str) -> dict:
    with ThreadPoolExecutor(max_workers=2) as pool:
        http_resp, https_resp = pool.map(
            lambda scheme: http_request("GET", f"{scheme}://{gateway_ip}/"), ("http", "https")
        )
    http_up = http_resp.get("status") is not None
    https_up = https_resp.get("status") is not None
    redirects = _is_redirect_to_https(http_resp)
    title = _title(https_resp.get("body", "")) if https_up else None
    if not title and http_up:
        title = _title(http_resp.get("body", ""))
    return {
        "http": http_up,
        "https": https_up,
        "http_redirects_to_https": redirects,
        "title": title,
    }


# ---------------------------------------------------------------- UPnP

def discover_igd_location(gateway_ip: str, devices: list[dict]) -> str | None:
    """LOCATION of the gateway's UPnP description, from stored evidence or SSDP."""
    for dev in devices:
        if dev.get("ip") == gateway_ip:
            loc = (dev.get("fingerprint") or {}).get("ssdp_location")
            if loc:
                return str(loc)
    try:
        from backend.discovery import ssdp_scanner

        found = ssdp_scanner.discover()
    except Exception:
        logger.warning("SSDP discovery failed during router checkup", exc_info=True)
        return None
    obs = found.get(gateway_ip) or {}
    return obs.get("location")


def _safe_xml(text: str):
    if re.search(r"<!(DOCTYPE|ENTITY)", text, re.I):
        raise ValueError("XML with DOCTYPE/ENTITY declarations is not accepted")
    return ElementTree.fromstring(text)  # nosec B314 - DOCTYPE/ENTITY rejected above


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def find_wan_control(description_xml: str, location: str) -> tuple[str, str] | None:
    """Return (absolute control URL, service type) of a WAN connection service."""
    root = _safe_xml(description_xml)
    for service in root.iter():
        if _local(service.tag) != "service":
            continue
        fields = {_local(c.tag): (c.text or "").strip() for c in service}
        stype = fields.get("serviceType", "")
        if "WANIPConnection" in stype or "WANPPPConnection" in stype:
            control = fields.get("controlURL")
            if control:
                base = urlsplit(location)
                if control.startswith("http"):
                    absolute = control
                else:
                    if not control.startswith("/"):
                        control = "/" + control
                    absolute = f"{base.scheme}://{base.netloc}{control}"
                return absolute, stype
    return None


def _soap_body(stype: str, index: int) -> str:
    return (
        '<?xml version="1.0"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
        f'<u:GetGenericPortMappingEntry xmlns:u="{stype}">'
        f"<NewPortMappingIndex>{index}</NewPortMappingIndex>"
        "</u:GetGenericPortMappingEntry></s:Body></s:Envelope>"
    )


def parse_mapping(xml_text: str) -> dict | None:
    root = _safe_xml(xml_text)
    vals = {_local(e.tag): (e.text or "").strip() for e in root.iter()}
    if "NewExternalPort" not in vals:
        return None
    try:
        return {
            "protocol": (vals.get("NewProtocol") or "TCP").upper(),
            "external_port": int(vals["NewExternalPort"]),
            "internal_ip": vals.get("NewInternalClient", "")[:45],
            "internal_port": int(vals.get("NewInternalPort") or 0),
            "description": vals.get("NewPortMappingDescription", "")[:80],
        }
    except ValueError:
        return None


def check_upnp(gateway_ip: str, devices: list[dict]) -> dict:
    result: dict = {"enabled": False, "mappings": [], "mappings_readable": False}
    location = discover_igd_location(gateway_ip, devices)
    if not location:
        return result
    # Only talk to the gateway itself: never follow a LOCATION to another host.
    try:
        loc = urlsplit(location)
        if loc.hostname != gateway_ip or loc.scheme not in ("http", "https"):
            return result
    except ValueError:
        return result
    desc = http_request("GET", location)
    if desc.get("status") != 200:
        return result
    try:
        control = find_wan_control(desc["body"], location)
    except (ValueError, ElementTree.ParseError):
        return result
    result["enabled"] = True
    if control is None:
        return result
    url, stype = control
    try:
        if urlsplit(url).hostname != gateway_ip:
            return result
    except ValueError:
        return result
    headers = {
        "Content-Type": 'text/xml; charset="utf-8"',
        "SOAPAction": f'"{stype}#GetGenericPortMappingEntry"',
    }
    deadline = time.monotonic() + MAPPING_SECONDS
    for index in range(MAX_MAPPINGS):
        if time.monotonic() > deadline:
            break
        resp = http_request("POST", url, body=_soap_body(stype, index), headers=headers)
        if resp.get("status") != 200:
            break  # error 713 (no such entry) ends the list; other errors end it too
        try:
            mapping = parse_mapping(resp["body"])
        except (ValueError, ElementTree.ParseError):
            break
        if mapping is None:
            break
        result["mappings_readable"] = True
        result["mappings"].append(mapping)
    return result


def mapping_risk(mapping: dict, device: dict | None, gateway_ip: str) -> str:
    port = mapping["internal_port"] or mapping["external_port"]
    ext = mapping["external_port"]
    sensitive = bool(device and device.get("device_type") in SENSITIVE_TYPES)
    if ext in RISKY_PORTS or port in RISKY_PORTS or sensitive:
        return "critical"
    if (ext in WEB_PORTS or port in WEB_PORTS) and mapping["internal_ip"] != gateway_ip:
        return "critical"
    return "warning"


# ---------------------------------------------------------------- findings

def _f(key, severity, title, description, recommendation, evidence):
    return {
        "key": key, "severity": severity, "title": title,
        "description": description, "recommendation": recommendation,
        "evidence": evidence,
    }


def build_findings(admin: dict, upnp: dict, gateway_ip: str) -> list[dict]:
    findings = []
    if admin["http"] and not admin["https"] and not admin["http_redirects_to_https"]:
        findings.append(_f(
            "router-admin-http-only", "warning",
            "Router admin page is not encrypted",
            "Your router's settings page only works over plain HTTP, so anyone "
            "on your Wi-Fi could read the admin password when you sign in.",
            ROUTER_STEPS
            + "3. Look for a menu called 'Administration', 'Management' or 'Remote management'.\n"
            "4. Turn on HTTPS for the admin page if the option exists.\n"
            "5. If there is no HTTPS option, check for a router firmware update, and only sign in from a trusted device.",
            [f"http://{gateway_ip}/ answered; https://{gateway_ip}/ did not"],
        ))
    title = (admin.get("title") or "")
    if title and any(word in title.lower() for word in DEFAULT_PAGE_WORDS):
        findings.append(_f(
            "router-admin-default-login-page", "info",
            "Router admin page looks like a standard login page",
            "Your router shows its standard vendor sign-in page. Home Radar "
            "never tries to sign in, but many routers ship with a well-known "
            "default admin password that attackers try first.",
            ROUTER_STEPS
            + "3. Find 'Administration', 'System' or 'Password' settings.\n"
            "4. Change the admin password to a long, unique one (not the one printed on the router).\n"
            "5. Save it in your password manager.",
            [f"page title: {title}"],
        ))
    if upnp["enabled"]:
        findings.append(_f(
            "router-upnp-enabled", "info",
            "UPnP is turned on",
            "UPnP is on; apps can open holes in your firewall without asking. "
            "That is convenient for games, but malware or a camera can use it "
            "to expose itself to the internet.",
            ROUTER_STEPS
            + "3. Look for a menu called 'UPnP', 'Advanced' or 'NAT'.\n"
            "4. Turn UPnP off unless a game console or app needs it.\n"
            "5. Save, then check that your games and apps still work.",
            [f"{gateway_ip} advertises an Internet Gateway Device"],
        ))
    for m in upnp["mappings"]:
        who = m["device"]["display_name"] if m.get("device") else m["internal_ip"]
        findings.append(_f(
            f"router-upnp-mapping-{m['protocol'].lower()}-{m['external_port']}",
            m["risk"],
            f"Port {m['external_port']} is open to the internet for {who}",
            f"Your router forwards {m['protocol']} port {m['external_port']} from the "
            f"internet to {who} (port {m['internal_port']}). Anyone on the internet "
            "can try to reach that device.",
            ROUTER_STEPS
            + "3. Look for 'Port Forwarding', 'Virtual Server' or 'UPnP' menus.\n"
            f"4. Delete the entry for port {m['external_port']} if you do not recognize it.\n"
            "5. Turn UPnP off so it does not come back, then restart the device.",
            [f"{m['protocol']} {m['external_port']} -> {m['internal_ip']}:{m['internal_port']}"
             + (f" ({m['description']})" if m["description"] else "")],
        ))
        findings[-1]["device"] = m.get("device")  # whose name the sentences use
    return findings


def _store(conn, device_id: int, findings: list[dict], now: str) -> None:
    keep = {(device_id, f["key"]) for f in findings}
    stale = conn.execute(
        "SELECT id, device_id, finding_key FROM exposure_findings "
        "WHERE finding_key LIKE 'router-%' AND is_resolved = 0"
    ).fetchall()
    for row in stale:
        if (row["device_id"], row["finding_key"]) not in keep:
            conn.execute("UPDATE exposure_findings SET is_resolved = 1 WHERE id = ?", (row["id"],))
    for f in findings:
        conn.execute(
            """INSERT INTO exposure_findings (
                   device_id, finding_key, severity, title, description,
                   recommendation, evidence, is_resolved, first_seen, last_seen
               ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
               ON CONFLICT(device_id, finding_key) DO UPDATE SET
                   severity = excluded.severity, title = excluded.title,
                   description = excluded.description,
                   recommendation = excluded.recommendation,
                   evidence = excluded.evidence, is_resolved = 0,
                   last_seen = excluded.last_seen""",
            (device_id, f["key"], f["severity"], f["title"], f["description"],
             f["recommendation"], json.dumps(f["evidence"]), now, now),
        )


DEMO_SUMMARY = "This is a demo with a simulated home, so your real router was not checked."
SILENT_SUMMARY = "Your router didn't answer, so it couldn't be checked. Make sure it is on, then try again."


def _summary(findings: list[dict], gateway_ip: str | None, upnp: dict) -> str:
    if not gateway_ip:
        return "Home Radar could not work out which device is your router, so nothing was checked."
    if not findings:
        return "Your router looks fine: its admin page is protected and no apps have opened ports to the internet."
    worst = max(findings, key=lambda f: SEVERITY_ORDER.get(f["severity"], 0))["severity"]
    opened = len(upnp["mappings"])
    things = "1 thing" if len(findings) == 1 else f"{len(findings)} things"
    parts = [f"Found {things} to look at on your router"]
    if opened:
        ports = "1 port" if opened == 1 else f"{opened} ports"
        parts.append(f"including {ports} open to the internet")
    lead = "Needs attention soon: " if worst == "critical" else ""
    return lead + ", ".join(parts) + "."


def _ask_router(gateway_ip: str, devices: list[dict]) -> tuple[dict, dict, bool]:
    """Its admin page, its UPnP service, and whether anything answers there at all.

    Side by side: a router that is off answers none of them, and waiting for one after
    another took ten seconds.
    """
    with ThreadPoolExecutor(max_workers=3) as pool:
        admin = pool.submit(check_admin_page, gateway_ip)
        upnp = pool.submit(check_upnp, gateway_ip, devices)
        alive = pool.submit(probe_gateway, gateway_ip)
        return admin.result(), upnp.result(), alive.result()[0]


class CheckupRunning(RuntimeError):
    """A router checkup is already in progress."""


_running = threading.Lock()


def run_checkup(conn) -> dict:
    if not _running.acquire(blocking=False):
        raise CheckupRunning
    try:
        return _run_checkup(conn)
    finally:
        _running.release()


def _run_checkup(conn) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    simulated = config.simulated_home()
    gateway_ip = None if simulated else find_gateway_ip()
    devices = models.list_devices(conn)
    report: dict = {
        "checked_at": now, "gateway_ip": gateway_ip, "gateway_device_id": None,
        "admin_page": {"http": False, "https": False, "title": None},
        "upnp": {"enabled": False, "mappings": []},
        "findings": [], "summary": "", "all_clear": False,
    }
    if gateway_ip:
        by_ip = models.devices_by_ip(devices)
        gateway_device = by_ip.get(gateway_ip)
        report["gateway_device_id"] = gateway_device["id"] if gateway_device else None
        admin, upnp, alive = _ask_router(gateway_ip, devices)
        for m in upnp["mappings"]:
            dev = by_ip.get(m["internal_ip"])
            m["device_id"] = dev["id"] if dev else None
            named = identity_fields(dev) if dev else None
            # Without a name, the address says more.
            m["device"] = named if named and named["display_name"] != UNKNOWN_NAME else None
            m["risk"] = mapping_risk(m, dev, gateway_ip)
        if not (admin["http"] or admin["https"] or upnp["enabled"] or alive):
            # Nothing was seen, so say so, and leave earlier findings untouched.
            report["summary"] = SILENT_SUMMARY
            models.set_settings(conn, {SETTINGS_KEY: json.dumps(report)})
            return report
        findings = build_findings(admin, upnp, gateway_ip)
        report["admin_page"] = {k: admin[k] for k in ("http", "https", "title")}
        report["admin_page"]["http_redirects_to_https"] = admin["http_redirects_to_https"]
        report["upnp"] = {
            "enabled": upnp["enabled"],
            "mappings": [{k: v for k, v in m.items() if k != "device"} for m in upnp["mappings"]],
        }
        report["findings"] = findings
        if gateway_device:
            _store(conn, gateway_device["id"], findings, now)
        else:
            _store(conn, -1, [], now)  # resolve any leftovers; nothing to store
    # No gateway: nothing was checked, so earlier findings are left untouched.
    report["all_clear"] = bool(gateway_ip) and not report["findings"]
    report["summary"] = (
        DEMO_SUMMARY if simulated else _summary(report["findings"], gateway_ip, report["upnp"])
    )
    models.set_settings(conn, {SETTINGS_KEY: json.dumps(report)})
    return report


def last_report(conn) -> dict | None:
    raw = models.get_setting(conn, SETTINGS_KEY)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None
