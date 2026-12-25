"""Approve-before-access quarantine and guest passes (Group C: family).

``quarantine_mode`` is a household setting: ``off`` | ``block`` | ``guest_limited``.

Why it defaults to OFF: a device that suddenly has no internet can lock a family
out of their smart-home or work gear. Turning the mode on only affects devices
first seen AFTER it is enabled. Devices already known, the appliance itself and
the router/gateway are never quarantined, and switching the mode back to ``off``
releases every quarantined device immediately.

State lives in the additive ``device_quarantine`` table. A device is quarantined
while ``quarantined = 1``; an unexpired ``guest_pass_until`` temporarily lifts it.
Expiry is evaluated lazily at decision time and swept by ``expire_guest_passes``.
All functions take an optional injectable ``now`` (timezone-aware datetime).
"""
from __future__ import annotations

import ipaddress
import re
import socket
import subprocess  # nosec B404 - fixed argv, no shell, used only to read the route table
import sys
import time
from datetime import datetime, timedelta, timezone

from backend.activity import record_event
from backend.dns import categories
from backend.dns.policy import PolicyDecision, evaluate_policy
from backend.insights.naming import identity_fields

MODES = ("off", "block", "guest_limited")
MODE_KEY = "quarantine_mode"
ACTIVATED_KEY = "quarantine_activated_at"
QUARANTINE_CATEGORY = categories.QUARANTINE
WAITING_REASON = "waiting for approval"
EXPLANATION = (
    "Quarantine is off by default because a device that is suddenly offline can lock a "
    "family out of smart-home or work equipment. When on, only devices first seen AFTER "
    "it is enabled wait for your approval; devices already on your network, this "
    "appliance and your router are never quarantined. Turning it off releases everyone."
)
_MODE_CHANGE_DETAIL = {
    "off": "Quarantine was turned off: new devices can use the internet right away",
    "block": "Quarantine was turned on: new devices wait for your approval before going online",
    "guest_limited": "Quarantine was set to guest mode: new devices get limited access until you approve them",
}
ALERT_TITLE = "New device waiting for approval"
NEW_DEVICE_TITLE = "New device connected"
MAX_GUEST_HOURS = 168


class QuarantineDecision(PolicyDecision):
    """A PolicyDecision that also carries the block category to log."""

    block_category: str | None = None

    def __init__(self, blocked: bool, reason: str | None = None, block_category: str | None = None):
        super().__init__(blocked, reason)
        object.__setattr__(self, "block_category", block_category)


def _now(now: datetime | None = None) -> datetime:
    return now or datetime.now(timezone.utc)


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _record_event(conn, device_id: int, event_type: str, detail: str, now: datetime) -> None:
    record_event(conn, event_type, detail, device_id=device_id, created_at=now.isoformat())


# ---- settings -------------------------------------------------------------

def get_mode(conn) -> str:
    from backend.db import models

    mode = models.get_setting(conn, MODE_KEY, "off")
    return mode if mode in MODES else "off"


def set_mode(conn, mode: str, now: datetime | None = None) -> dict:
    from backend.db import models

    if mode not in MODES:
        raise ValueError(f"quarantine_mode must be one of {', '.join(MODES)}")
    previous = get_mode(conn)
    values = {MODE_KEY: mode}
    if previous == "off" and mode != "off":
        values[ACTIVATED_KEY] = _now(now).isoformat()
    models.set_settings(conn, values)
    if "off" in (previous, mode):
        # Off releases everyone for good, as EXPLANATION promises: turning it on again holds
        # devices that join from then on, never one that was let in meanwhile. Also done when
        # turning it on, for devices an older version left marked while it was off.
        conn.execute("UPDATE device_quarantine SET quarantined = 0, guest_pass_until = NULL")
        _settle_alerts(conn, "title = ?", (ALERT_TITLE,))
    if mode != previous:
        record_event(
            conn, "protection_changed", _MODE_CHANGE_DETAIL[mode],
            meta={"setting": MODE_KEY, "value": mode, "previous": previous},
            created_at=_now(now).isoformat(),
        )
    return get_settings(conn)


def get_settings(conn) -> dict:
    from backend.db import models

    return {
        "mode": get_mode(conn),
        "modes": list(MODES),
        "activated_at": models.get_setting(conn, ACTIVATED_KEY),
        "explanation": EXPLANATION,
    }


# ---- infrastructure detection (self / gateway) ---------------------------

def _gateway_ips() -> set[str]:
    """Default-gateway IPv4 addresses, from the system's own routing table."""
    return _gateway_ips_linux() or _gateway_ips_from_command()


# Desktop installs run on macOS and Windows, which have no /proc. The answer is kept for
# a while: this is asked once per new device, and starting a program is slow.
_GATEWAY_COMMANDS: dict[str, tuple[tuple[str, ...], str]] = {
    "darwin": (("route", "-n", "get", "default"), r"gateway:\s*(\d+\.\d+\.\d+\.\d+)"),
    "win32": (("route", "print", "-4", "0.0.0.0"), r"0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)"),  # nosec B104 - an argument, nothing listens
}
_GATEWAY_CACHE_SECONDS = 60.0
_gateway_cache: tuple[float, frozenset[str]] = (0.0, frozenset())


def _gateway_ips_from_command() -> set[str]:
    global _gateway_cache
    if sys.platform not in _GATEWAY_COMMANDS:
        return set()
    if time.monotonic() < _gateway_cache[0]:
        return set(_gateway_cache[1])
    command, pattern = _GATEWAY_COMMANDS[sys.platform]
    try:
        out = subprocess.run(  # nosec B603 B607 - fixed argv, reads the routing table
            command, capture_output=True, text=True, timeout=3, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    found = frozenset(re.findall(pattern, out))
    _gateway_cache = (time.monotonic() + _GATEWAY_CACHE_SECONDS, found)
    return set(found)


def _gateway_ips_linux() -> set[str]:
    found: set[str] = set()
    try:
        with open("/proc/net/route", encoding="ascii") as handle:
            next(handle, None)
            for line in handle:
                fields = line.split()
                if len(fields) > 2 and fields[1] == "00000000":
                    raw = bytes.fromhex(fields[2])[::-1]
                    found.add(str(ipaddress.IPv4Address(raw)))
    except (OSError, ValueError):
        pass
    return found


def _local_ips() -> set[str]:
    """This appliance's own addresses. A UDP connect sends no packets."""
    found = {"127.0.0.1"}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            found.add(sock.getsockname()[0])
    except OSError:
        pass
    return found


def is_infrastructure(ip: str | None, device_type: str | None) -> bool:
    """True for the router/gateway or the appliance itself (never quarantined).

    The router is recognised by its address in this machine's routing table. The device
    type does not count: it comes from what a device says about itself, so any guest
    could skip approval by calling itself a router. Only when the system will not say
    which device the router is does the type decide, because holding the real router
    could take the whole home offline.
    """
    gateways = _gateway_ips()
    if not gateways and device_type == "router":
        return True
    return bool(ip) and (ip in gateways or ip in _local_ips())


# ---- new devices that are not in the list yet -----------------------------

# Addresses of devices the scanner has seen but not stored: a flood of invented devices
# makes real ones wait. They live in memory only, so a flood cannot fill the database.
_unlisted: frozenset[str] = frozenset()


def hold_unlisted(addresses: set[str]) -> None:
    """Replace the addresses of the new devices that still wait to be stored."""
    global _unlisted
    # Only read the routing table when somebody is waiting: this runs after every scan.
    _unlisted = frozenset(addresses - _gateway_ips() - _local_ips()) if addresses else frozenset()


def release_unlisted(ip: str) -> None:
    """A device we already know turned out to be at this address."""
    global _unlisted
    _unlisted = _unlisted - {ip}


def held_addresses(conn) -> frozenset[str]:
    """Addresses without internet until their device is stored and somebody approves it."""
    return _unlisted if get_mode(conn) == "block" else frozenset()


# ---- lifecycle ------------------------------------------------------------

def on_new_device(conn, device_id: int, ip: str | None, device_type: str | None = None,
                  now: datetime | None = None) -> bool:
    """Called once when a brand-new device is inserted. Returns True if quarantined."""
    if get_mode(conn) == "off" or is_infrastructure(ip, device_type):
        return False
    stamp = _now(now)
    conn.execute(
        """INSERT OR IGNORE INTO device_quarantine (device_id, quarantined, quarantined_at)
           VALUES (?, 1, ?)""",
        (device_id, stamp.isoformat()),
    )
    _record_event(conn, device_id, "device_quarantined", WAITING_REASON, stamp)
    return True


def on_authorization_changed(conn, device_id: int, state: int, now: datetime | None = None) -> None:
    """Approving (state 1) lifts quarantine. Pending/blocked leave it untouched:
    a blocked device stays blocked through ``is_authorized == 2``. Either answer
    also settles the open "is this yours?" alerts, wherever it was given."""
    if state in (1, 2):
        _settle_alerts(conn, "device_id = ? AND title IN (?, ?)", (device_id, ALERT_TITLE, NEW_DEVICE_TITLE))
    if state != 1:
        return
    cur = conn.execute(
        """UPDATE device_quarantine SET quarantined = 0, guest_pass_until = NULL
           WHERE device_id = ? AND quarantined = 1""",
        (device_id,),
    )
    if cur.rowcount:
        _record_event(conn, device_id, "device_approved", "quarantine lifted", _now(now))


def _settle_alerts(conn, where: str, params: tuple) -> None:
    """Mark open alerts handled once nothing is left to decide about them."""
    from backend.db import models

    sql = f"SELECT id FROM alerts WHERE is_resolved = 0 AND {where}"  # nosec B608: fixed fragments, values are bound
    for row in conn.execute(sql, params).fetchall():
        models.resolve_alert(conn, row["id"])


def _row(conn, device_id: int):
    return conn.execute(
        "SELECT * FROM device_quarantine WHERE device_id = ?", (device_id,)
    ).fetchone()


def guest_pass_active(row, now: datetime) -> bool:
    until = _parse(row["guest_pass_until"]) if row else None
    return bool(until and until > now)


def is_quarantined(conn, device_id: int | None, now: datetime | None = None) -> bool:
    """True while the device waits for approval. Mode ``off`` never quarantines;
    an active guest pass lifts it; an expired pass quarantines again."""
    if device_id is None or get_mode(conn) == "off":
        return False
    row = _row(conn, device_id)
    if row is None or not row["quarantined"]:
        return False
    return not guest_pass_active(row, _now(now))


def expire_guest_passes(conn, now: datetime | None = None) -> list[int]:
    """Sweep expired passes back to plain quarantine and record the events."""
    stamp = _now(now)
    expired = []
    for row in conn.execute(
        "SELECT device_id, guest_pass_until FROM device_quarantine WHERE guest_pass_until IS NOT NULL"
    ).fetchall():
        until = _parse(row["guest_pass_until"])
        if until is None or until <= stamp:
            conn.execute(
                "UPDATE device_quarantine SET guest_pass_until = NULL WHERE device_id = ?",
                (row["device_id"],),
            )
            _record_event(conn, row["device_id"], "guest_pass_expired", "returned to quarantine", stamp)
            expired.append(row["device_id"])
    return expired


def start_guest_pass(conn, device_id: int, hours: int, now: datetime | None = None) -> str:
    """Grant a pass for ``hours`` (1..168). Raises ValueError if the device is not waiting."""
    if not 1 <= hours <= MAX_GUEST_HOURS:
        raise ValueError(f"hours must be between 1 and {MAX_GUEST_HOURS}")
    row = _row(conn, device_id)
    device = conn.execute("SELECT is_authorized FROM devices WHERE id = ?", (device_id,)).fetchone()
    if row is None or not row["quarantined"] or device is None or device["is_authorized"] == 2:
        raise ValueError("device is not waiting for approval")
    stamp = _now(now)
    until = (stamp + timedelta(hours=hours)).isoformat()
    conn.execute(
        "UPDATE device_quarantine SET guest_pass_until = ? WHERE device_id = ?", (until, device_id)
    )
    _record_event(conn, device_id, "guest_pass_started", f"{hours} hour(s)", stamp)
    return until


def end_guest_pass(conn, device_id: int, now: datetime | None = None) -> bool:
    row = _row(conn, device_id)
    if row is None or not row["guest_pass_until"]:
        return False
    conn.execute("UPDATE device_quarantine SET guest_pass_until = NULL WHERE device_id = ?", (device_id,))
    _record_event(conn, device_id, "guest_pass_expired", "ended early", _now(now))
    return True


_WAITING_KEYS = ("id", "mac", "ip", "first_seen", "is_authorized", "quarantined_at", "guest_pass_until")


def list_waiting(conn, now: datetime | None = None) -> list[dict]:
    """Devices waiting for approval or on a guest pass, with remaining pass time."""
    stamp = _now(now)
    expire_guest_passes(conn, stamp)
    items = []
    rows = conn.execute(
        """SELECT d.*, q.quarantined_at, q.guest_pass_until
           FROM device_quarantine q JOIN devices d ON d.id = q.device_id
           WHERE q.quarantined = 1 AND d.is_authorized != 2
           ORDER BY q.quarantined_at DESC"""
    ).fetchall()
    for row in rows:
        until = _parse(row["guest_pass_until"])
        active = bool(until and until > stamp)
        item = {key: row[key] for key in _WAITING_KEYS}
        item.update(identity_fields(dict(row)))
        item["status"] = "guest_pass" if active else "waiting"
        item["guest_pass_remaining_seconds"] = int((until - stamp).total_seconds()) if until and active else None
        items.append(item)
    return items


# ---- DNS / alert integration ---------------------------------------------

def guest_limited_policy(conn, device_id: int, domain: str, now: datetime | None = None) -> PolicyDecision:
    """Policy for a quarantined device in ``guest_limited`` mode.

    Fans out to the device's own per-device policy (pauses, custom rules, quiet
    hours) so it stays limited by whatever the family configured; group B's
    category settings plug in here later.
    """
    from backend.db import models

    return evaluate_policy(models.get_device_policy(conn, device_id), domain, now)


def dns_decision(conn, device_id: int | None, domain: str, now: datetime | None = None) -> PolicyDecision | None:
    """Decision for a quarantined device, or None when quarantine does not apply."""
    if device_id is None or not is_quarantined(conn, device_id, now):
        return None
    if get_mode(conn) == "guest_limited":
        return guest_limited_policy(conn, device_id, domain, now)
    return waiting_decision()


def waiting_decision() -> PolicyDecision:
    return QuarantineDecision(True, WAITING_REASON, QUARANTINE_CATEGORY)


def new_device_alert_text(conn, device_id: int, label: str, default: str) -> tuple[str, str]:
    """(title, description) for a new-device alert, explaining quarantine if it applies."""
    if not is_quarantined(conn, device_id):
        return NEW_DEVICE_TITLE, default
    access = (
        "it has limited guest access until you approve it"
        if get_mode(conn) == "guest_limited"
        else "it has no internet until you approve it"
    )
    return ALERT_TITLE, f"{label} joined your network and is waiting for approval; {access}."


def _undecided_devices(conn) -> set[int]:
    """Devices still held for approval, a running guest pass included (it ends)."""
    if get_mode(conn) == "off":
        return set()
    return {
        row["device_id"]
        for row in conn.execute(
            """SELECT q.device_id FROM device_quarantine q JOIN devices d ON d.id = q.device_id
               WHERE q.quarantined = 1 AND d.is_authorized != 2"""
        )
    }


def decorate_alerts(conn, alerts: list[dict]) -> list[dict]:
    """Add ``actions`` (additive field) to quarantine alerts: Approve and Block while
    the device waits, an empty list once it was approved, blocked or released."""
    undecided: set[int] | None = None
    for alert in alerts:
        if alert.get("title") != ALERT_TITLE:
            continue
        if undecided is None:
            undecided = _undecided_devices(conn)
        if alert.get("is_resolved") or alert.get("device_id") not in undecided:
            alert["actions"] = []
            continue
        path = f"/devices/{alert['device_id']}/authorization"
        alert["actions"] = [
            {"id": "approve", "label": "Approve", "method": "PATCH", "path": path, "body": {"state": 1}},
            {"id": "block", "label": "Block", "method": "PATCH", "path": path, "body": {"state": 2}},
        ]
    return alerts
