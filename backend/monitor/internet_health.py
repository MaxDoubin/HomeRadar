"""Internet health: cheap periodic probes, outage detection, and history.

Each pass takes one small sample (router reachable? upstream DNS answering and
how fast? can we fetch a tiny web page?) and stores it in ``health_samples``.
An outage is opened only after two bad samples in a row so a single dropped
packet never raises a false alarm. A new home that has never been online has no outage:
nothing that worked has stopped working. When it ends we create exactly one plain
English info alert. Slowdowns need three slow samples in a row; they get an
alert only if they lasted at least ``SLOWDOWN_ALERT_MINUTES`` (shorter ones are
recorded in the history but not worth interrupting anybody for).
"""
from __future__ import annotations

import json
import logging
import queue
import random
import socket
import struct
import subprocess  # nosec B404 - fixed argv, no shell
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime, timedelta, timezone
from functools import partial
from typing import TypeVar

from backend import config
from backend.db import models
from backend.tls import https_context

logger = logging.getLogger("homeradar.health")
T = TypeVar("T")

OUTAGE_CONFIRM_SAMPLES = 2
SLOWDOWN_CONFIRM_SAMPLES = 3
SLOWDOWN_ALERT_MINUTES = 10
GATEWAY_PORTS = (53, 80, 443)
PROBE_TIMEOUT = 2.0
WEB_PROBE_LIMIT = 2 * PROBE_TIMEOUT
DNS_PROBE_NAME = "example.com"
MAX_BUCKETS = 144
RANGES = {"24h": timedelta(hours=24), "7d": timedelta(days=7)}

CAUSE_TEXT = {
    "gateway": "The router could not be reached, so the problem is likely the router, Wi-Fi or power.",
    "isp": "The router was reachable, so the problem was likely your internet provider.",
    "dns": "Websites loaded but name lookups failed, so the DNS server you use was the problem. "
    "Switching to a different upstream DNS server in Settings may help.",
    "slow": "Your connection was responding much more slowly than usual.",
}


# ---------------------------------------------------------------- probes

def _at_once(jobs: Sequence[Callable[[], T]], limit: float) -> Iterator[tuple[int, T | None]]:
    """Run small network checks side by side; yields (position, result) as each one ends.

    With the internet down every check runs into its timeout. One after another that took 18
    seconds, just when somebody presses "Check now". After ``limit`` seconds nobody waits for
    a stuck one any longer: looking up a name has no timeout of its own.
    """
    finished: queue.SimpleQueue[tuple[int, T | None]] = queue.SimpleQueue()

    def work(position: int, job: Callable[[], T]) -> None:
        result: T | None = None
        try:
            result = job()
        except Exception:
            logger.exception("A network check failed")
        finished.put((position, result))

    for position, job in enumerate(jobs):
        threading.Thread(target=work, args=(position, job), daemon=True, name="homeradar-health-probe").start()
    deadline = time.monotonic() + limit
    for _ in jobs:
        try:
            yield finished.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            return


def find_default_gateway() -> str | None:
    """Default gateway from /proc/net/route, falling back to `ip route`."""
    try:
        with open("/proc/net/route", encoding="ascii") as handle:
            for line in handle.readlines()[1:]:
                fields = line.split()
                if len(fields) >= 3 and fields[1] == "00000000" and int(fields[3], 16) & 2:
                    return socket.inet_ntoa(struct.pack("<L", int(fields[2], 16)))
    except (OSError, ValueError, IndexError):
        pass
    try:
        out = subprocess.run(  # nosec B603 B607
            ["ip", "route", "show", "default"],
            capture_output=True, text=True, timeout=3, check=False,
        ).stdout.split()
        if "via" in out:
            return out[out.index("via") + 1]
    except (OSError, subprocess.SubprocessError, IndexError):
        pass
    return None


def probe_gateway(ip: str) -> tuple[bool, float | None]:
    """TCP connect to the router; a refused connection still proves it is alive."""
    def answer_time(port: int) -> float | None:
        started = time.monotonic()
        try:
            with socket.create_connection((ip, port), timeout=PROBE_TIMEOUT):
                pass
        except ConnectionRefusedError:
            pass
        except OSError:
            return None
        return round((time.monotonic() - started) * 1000, 1)

    jobs = [partial(answer_time, port) for port in GATEWAY_PORTS]
    for _position, ms in _at_once(jobs, PROBE_TIMEOUT + 1):
        if ms is not None:
            return True, ms
    return False, None


def build_dns_query(name: str = DNS_PROBE_NAME) -> tuple[int, bytes]:
    txid = random.randint(0, 0xFFFF)  # nosec B311 - not a security token
    header = struct.pack(">HHHHHH", txid, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(p)]) + p.encode("ascii") for p in name.split(".")) + b"\x00"
    return txid, header + qname + struct.pack(">HH", 1, 1)


def probe_dns_upstream(upstream: str, port: int | None = None) -> tuple[bool, float | None]:
    txid, query = build_dns_query()
    port = port or config.DNS_UPSTREAM_PORT
    family = socket.AF_INET6 if ":" in upstream else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as sock:
            sock.settimeout(PROBE_TIMEOUT)
            started = time.monotonic()
            sock.sendto(query, (upstream, port))
            data, _ = sock.recvfrom(1024)
            elapsed = (time.monotonic() - started) * 1000
    except OSError:
        return False, None
    if len(data) >= 12 and struct.unpack(">H", data[:2])[0] == txid and data[2] & 0x80:
        return True, round(elapsed, 1)
    return False, None


def probe_https(url: str) -> tuple[bool, float | None]:
    if not url.lower().startswith("https://"):
        return False, None
    try:
        context = https_context()
        # Also trust what this computer trusts, such as a virus scanner that reads web pages.
        context.load_default_certs()
        request = urllib.request.Request(url, headers={"User-Agent": "HomeRadar-health"})
        started = time.monotonic()
        with urllib.request.urlopen(request, timeout=PROBE_TIMEOUT * 2, context=context) as response:  # nosec B310 - https only
            response.read(256)
            ok = response.status < 500
    except Exception:
        return False, None
    return ok, round((time.monotonic() - started) * 1000, 1)


def configured_upstreams(conn) -> list[str]:
    saved = models.get_setting(conn, "dns_upstream")
    if saved:
        values = [v.strip() for v in saved.split(",") if v.strip()]
        if values:
            return values
    return list(config.DNS_UPSTREAMS)


def default_probes() -> dict:
    """Resolved at call time so tests can mock the individual functions."""
    def gateway():
        # In a demo the router out there is not the sample household's: leave it alone.
        ip = None if config.simulated_home() else find_default_gateway()
        if not ip:
            return {"ip": None, "ok": None, "ms": None}
        ok, ms = probe_gateway(ip)
        return {"ip": ip, "ok": ok, "ms": ms}

    def dns(upstreams):
        answers = dict(_at_once([partial(probe_dns_upstream, upstream) for upstream in upstreams], PROBE_TIMEOUT + 1))
        results = []
        for position, upstream in enumerate(upstreams):
            ok, ms = answers.get(position) or (False, None)
            results.append({"upstream": upstream, "ok": ok, "ms": ms})
        return results

    def https():
        for _position, answer in _at_once([partial(probe_https, config.HEALTH_HTTPS_PROBE_URL)], WEB_PROBE_LIMIT):
            return answer or (False, None)
        return False, None

    return {"gateway": gateway, "dns": dns, "https": https}


# ---------------------------------------------------------------- classification

def _is_bad(sample) -> bool:
    return sample["dns_ok"] == 0


def _is_slow(sample) -> bool:
    if sample["dns_ok"] == 0:
        return False
    return bool(
        (sample["dns_ms"] is not None and sample["dns_ms"] > config.HEALTH_SLOW_DNS_MS)
        or (sample["https_ms"] is not None and sample["https_ms"] > config.HEALTH_SLOW_HTTPS_MS)
    )


def classify_cause(sample) -> str:
    if sample["gateway_ok"] == 0:
        return "gateway"
    if sample["https_ok"] == 1:
        return "dns"
    return "isp"


def _parse(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def format_duration(seconds: float) -> str:
    minutes = int(round(seconds / 60))
    if minutes < 1:
        return "less than a minute"
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours, rem = divmod(minutes, 60)
    text = f"{hours} hour{'s' if hours != 1 else ''}"
    return text + (f" {rem} minute{'s' if rem != 1 else ''}" if rem else "")


def _local_time(dt: datetime) -> str:
    try:
        local = dt.astimezone()
        return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"
    except Exception:
        return dt.strftime("%H:%M UTC")


def outage_summary(row: dict, now: datetime | None = None) -> str:
    start = _parse(row["started_at"])
    end = _parse(row["ended_at"]) if row["ended_at"] else (now or datetime.now(timezone.utc))
    length = format_duration((end - start).total_seconds())
    when = _local_time(start)
    if row["kind"] == "slowdown":
        return f"Your internet was slow for {length} starting at {when}"
    if not row["ended_at"]:
        return f"Your internet has been down for {length}, since {when}"
    return f"Your internet was down for {length} starting at {when}"


# ---------------------------------------------------------------- the check

def _recent(conn, count: int) -> list:
    """Newest-first samples that form one unbroken run.

    If Home Radar was switched off for a while (a power cut, say), samples from
    before the gap must not be counted together with samples after it, or one
    bad reading after a restart would instantly look like a long outage.
    """
    rows = conn.execute("SELECT * FROM health_samples ORDER BY id DESC LIMIT ?", (count,)).fetchall()
    max_gap = max(300, 3 * config.HEALTH_CHECK_INTERVAL_SECONDS)
    run = rows[:1]
    for row in rows[1:]:
        gap = (_parse(run[-1]["created_at"]) - _parse(row["created_at"])).total_seconds()
        if gap < 0 or gap > max_gap:
            break
        run.append(row)
    return run


def _open_row(conn, kind: str):
    return conn.execute(
        "SELECT * FROM health_outages WHERE kind = ? AND ended_at IS NULL ORDER BY id DESC LIMIT 1", (kind,)
    ).fetchone()


def _close(conn, row, now: datetime, *, alert: bool) -> None:
    started = _parse(row["started_at"])
    seconds = (now - started).total_seconds()
    alert_id = row["alert_id"]
    if alert and alert_id is None:
        text = CAUSE_TEXT.get(row["cause"], "")
        when = _local_time(started)
        length = format_duration(seconds)
        title = (
            f"Your internet was slow for {length} starting at {when}"
            if row["kind"] == "slowdown"
            else f"Your internet was down for {length} starting at {when}"
        )
        alert_id = models.create_alert(conn, None, "info", title, text)
    conn.execute(
        "UPDATE health_outages SET ended_at = ?, alert_id = ? WHERE id = ? AND ended_at IS NULL",
        (now.isoformat(), alert_id, row["id"]),
    )


def _open(conn, kind: str, cause: str, now: datetime, since: str, detail: dict) -> None:
    conn.execute(
        "INSERT INTO health_outages (kind, cause, started_at, detail) VALUES (?, ?, ?, ?)",
        (kind, cause, since, json.dumps(detail)),
    )


def cleanup_old_samples(conn, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=max(1, config.HEALTH_RETENTION_DAYS))).isoformat()
    return conn.execute("DELETE FROM health_samples WHERE created_at < ?", (cutoff,)).rowcount


def run_health_check(conn, probes: dict | None = None, now: datetime | None = None) -> dict:
    """Take one sample, store it, update outage state. Returns the stored sample."""
    now = now or datetime.now(timezone.utc)
    probes = probes or default_probes()

    try:
        gw = probes["gateway"]() or {}
    except Exception:
        logger.exception("Router probe failed")
        gw = {}
    try:
        dns_results = probes["dns"](configured_upstreams(conn)) or []
    except Exception:
        logger.exception("DNS probe failed")
        dns_results = []
    if config.HEALTH_HTTPS_PROBE_ENABLED:
        try:
            https_ok_raw, https_ms = probes["https"]()
        except Exception:
            logger.exception("Web probe failed")
            https_ok_raw, https_ms = None, None
        https_ok = None if https_ok_raw is None else int(bool(https_ok_raw))
    else:
        https_ok, https_ms = None, None

    answering = [r for r in dns_results if r.get("ok")]
    dns_ms = min((r["ms"] for r in answering if r.get("ms") is not None), default=None)
    gw_ok = gw.get("ok")
    conn.execute(
        """INSERT INTO health_samples
           (created_at, gateway_ip, gateway_ok, gateway_ms, dns_ok, dns_ms, dns_detail, https_ok, https_ms)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            now.isoformat(), gw.get("ip"), None if gw_ok is None else int(bool(gw_ok)), gw.get("ms"),
            int(bool(answering)) if dns_results else None, dns_ms, json.dumps(dns_results),
            https_ok, https_ms,
        ),
    )

    recent = _recent(conn, SLOWDOWN_CONFIRM_SAMPLES)
    latest = recent[0]
    outage = _open_row(conn, "outage")
    slow = _open_row(conn, "slowdown")

    # Outages
    if outage:
        if not _is_bad(latest):
            _close(conn, outage, now, alert=True)
    elif (
        len(recent) >= OUTAGE_CONFIRM_SAMPLES
        and all(_is_bad(s) for s in recent[:OUTAGE_CONFIRM_SAMPLES])
        and _ever_online(conn)
    ):
        first = recent[OUTAGE_CONFIRM_SAMPLES - 1]
        _open(conn, "outage", classify_cause(latest), now, first["created_at"],
              {"gateway_ip": latest["gateway_ip"]})
        if slow:
            _close(conn, slow, now, alert=False)
            slow = None

    # Slowdowns
    if slow:
        if not _is_slow(latest):
            seconds = (now - _parse(slow["started_at"])).total_seconds()
            _close(conn, slow, now, alert=seconds >= SLOWDOWN_ALERT_MINUTES * 60)
    elif (
        not _open_row(conn, "outage")
        and len(recent) >= SLOWDOWN_CONFIRM_SAMPLES
        and all(_is_slow(s) for s in recent[:SLOWDOWN_CONFIRM_SAMPLES])
    ):
        _open(conn, "slowdown", "slow", now, recent[-1]["created_at"],
              {"dns_ms": latest["dns_ms"], "https_ms": latest["https_ms"]})

    cleanup_old_samples(conn, now)
    return dict(latest)


# ---------------------------------------------------------------- reading

def current_status(conn, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    latest = conn.execute("SELECT * FROM health_samples ORDER BY id DESC LIMIT 1").fetchone()
    outage = _open_row(conn, "outage")
    slow = _open_row(conn, "slowdown")
    open_row = outage or slow
    never_online = latest is not None and _is_bad(latest) and not outage and not _ever_online(conn)
    if latest is None:
        status, headline = "unknown", "No internet checks have run yet."
    elif outage:
        status = "offline"
        headline = {
            "gateway": "Your internet is down. Your router can't be reached, so check its power and Wi-Fi.",
            "isp": "Your internet is down. Your router is fine, so your internet provider may have a problem.",
            "dns": "Websites are failing to look up addresses. Try switching your upstream DNS server.",
        }.get(outage["cause"], "Your internet is down.")
    elif never_online:
        status = "offline"
        headline = (
            "This computer hasn't reached the internet yet. "
            "Check that your router is on and that this computer is connected to it."
        )
    elif _is_bad(latest) or slow:
        status = "degraded"
        headline = (
            "Your internet is slower than usual." if slow
            else "Your internet had a brief hiccup. We're keeping an eye on it."
        )
    else:
        status, headline = "online", "Your internet is working normally."
    dns_detail = json.loads(latest["dns_detail"]) if latest and latest["dns_detail"] else []
    return {
        "status": status,
        "headline": headline,
        "never_online": never_online,
        "simulated_home": config.simulated_home(),
        "last_checked_at": latest["created_at"] if latest else None,
        "gateway": {"ip": latest["gateway_ip"], "ok": _b(latest["gateway_ok"]), "ms": latest["gateway_ms"]} if latest else None,
        "dns": {"ok": _b(latest["dns_ok"]), "ms": latest["dns_ms"], "upstreams": dns_detail} if latest else None,
        "https": {"ok": _b(latest["https_ok"]), "ms": latest["https_ms"]} if latest else None,
        "open_outage": _outage_dict(open_row, now) if open_row else None,
    }


def _ever_online(conn) -> bool:
    """Has any check ever worked? Old checks are deleted, but an outage only opens after a
    good one, so a recorded outage answers it too."""
    return conn.execute(
        """SELECT EXISTS (SELECT 1 FROM health_samples WHERE dns_ok = 1 OR https_ok = 1)
               OR EXISTS (SELECT 1 FROM health_outages)"""
    ).fetchone()[0] == 1


def _b(value):
    return None if value is None else bool(value)


def _outage_dict(row, now: datetime | None = None) -> dict:
    data = dict(row)
    start = _parse(data["started_at"])
    end = _parse(data["ended_at"]) if data["ended_at"] else (now or datetime.now(timezone.utc))
    data["duration_seconds"] = max(0, int((end - start).total_seconds()))
    data["ongoing"] = data["ended_at"] is None
    data["cause_text"] = CAUSE_TEXT.get(data["cause"], "")
    data["summary"] = outage_summary(data, now)
    return data


def list_outages(conn, limit: int = 50, now: datetime | None = None) -> list[dict]:
    rows = conn.execute("SELECT * FROM health_outages ORDER BY started_at DESC, id DESC LIMIT ?", (limit,)).fetchall()
    return [_outage_dict(r, now) for r in rows]


def _avg(values):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 1) if values else None


def history(conn, range_key: str = "24h", now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    span = RANGES[range_key]
    start = now - span
    bucket_seconds = span.total_seconds() / MAX_BUCKETS
    rows = conn.execute(
        "SELECT * FROM health_samples WHERE created_at >= ? ORDER BY created_at", (start.isoformat(),)
    ).fetchall()
    buckets: dict[int, list] = {}
    for row in rows:
        index = min(MAX_BUCKETS - 1, int((_parse(row["created_at"]) - start).total_seconds() // bucket_seconds))
        buckets.setdefault(max(0, index), []).append(row)
    out = []
    for index in sorted(buckets):
        group = buckets[index]
        dns = [r["dns_ms"] for r in group if r["dns_ms"] is not None]
        web = [r["https_ms"] for r in group if r["https_ms"] is not None]
        up = sum(1 for r in group if not _is_bad(r))
        out.append({
            "start": (start + timedelta(seconds=index * bucket_seconds)).isoformat(),
            "samples": len(group),
            "availability_pct": round(100 * up / len(group), 1),
            "gateway_ms_avg": _avg([r["gateway_ms"] for r in group]),
            "dns_ms_avg": _avg(dns), "dns_ms_min": min(dns, default=None), "dns_ms_max": max(dns, default=None),
            "https_ms_avg": _avg(web), "https_ms_min": min(web, default=None), "https_ms_max": max(web, default=None),
        })
    total_up = sum(1 for r in rows if not _is_bad(r))
    return {
        "range": range_key,
        "bucket_seconds": int(bucket_seconds),
        "availability_pct": round(100 * total_up / len(rows), 1) if rows else None,
        "buckets": out,
    }


