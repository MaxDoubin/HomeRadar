"""Concurrent UDP/TCP DNS proxy with blocking, attribution, and safe failure behavior."""
from __future__ import annotations

import ipaddress
import json
import logging
import queue
import secrets
import socket
import struct
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from dnslib import A, AAAA, DNSHeader, DNSRecord, EDNS0, EDNSOption, QTYPE, RCODE, RD, RR, SOA

from backend import config, quarantine  # Group C: family
from backend.db import get_conn, models
from backend.discovery import neighbor_scanner
from backend.dns import bypass, connection_test, essential
from backend.dns.blocklists import BlocklistManager
from backend.dns.cache import (
    DNSCache, alias_targets, echo_question, may_have_aliases, question_end,
    request_cache_key,
)
from backend.dns import categories as dns_categories
from backend.dns.category_lists import CategoryManager, all_device_modes
from backend.dns.decision import BLOCK, REWRITE, Decision, QueryContext, decide
from backend.dns.policy import household_now

logger = logging.getLogger("homeradar.dns")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
# One alert per device and dangerous domain per day, however often it retries.
ALERT_WINDOW_MINUTES = 24 * 60
# Lookups stored in the history per client address. Far above what a person browsing
# causes; a device in a loop (or trying to fill the disk) is still answered and
# filtered, but no longer written down line by line.
LOG_ROWS_PER_SECOND = 20.0
LOG_ROWS_BURST = 600.0


def block_alert_key(category: str | None, domain: str | None) -> str:
    """Dedupe key for a block alert: one open alert per device, category and domain."""
    return f"blocked-dns:{category or 'unknown'}:{(domain or '').rstrip('.').lower()}"


@dataclass(frozen=True)
class QueryDecision:
    domain: str
    query_type: str
    blocked: bool
    reason: str | None


def inspect_query(payload: bytes, blocklists: BlocklistManager) -> QueryDecision:
    request = DNSRecord.parse(payload)
    if not request.questions:
        raise ValueError("DNS request contains no question")
    question = request.questions[0]
    domain = str(question.qname).rstrip(".").lower()
    query_type = QTYPE.get(question.qtype, str(question.qtype))
    blocked = blocklists.is_blocked(domain)
    return QueryDecision(domain, query_type, blocked, "community blocklist" if blocked else None)


def error_response(payload: bytes, rcode: int = RCODE.NXDOMAIN) -> bytes:
    request = DNSRecord.parse(payload)
    reply = request.reply()
    reply.header = DNSHeader(
        id=request.header.id,
        qr=1,
        aa=0,
        ra=1,
        rd=request.header.rd,
        rcode=rcode,
    )
    return reply.pack()


def blocked_response(payload: bytes) -> bytes:
    return error_response(payload, RCODE.NXDOMAIN)


def normalize_custom_records(custom_records: str | None) -> dict[str, str]:
    """Parse the household's custom DNS records into {lowercase name: ip}.

    Keys are case-insensitive and may be written with a trailing dot; entries
    whose value is not an IP address are ignored.
    """
    if not custom_records:
        return {}
    try:
        records = json.loads(custom_records)
    except (TypeError, ValueError):
        return {}
    if not isinstance(records, dict):
        return {}
    normalized: dict[str, str] = {}
    for name, value in records.items():
        if not isinstance(name, str) or not isinstance(value, str):
            continue
        key = name.strip().lower().rstrip(".")
        try:
            ipaddress.ip_address(value.strip())
        except ValueError:
            continue
        if key:
            normalized[key] = value.strip()
    return normalized


_CLASSIC_UDP_LIMIT = 512
# Largest UDP reply we ever send, whatever buffer the client advertises (the DNS Flag
# Day 2020 value: fits one unfragmented packet on any sane path). A UDP source address
# can be forged, so a 40-byte query asking for a 4 KB reply made the appliance a
# reflection amplifier (DNS-FZ-20); bigger answers are sent as TC=1 and the client
# fetches them over TCP, which cannot be spoofed.
_MAX_UDP_LIMIT = 1232
_ALLOWLIST_SOURCES = frozenset({"device allowlist", "household allowlist"})


def udp_size_limit(request_payload: bytes) -> int:
    """Largest UDP reply the client gets: 512 bytes without EDNS, otherwise its
    advertised buffer size, never above ``_MAX_UDP_LIMIT``."""
    try:
        request = DNSRecord.parse(request_payload)
    except Exception:
        return _CLASSIC_UDP_LIMIT
    for record in request.ar:
        if record.rtype == QTYPE.OPT:
            return max(_CLASSIC_UDP_LIMIT, min(int(record.rclass), _MAX_UDP_LIMIT))
    return _CLASSIC_UDP_LIMIT


def truncate_for_udp(request_payload: bytes, response: bytes) -> bytes:
    """Mark replies too big for the client's UDP buffer as truncated (TC=1)
    with no records, so the client retries over TCP instead of dropping them."""
    if len(response) <= _CLASSIC_UDP_LIMIT or len(response) <= udp_size_limit(request_payload):
        return response
    try:
        record = DNSRecord.parse(response)
    except Exception:
        return response
    record.rr = []
    record.auth = []
    record.ar = [item for item in record.ar if item.rtype == QTYPE.OPT]
    record.header.tc = 1
    return record.pack()


def client_is_allowed(client_ip: str) -> bool:
    """Refuse public-source clients unless explicitly enabled.

    Home Radar is a household resolver, not a public recursive DNS service.
    RFC1918/ULA, loopback, link-local, and carrier-grade NAT ranges are accepted.
    """
    if config.DNS_ALLOW_PUBLIC_CLIENTS:
        return True
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    for network in config.DNS_ALLOWED_NETWORKS:
        try:
            if address in ipaddress.ip_network(network, strict=False):
                return True
        except ValueError:
            continue
    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or (address.version == 4 and address in _CGNAT)
    )




# --- helpers for the hardened server ------------------------------------------------

_STALE_ERROR_LOG_SECONDS = 10.0
_UPSTREAM_RECOVERY_SECONDS = 30.0
_EDE_BLOCKED = 15   # RFC 8914 "Blocked"
_EDE_FILTERED = 17  # RFC 8914 "Filtered"
_MAX_ALIASES = 16   # alias targets checked per answer; real chains are 1-4 long


class UpstreamError(Exception):
    """An upstream answered, but not with something we can hand to a client."""


def header_reply(payload: bytes, rcode: int) -> bytes | None:
    """A bare header-only error reply (no parsing of the question needed)."""
    if len(payload) < 12:
        return None
    ident, flags = struct.unpack("!HH", payload[:4])
    out_flags = 0x8000 | (flags & 0x7800) | (flags & 0x0100) | 0x0080 | rcode
    return struct.pack("!HHHHHH", ident, out_flags, 0, 0, 0, 0)


def overload_reply(payload: bytes) -> bytes | None:
    """SERVFAIL for a query we are shedding, built from the raw bytes.

    Same packet ``error_response(payload, SERVFAIL)`` produces, without parsing: this
    runs once per shed lookup while the upstream is down or flooded, exactly when
    every microsecond spent here delays the blocked and cached answers queued behind.
    None when the question cannot be sliced out safely (the caller falls back).
    """
    end = question_end(payload)
    if end is None or len(payload) < end + 4:
        return None
    ident, flags = struct.unpack("!HH", payload[:4])
    out_flags = 0x8000 | (flags & 0x0100) | 0x0080 | RCODE.SERVFAIL
    return struct.pack("!HHHHHH", ident, out_flags, 1, 0, 0, 0) + payload[12:end + 4]


def plain_query_counts(payload: bytes) -> bool:
    """True when the header announces one question, no answers and at most one extra
    record (the EDNS OPT), which is all a real client ever sends.

    Checked BEFORE parsing: a 4 KB packet with hundreds of records whose names are
    chained compression pointers takes the parser half a second, so a few of them a
    second would stop DNS for the whole home.
    """
    if len(payload) < 12:
        return False
    questions, answers, authority, additional = struct.unpack("!HHHH", payload[4:12])
    return questions == 1 and answers == 0 and authority == 0 and additional <= 1


def upstream_query(payload: bytes, request: DNSRecord, ident: int) -> bytes:
    """The packet sent to the upstream: the question, and only the EDNS buffer size and
    DNSSEC flag of the client's extra record.

    EDNS options can name the device that asked (some routers add its MAC address or
    its private IP when they forward DNS), and the upstream has no use for them.
    """
    end = question_end(payload)
    if end is None or len(payload) < end + 4:
        return ident.to_bytes(2, "big") + payload[2:]
    opt = next((r for r in request.ar if r.rtype == QTYPE.OPT), None)
    extra = b"" if opt is None else struct.pack(
        "!BHHIH", 0, QTYPE.OPT, max(_CLASSIC_UDP_LIMIT, int(opt.rclass)), opt.ttl & 0x8000, 0
    )
    header = struct.pack("!H", ident) + payload[2:4] + struct.pack("!HHHH", 1, 0, 0, 1 if extra else 0)
    return header + payload[12:end + 4] + extra


_HOME_SUFFIXES = (".local", ".localhost", ".localdomain", ".lan", ".home", ".internal", ".home.arpa")
# Asked about top-level domains themselves by validating clients; never about a home name.
_ZONE_TYPES = frozenset({QTYPE.NS, QTYPE.SOA, QTYPE.DS, QTYPE.DNSKEY})


def is_home_name(domain: str, qtype: int) -> bool:
    """True for names that only mean something inside a home: "emma-iphone.lan", "wpad",
    or the reverse lookup of a private address (RFC 6303, 6761, 6762, 8375)."""
    if not domain:
        return False
    if "." not in domain:
        return qtype not in _ZONE_TYPES
    if domain.endswith(_HOME_SUFFIXES) or domain == "home.arpa":
        return True
    if domain.endswith(".in-addr.arpa"):
        labels = domain.split(".")[-4:-2][::-1]
        first = labels[0]
        second = int(labels[1]) if len(labels) > 1 and labels[1].isdecimal() else -1
        return (
            first in ("10", "127") or (first == "192" and second == 168)
            or (first == "169" and second == 254) or (first == "172" and 16 <= second <= 31)
        )
    if domain.endswith(".ip6.arpa"):
        start = "".join(domain.split(".")[:-2][::-1])
        return start.startswith(("fc", "fd", "fe8", "fe9", "fea", "feb")) or start == "0" * 31 + "1"
    return False


def classify_request(payload: bytes) -> tuple[DNSRecord | None, bytes | None]:
    """Return ``(request, None)`` for a normal query, or ``(None, reply_or_None)``.

    Responses, truncated junk and anything that is not a single standard query is never
    forwarded: responses are dropped (answering them would invite reflection loops),
    other opcodes get NOTIMP and malformed questions FORMERR.
    """
    if len(payload) < 12:
        return None, None
    flags = struct.unpack("!H", payload[2:4])[0]
    if flags & 0x8000:
        return None, None
    if (flags >> 11) & 0xF != 0:
        return None, header_reply(payload, RCODE.NOTIMP)
    if not plain_query_counts(payload):
        return None, header_reply(payload, RCODE.FORMERR)
    try:
        request = DNSRecord.parse(payload)
    except Exception:
        return None, header_reply(payload, RCODE.FORMERR)
    if len(request.questions) != 1:
        return None, header_reply(payload, RCODE.FORMERR)
    return request, None


def _minimal_any_reply(request: DNSRecord) -> bytes:
    """RFC 8482 answer to an ANY query: one small synthetic HINFO record.

    ANY has no legitimate use for a home client and is the classic amplification
    query (every record a name has, for one tiny question).
    """
    question = request.q
    reply = request.reply()
    reply.header.ra = 1
    reply.header.aa = 0
    reply.add_answer(RR(
        question.qname, QTYPE.HINFO, rclass=question.qclass if question.qclass else 1,
        ttl=3600, rdata=RD(b"\x07RFC8482\x00"),  # HINFO cpu="RFC8482" os=""
    ))
    opt = next((r for r in request.ar if r.rtype == QTYPE.OPT), None)
    if opt is not None:
        reply.add_ar(EDNS0(udp_len=_MAX_UDP_LIMIT, flags="do" if opt.ttl & 0x8000 else ""))
    return reply.pack()


def _has_answer(response: bytes) -> bool:
    """No error, and at least one record in the answer section."""
    return len(response) >= 12 and response[3] & 0x0F == 0 and response[6:8] != b"\0\0"


# What makes a "blocked" answer recognisably ours. The self-test looks for these, because an
# ordinary "no such website" from the internet, or a filter further upstream, looks the
# same in every other respect.
BLOCK_MARKER_NAME = "blocked.homeradar.invalid"
BLOCK_MARKER_TEXT = b"Blocked by Home Radar"


def is_own_block(reply: DNSRecord) -> bool:
    """True only for a block answer built by :func:`_blocked_reply`."""
    if reply.header.rcode != RCODE.NXDOMAIN or reply.rr:
        return False
    for record in reply.auth:
        if (record.rtype == QTYPE.SOA
                and str(record.rdata.mname).rstrip(".").lower() == BLOCK_MARKER_NAME):
            return True
    for record in reply.ar:
        if record.rtype == QTYPE.OPT and any(
            option.code == 15 and bytes(option.data[2:]) == BLOCK_MARKER_TEXT
            for option in record.rdata
        ):
            return True
    return False


# Lookups "Test my protection" is asking right now: (address, transaction id, name).
_own_lookups: set[tuple[str, int, str]] = set()


@contextmanager
def own_lookup(address: str, ident: int, domain: str):
    """Mark one lookup as Home Radar's own while it is being asked.

    The self-test asks for a really dangerous name on purpose. The filter answers it like
    any other lookup, but nobody at home visited anything, so it must not be recorded:
    no alert, no history, no lower trust score for the computer Home Radar runs on.
    Only code in this process can mark a lookup, one name and one random id at a time.
    """
    mark = (address, ident, domain)
    _own_lookups.add(mark)
    try:
        yield
    finally:
        _own_lookups.discard(mark)


def _blocked_reply(request: DNSRecord, decision: Decision) -> bytes:
    """NXDOMAIN with a short-lived SOA, EDNS preserved and an Extended DNS Error."""
    question = request.q
    reply = request.reply()
    reply.header.rcode = RCODE.NXDOMAIN
    reply.header.ra = 1
    reply.header.aa = 0
    reply.add_auth(RR(
        question.qname, QTYPE.SOA, rclass=question.qclass if question.qclass else 1, ttl=30,
        rdata=SOA(f"{BLOCK_MARKER_NAME}.", "hostmaster.homeradar.invalid.",
                  (1, 3600, 600, 86400, 30)),
    ))
    opt = next((r for r in request.ar if r.rtype == QTYPE.OPT), None)
    if opt is not None:
        code = _EDE_FILTERED if decision.category == dns_categories.POLICY else _EDE_BLOCKED
        reply.add_ar(EDNS0(
            udp_len=1232, flags="do" if opt.ttl & 0x8000 else "",
            opts=[EDNSOption(15, struct.pack("!H", code) + BLOCK_MARKER_TEXT)],
        ))
    return reply.pack()


class _BoundedPool:
    """A fixed set of worker threads fed by a bounded queue; submit never blocks."""

    def __init__(self, workers: int, queue_size: int, name: str):
        self._queue: queue.Queue = queue.Queue(maxsize=max(1, queue_size))
        self._stop = threading.Event()
        self._threads = [
            threading.Thread(target=self._run, daemon=True, name=f"{name}-{index}")
            for index in range(max(1, workers))
        ]
        for thread in self._threads:
            thread.start()

    def submit(self, fn, *args) -> bool:
        if self._stop.is_set():
            return False
        try:
            self._queue.put_nowait((fn, args))
        except queue.Full:
            return False
        return True

    def pending(self) -> int:
        return self._queue.qsize()

    def shutdown(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                fn, args = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                fn(*args)
            except Exception:
                logger.exception("DNS worker task failed")


class _RateLimiter:
    """Per-client-IP token bucket. Generous by default; only a runaway client hits it."""

    def __init__(self, rate: float | None = None, burst: float | None = None):
        self._rate = rate  # None: read the query limits from the configuration
        self._burst = burst
        self._buckets: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, ip: str) -> bool:
        rate = config.DNS_RATE_LIMIT_QPS if self._rate is None else self._rate
        if rate <= 0:
            return True
        burst = max(1.0, config.DNS_RATE_LIMIT_BURST if self._burst is None else self._burst)
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets.get(ip)
            if bucket is None:
                if len(self._buckets) >= 4096:
                    cutoff = now - 60
                    self._buckets = {k: v for k, v in self._buckets.items() if v[1] > cutoff}
                    if len(self._buckets) >= 4096:
                        self._buckets.clear()
                bucket = self._buckets[ip] = [burst, now]
            tokens = min(burst, bucket[0] + (now - bucket[1]) * rate)
            bucket[1] = now
            if tokens < 1:
                bucket[0] = tokens
                return False
            bucket[0] = tokens - 1
            return True


@dataclass
class _Snapshot:
    """What the fast path needs to decide a lookup, loaded once per few seconds."""
    settings: dict
    devices: list
    devices_by_ip: dict
    policies: dict
    modes: dict
    custom: dict
    quarantined: frozenset = frozenset()  # device ids waiting for approval (Group C)
    held: frozenset = frozenset()  # addresses of new devices that are not in the list yet
    expires: float = 0.0
    invalidated: bool = False


def read_snapshot(conn) -> _Snapshot:
    """The household's devices, rules and settings as a lookup sees them right now."""
    settings = models.get_settings(conn)
    devices = models.list_devices(conn)
    try:
        waiting = frozenset(
            row["device_id"] for row in conn.execute(
                "SELECT device_id FROM device_quarantine WHERE quarantined = 1"
            ).fetchall()
        )
    except Exception:
        waiting = frozenset()
    return _Snapshot(
        settings=settings,
        devices=devices,
        devices_by_ip=models.devices_by_ip(devices),
        policies=models.get_device_policies(conn),
        modes=all_device_modes(conn),
        quarantined=waiting,
        held=quarantine.held_addresses(conn),
        custom=normalize_custom_records(settings.get("custom_dns_records")),
        expires=time.monotonic() + config.DNS_SNAPSHOT_TTL_SECONDS,
    )


def household_sources(blocklists, categories: CategoryManager | None) -> list:
    """The block lists a lookup is checked against, most dangerous first."""
    if categories is None:
        return [blocklists]
    return [*categories.sources(), categories.gate(blocklists)]


def lookup_context(
    snapshot: _Snapshot, device: dict | None, domain: str, query_type: str, sources: list,
    *, held: bool = False,
) -> QueryContext:
    """Everything ``decide()`` needs for one lookup.

    The ONE place a lookup's context is put together: the proxy uses it for real lookups
    and "Is this website blocked?" uses it to say what a real lookup would get, so the
    two cannot drift apart. ``held``: the lookup comes from a new device that is not in
    the list yet. Raises if a waiting device's status cannot be read.
    """
    quarantined = None  # Group C: family
    if held:
        quarantined = quarantine.waiting_decision()
    elif (device and device["id"] in snapshot.quarantined
            and essential.group_of(essential.match(domain)) != essential.WIFI_CALLING):
        # Only devices that were waiting for approval when the snapshot loaded pay
        # for a database read (guest passes and limited-guest rules depend on the
        # domain and the clock); every other lookup stays off the database.
        with get_conn() as conn:
            quarantined = quarantine.dns_decision(conn, device["id"], domain)
    return QueryContext(
        domain=domain,
        query_type=query_type,
        device=device,
        policy=snapshot.policies.get(device["id"]) if device else None,
        now=household_now(snapshot.settings.get("household_timezone")),
        settings=snapshot.settings,
        block_sources=sources,
        category_modes=snapshot.modes.get(device["id"], {}) if device else {},
        quarantine=quarantined,  # Group C: family
    )


def decide_or_allow(ctx: QueryContext) -> Decision:
    """``decide()``, failing open: a bug in a decision stage must never turn protection
    off silently or take the household offline, so it resolves plainly, loudly logged."""
    try:
        return decide(ctx)
    except Exception:
        # An error message can repeat the name, so help lookups leave the details out.
        logger.error("DNS decision failed for %s", essential.loggable(ctx.domain),
                     exc_info=essential.match(ctx.domain) is None)
        return Decision()


def alias_decision(
    ctx: QueryContext, decision: Decision, targets: tuple[str, ...]
) -> tuple[Decision, str] | None:
    """(BLOCK decision, the name it is an alias of) if any name the answer redirects to
    is one this device may not reach, else None. Pure in-memory work (the same
    ``decide`` pipeline, the same lists); no database or network access.

    A site the family allowlisted keeps working even when it is served through an
    ad or tracking host (that is what the allowlist entry is for); only a
    dangerous (THREAT) alias still blocks it. Help that is always reachable is
    treated the same way, whatever state the device is in. A phone's own test of the
    Wi-Fi was let through a pause or bedtime, so the names behind it are too (Apple's
    points to another name); every other rule still counts for them.
    """
    always = decision.source == essential.SOURCE
    allowlisted = always or decision.source in _ALLOWLIST_SOURCES
    if always:
        # Only the danger lists matter from here on; a blocked or waiting device
        # would otherwise be answered before they are ever consulted.
        ctx = replace(ctx, device={"id": (ctx.device or {}).get("id")}, quarantine=None)
    elif decision.source == connection_test.SOURCE:
        awake = {**(ctx.policy or {}), "internet_enabled": True, "paused_until": None}
        ctx = replace(ctx, now=None, policy=awake)
    for target in targets[:_MAX_ALIASES]:
        if target == ctx.domain:
            continue
        if allowlisted:
            probe = replace(
                ctx, domain=target, now=None,
                policy={"allowed_domains": (ctx.policy or {}).get("allowed_domains") or []},
            )
        else:
            probe = replace(ctx, domain=target)
        try:
            found = decide(probe)
        except Exception:
            # The name behind a help site often repeats it ("site.org.cdn.example").
            logger.error("DNS alias check failed for %s",
                         essential.UNLOGGED if always else target, exc_info=not always)
            continue
        if found.action != BLOCK or (allowlisted and not found.is_threat):
            continue
        return replace(
            found, reason=f"{found.reason or 'blocked by Home Radar'} (alias of {target})",
            matched_rule=found.matched_rule or target,
        ), target
    return None


@dataclass
class _Flight:
    event: threading.Event = field(default_factory=threading.Event)
    result: bytes | None = None
    error: BaseException | None = None


@dataclass
class _Pending:
    """A lookup that passed policy and needs an upstream answer."""
    request: DNSRecord
    payload: bytes
    query: QueryDecision
    decision: Decision
    device: dict | None
    client_ip: str
    ctx: QueryContext


class DNSProxy:
    def __init__(
        self,
        blocklists: BlocklistManager,
        *,
        host: str = config.DNS_HOST,
        port: int = config.DNS_PORT,
        upstream: tuple[str, int] = (config.DNS_UPSTREAM, config.DNS_UPSTREAM_PORT),
        dynamic_upstream: bool = True,
        categories: CategoryManager | None = None,
    ):
        self.blocklists = blocklists
        self.categories = categories
        self.address = (host, port)
        self.upstream = upstream
        self.dynamic_upstream = dynamic_upstream
        self._stop = threading.Event()
        self._socket: socket.socket | None = None
        self._tcp_socket: socket.socket | None = None
        self._tcp_thread: threading.Thread | None = None
        self._pool = _BoundedPool(config.DNS_WORKERS, config.DNS_QUEUE_SIZE, "dns-fast")
        self._upstream_pool = _BoundedPool(
            config.DNS_UPSTREAM_WORKERS, config.DNS_QUEUE_SIZE // 4, "dns-upstream"
        )
        self._tcp_pool = _BoundedPool(config.DNS_TCP_WORKERS, config.DNS_TCP_WORKERS, "dns-tcp")
        self.cache = DNSCache(config.DNS_CACHE_SIZE, config.DNS_CACHE_MAX_TTL)
        self._upstream_stats: dict[str, dict] = {}
        self._stats_lock = threading.Lock()
        self._inflight: dict[tuple, _Flight] = {}
        self._inflight_lock = threading.Lock()
        self._limiter = _RateLimiter()
        self._log_limiter = _RateLimiter(LOG_ROWS_PER_SECOND, LOG_ROWS_BURST)
        self._tcp_active: dict[str, int] = {}
        self._tcp_lock = threading.Lock()
        self._snapshot: _Snapshot | None = None
        self._snapshot_lock = threading.Lock()
        self._learn_lock = threading.Lock()
        self._learn_after = 0.0
        self._learn_tried: dict[str, float] = {}
        self._log_queue: queue.Queue = queue.Queue(maxsize=max(1, config.DNS_LOG_QUEUE_SIZE))
        self._writer: threading.Thread | None = None
        self._writer_lock = threading.Lock()
        self._counters: dict[str, int] = {
            "rate_limited": 0, "not_allowed": 0, "queue_full": 0, "stale": 0,
            "upstream_busy": 0, "log_dropped": 0, "log_limited": 0, "log_written": 0, "spoofed_replies": 0,
            "tcp_rejected": 0, "tcp_timeouts": 0, "listener_restarts": 0, "snapshot_errors": 0,
        }
        self._counter_lock = threading.Lock()
        self._upstream_log_at: dict[str, float] = {}
        self._udp_failure: str | None = None
        self._tcp_failure: str | None = None
        self._udp_state = "stopped"
        self._tcp_state = "stopped"

    # --- status ---------------------------------------------------------------------

    @property
    def failure(self) -> str | None:
        """Why DNS is not serving right now (None when UDP and TCP are both up)."""
        return self._udp_failure or self._tcp_failure

    def listener_status(self) -> dict:
        with self._counter_lock:
            restarts = self._counters["listener_restarts"]
        return {
            "udp": self._udp_state,
            "tcp": self._tcp_state,
            "restarts": restarts,
            "failure": self.failure,
        }

    def _count(self, name: str, amount: int = 1) -> None:
        with self._counter_lock:
            self._counters[name] += amount

    # --- listeners ------------------------------------------------------------------

    def _supervise(self, kind: str) -> None:
        """Bind and serve one protocol, rebinding with backoff after any failure."""
        backoff = 1.0
        while not self._stop.is_set():
            try:
                self._run_listener(kind)
                backoff = 1.0
            except OSError as exc:
                if self._stop.is_set():
                    break
                message = (
                    f"DNS{' over TCP' if kind == 'tcp' else ''} couldn't start on port "
                    f"{self.address[1]}: {exc.strerror or exc}"
                )
                setattr(self, f"_{kind}_failure", message)
                setattr(self, f"_{kind}_state", "retrying")
                logger.error("%s (retrying in %.0fs)", message, backoff)
                if self._stop.wait(backoff):
                    break
                backoff = min(backoff * 2, 30.0)
                self._count("listener_restarts")
        setattr(self, f"_{kind}_state", "stopped")

    def _run_listener(self, kind: str) -> None:
        sock_type = socket.SOCK_DGRAM if kind == "udp" else socket.SOCK_STREAM
        with socket.socket(socket.AF_INET, sock_type) as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if kind == "udp":
                try:  # absorb bursts in the kernel while workers catch up
                    server.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
                except OSError:
                    pass
            server.bind(self.address)
            server.settimeout(0.5)
            if kind == "tcp":
                server.listen(64)
                self._tcp_socket = server
            else:
                self._socket = server
            setattr(self, f"_{kind}_failure", None)
            setattr(self, f"_{kind}_state", "listening")
            logger.info("DNS proxy %s listening on %s:%d", kind.upper(), *self.address)
            if kind == "udp":
                self._udp_loop(server)
            else:
                self._tcp_loop(server)

    def serve_forever(self) -> None:
        self._tcp_thread = threading.Thread(
            target=self._serve_tcp, daemon=True, name="homeradar-dns-tcp"
        )
        self._tcp_thread.start()
        self._supervise("udp")

    def _serve_tcp(self) -> None:
        self._supervise("tcp")

    def _udp_loop(self, server: socket.socket) -> None:
        while not self._stop.is_set():
            try:
                payload, client = server.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError as exc:
                if not self._stop.is_set():
                    raise OSError(exc.errno, f"listener error: {exc.strerror or exc}") from exc
                return
            ip = client[0]
            if not client_is_allowed(ip):
                self._count("not_allowed")
                continue
            if not self._limiter.allow(ip):
                self._count("rate_limited")
                continue
            if not self._pool.submit(self._handle, payload, client, time.monotonic()):
                self._count("queue_full")

    def _tcp_loop(self, server: socket.socket) -> None:
        while not self._stop.is_set():
            try:
                connection, client = server.accept()
            except socket.timeout:
                continue
            except OSError as exc:
                if not self._stop.is_set():
                    raise OSError(exc.errno, f"listener error: {exc.strerror or exc}") from exc
                return
            ip = client[0]
            if not client_is_allowed(ip):
                self._count("not_allowed")
                connection.close()
                continue
            with self._tcp_lock:
                if self._tcp_active.get(ip, 0) >= config.DNS_TCP_MAX_PER_IP:
                    over_cap = True
                else:
                    over_cap = False
                    self._tcp_active[ip] = self._tcp_active.get(ip, 0) + 1
            if over_cap:
                self._count("tcp_rejected")
                connection.close()
                continue
            if not self._tcp_pool.submit(self._serve_tcp_connection, connection, ip):
                self._release_tcp(ip)
                self._count("tcp_rejected")
                connection.close()

    def _release_tcp(self, ip: str) -> None:
        with self._tcp_lock:
            left = self._tcp_active.get(ip, 0) - 1
            if left > 0:
                self._tcp_active[ip] = left
            else:
                self._tcp_active.pop(ip, None)

    def _serve_tcp_connection(self, connection: socket.socket, ip: str) -> None:
        try:
            self._handle_tcp(connection, ip)
        finally:
            self._release_tcp(ip)

    def stop(self) -> None:
        self._stop.set()
        for sock in (self._socket, self._tcp_socket):
            if sock:
                try:
                    sock.close()
                except OSError:
                    pass
        if self._tcp_thread:
            self._tcp_thread.join(timeout=2)
        for pool in (self._pool, self._upstream_pool, self._tcp_pool):
            pool.shutdown()
        self.flush_logs(timeout=3)

    @staticmethod
    def _receive_exact(
        connection: socket.socket, size: int, deadline: float | None = None
    ) -> bytes:
        chunks = bytearray()
        while len(chunks) < size:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise socket.timeout("DNS TCP read deadline exceeded")
                connection.settimeout(remaining)
            chunk = connection.recv(size - len(chunks))
            if not chunk:
                raise OSError("DNS TCP connection closed early")
            chunks.extend(chunk)
        return bytes(chunks)

    # --- policy snapshot ------------------------------------------------------------

    def invalidate_snapshot(self) -> None:
        """Make the next lookup re-read settings, policies and devices."""
        snapshot = self._snapshot
        if snapshot is not None:
            snapshot.invalidated = True
            snapshot.expires = 0.0

    def _refresh_snapshot_quietly(self) -> None:
        try:
            self._snapshot = self._load_snapshot()
        except Exception:
            self._count("snapshot_errors")
            logger.warning("Could not refresh DNS policy; using the last known copy",
                           exc_info=True)
            if self._snapshot is not None:
                self._snapshot.expires = time.monotonic() + 1.0
        finally:
            self._snapshot_lock.release()

    def _load_snapshot(self) -> _Snapshot:
        with get_conn() as conn:
            return read_snapshot(conn)

    def _get_snapshot(self) -> _Snapshot:
        snapshot = self._snapshot
        if snapshot is not None and time.monotonic() < snapshot.expires:
            return snapshot
        if snapshot is not None:
            if not self._snapshot_lock.acquire(blocking=False):
                return snapshot  # another thread is refreshing; the stale copy is fine
            if not snapshot.invalidated and config.DNS_SNAPSHOT_TTL_SECONDS > 0:
                # Plain expiry: refresh off the answer path so a busy database can
                # never delay an answer; this lookup uses the copy it already has.
                threading.Thread(
                    target=self._refresh_snapshot_quietly, daemon=True, name="dns-snapshot"
                ).start()
                return snapshot
        else:
            self._snapshot_lock.acquire()
        try:
            current = self._snapshot
            if current is not None and time.monotonic() < current.expires:
                return current
            try:
                self._snapshot = self._load_snapshot()
            except Exception:
                self._count("snapshot_errors")
                if current is None:
                    raise
                logger.warning("Could not refresh DNS policy; using the last known copy",
                               exc_info=True)
                current.expires = time.monotonic() + 1.0
                return current
            return self._snapshot
        finally:
            self._snapshot_lock.release()

    def _learn_address(self, client_ip: str) -> None:
        """Somebody asked from an address no device is known at. A known device may just
        have moved there, so look it up in the system's neighbour table now instead of
        leaving it without its rules until the next scan. Runs in the background, at most
        once per address and minute."""
        if self._udp_state != "listening" or ipaddress.ip_address(client_ip).is_loopback:
            return
        now = time.monotonic()
        with self._learn_lock:
            if now < self._learn_after or now < self._learn_tried.get(client_ip, 0.0):
                return
            self._learn_after = now + 2.0
            if len(self._learn_tried) >= 1024:
                self._learn_tried.clear()
            self._learn_tried[client_ip] = now + 60.0
        threading.Thread(
            target=self._learn_now, args=(client_ip,), daemon=True, name="dns-neighbours"
        ).start()

    def strangers_asked_lately(self, *own: str | None) -> bool:
        """Has an address no device is known at asked within a day, other than ``own``?"""
        since = time.monotonic() - 86_400.0
        with self._learn_lock:
            return any(tried > since and ip not in own for ip, tried in self._learn_tried.items())

    def _learn_now(self, client_ip: str) -> None:
        self._stop.wait(0.5)  # our answer to the client is what puts it in the table
        try:
            macs = [item["mac"] for item in neighbor_scanner.scan() if item["ip"] == client_ip]
            with get_conn() as conn:
                moved = bool(macs) and models.move_known_device(conn, macs[0], client_ip)
        except Exception:
            logger.debug("Could not read the neighbour table", exc_info=True)
            return
        if moved:
            quarantine.release_unlisted(client_ip)
            self.invalidate_snapshot()

    # --- upstreams ------------------------------------------------------------------

    def _upstreams(self) -> list[tuple[str, int]]:
        candidates = [self.upstream[0]] if not self.dynamic_upstream else config.DNS_UPSTREAMS
        if self.dynamic_upstream:
            try:
                configured = self._get_snapshot().settings.get("dns_upstream")
            except Exception:
                configured = None
            if configured:
                candidates = [value.strip() for value in configured.split(",") if value.strip()]
        valid = []
        for candidate in candidates:
            try:
                ipaddress.ip_address(candidate)
                valid.append((candidate, self.upstream[1]))
            except ValueError:
                continue
        if not valid:
            valid = [self.upstream]
        now = time.monotonic()

        def health(item):
            stats = self._upstream_stats.get(item[0], {})
            failures = stats.get("failures", 0)
            last = stats.get("last_failure")
            if last is not None and now - last > _UPSTREAM_RECOVERY_SECONDS:
                failures = 0  # a failing upstream earns another chance, not a life sentence
            return failures, stats.get("latency_ms", float("inf"))

        with self._stats_lock:
            return sorted(valid, key=health)

    def _upstream_is_home(self) -> bool:
        """True when every configured upstream is itself on a private address (usually the
        family's own router), which may well know the names of devices in the home."""
        return all(ipaddress.ip_address(address).is_private for address, _port in self._upstreams())

    def _record_upstream(
        self, address: str, elapsed: float | None, error: str | None = None
    ) -> None:
        with self._stats_lock:
            stats = self._upstream_stats.setdefault(
                address, {"queries": 0, "failures": 0, "latency_ms": 0.0}
            )
            stats["queries"] += 1
            if elapsed is None:
                stats["failures"] += 1
                stats["last_failure"] = time.monotonic()
                stats["last_error"] = error or "no answer"
            else:
                previous = stats["latency_ms"]
                stats["latency_ms"] = round(
                    elapsed * 1000 if not previous else previous * 0.8 + elapsed * 1000 * 0.2,
                    2,
                )
                stats["failures"] = max(0, stats["failures"] - 1)

    def _log_upstream_failure(self, address: str, exc: BaseException) -> None:
        now = time.monotonic()
        quiet = now - self._upstream_log_at.get(address, -1e9) < _STALE_ERROR_LOG_SECONDS
        if not quiet:
            self._upstream_log_at[address] = now
        (logger.debug if quiet else logger.warning)(
            "DNS upstream %s failed: %s", address, str(exc) or type(exc).__name__
        )

    @staticmethod
    def _validate_reply(data: bytes, upstream_id: int, expect: tuple) -> DNSRecord | None:
        """Parse an upstream reply; None unless it is a well-formed answer to OUR query."""
        if len(data) < 12 or struct.unpack("!H", data[:2])[0] != upstream_id:
            return None
        try:
            reply = DNSRecord.parse(data)
        except Exception:
            raise UpstreamError("malformed reply") from None
        question = reply.questions[0] if len(reply.questions) == 1 else None
        if (
            reply.header.qr != 1
            or reply.header.opcode != 0
            or question is None
            or (str(question.qname).lower(), question.qtype, question.qclass) != expect
        ):
            return None  # right ID, wrong content: a forgery attempt; keep waiting for the real one
        return reply

    def _forward_tcp(self, payload: bytes, upstream: tuple[str, int]) -> bytes:
        deadline = time.monotonic() + config.DNS_TIMEOUT_SECONDS
        with socket.create_connection(upstream, timeout=config.DNS_TIMEOUT_SECONDS) as connection:
            connection.sendall(len(payload).to_bytes(2, "big") + payload)
            response_size = int.from_bytes(self._receive_exact(connection, 2, deadline), "big")
            return self._receive_exact(connection, response_size, deadline)

    def _query_upstream(self, payload: bytes, upstream: tuple[str, int], timeout: float) -> bytes:
        """One validated round trip. The client's ID is restored in the answer."""
        request = DNSRecord.parse(payload)
        question = request.q
        expect = (str(question.qname).lower(), question.qtype, question.qclass)
        upstream_id = secrets.randbits(16)
        outgoing = upstream_query(payload, request, upstream_id)
        family = socket.AF_INET6 if ":" in upstream[0] else socket.AF_INET
        deadline = time.monotonic() + timeout
        reply: DNSRecord | None = None
        with socket.socket(family, socket.SOCK_DGRAM) as sock:
            sock.connect(upstream)  # the kernel then drops datagrams from anyone else
            sock.send(outgoing)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise socket.timeout("no valid reply before the deadline")
                sock.settimeout(remaining)
                data = sock.recv(65535)
                reply = self._validate_reply(data, upstream_id, expect)
                if reply is None:
                    self._count("spoofed_replies")  # wrong transaction ID: keep waiting
                    continue
                break
        assert reply is not None
        if reply.header.tc:
            data = self._forward_tcp(outgoing, upstream)
            reply = self._validate_reply(data, upstream_id, expect)
            if reply is None:
                raise UpstreamError("TCP reply does not match the question")
        if reply.header.rcode in (RCODE.SERVFAIL, RCODE.REFUSED):
            raise UpstreamError(f"upstream answered {RCODE.get(reply.header.rcode)}")
        return payload[:2] + data[2:]

    def _forward(self, payload: bytes) -> bytes:
        upstreams = self._upstreams()
        total = config.DNS_TIMEOUT_SECONDS
        deadline = time.monotonic() + total
        per_try = max(0.5, total / len(upstreams))
        last_error: BaseException | None = None
        for index, upstream in enumerate(upstreams):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            budget = remaining if index == len(upstreams) - 1 else min(per_try, remaining)
            started = time.monotonic()
            try:
                response = self._query_upstream(payload, upstream, budget)
            except (OSError, UpstreamError, ValueError) as exc:
                last_error = exc
                self._record_upstream(upstream[0], None, str(exc) or type(exc).__name__)
                self._log_upstream_failure(upstream[0], exc)
                continue
            self._record_upstream(upstream[0], time.monotonic() - started)
            return response
        raise last_error or OSError("no valid DNS upstream is configured")

    def _resolve(self, payload: bytes) -> bytes:
        """Cache, then one shared upstream lookup for identical concurrent queries."""
        request = DNSRecord.parse(payload)
        key = request_cache_key(request)
        ident = request.header.id
        cached = self.cache.get(key, ident)
        if cached:
            return echo_question(payload, cached)
        with self._inflight_lock:
            flight = self._inflight.get(key)
            owner = flight is None
            if flight is None:
                flight = self._inflight[key] = _Flight()
        if not owner:
            if not flight.event.wait(config.DNS_TIMEOUT_SECONDS + 1):
                raise OSError("timed out waiting for a shared DNS lookup")
            if flight.error is not None:
                raise OSError(str(flight.error) or "shared DNS lookup failed")
            assert flight.result is not None
            return echo_question(payload, payload[:2] + flight.result[2:])
        try:
            response = self._forward(payload)
            flight.result = response
            self.cache.put(key, response)
            return echo_question(payload, response)
        except BaseException as exc:
            flight.error = exc
            raise
        finally:
            with self._inflight_lock:
                self._inflight.pop(key, None)
            flight.event.set()

    def stats(self) -> dict:
        with self._stats_lock:
            upstreams = {
                key: {k: v for k, v in value.items() if k != "last_failure"}
                for key, value in self._upstream_stats.items()
            }
        with self._counter_lock:
            counters = dict(self._counters)
        return {
            "cache": self.cache.stats(),
            "upstreams": upstreams,
            "listener": self.listener_status(),
            "dropped": {
                "rate_limited": counters["rate_limited"],
                "not_allowed": counters["not_allowed"],
                "queue_full": counters["queue_full"],
                "stale": counters["stale"],
                "upstream_busy": counters["upstream_busy"],
                "log_queue_full": counters["log_dropped"],
                "log_rate_limited": counters["log_limited"],
                "spoofed_upstream_replies": counters["spoofed_replies"],
            },
            "queues": {
                "log_pending": self._log_queue.qsize(),
                "fast_pending": self._pool.pending(),
                "upstream_pending": self._upstream_pool.pending(),
            },
            "tcp": {
                "active": sum(self._tcp_active.values()),
                "rejected": counters["tcp_rejected"],
                "timeouts": counters["tcp_timeouts"],
            },
            "logs_written": counters["log_written"],
        }

    # --- answering ------------------------------------------------------------------

    def _check_custom_dns(self, payload: bytes, custom_records: str | None) -> bytes | None:
        records = normalize_custom_records(custom_records)
        if not records:
            return None
        return self._answer_custom(DNSRecord.parse(payload), records)

    @staticmethod
    def _answer_custom(request: DNSRecord, records: dict[str, str]) -> bytes | None:
        if not request.questions or not records:
            return None
        question = request.questions[0]
        domain = str(question.qname).rstrip(".").lower()
        ip_str = records.get(domain)
        if ip_str is None:
            return None
        ip = ipaddress.ip_address(ip_str)
        qtype = question.qtype
        reply = request.reply()
        if ip.version == 4 and qtype in (QTYPE.A, QTYPE.ANY):
            reply.add_answer(
                RR(rname=question.qname, rtype=QTYPE.A, rclass=1, ttl=300, rdata=A(ip_str))
            )
        elif ip.version == 6 and qtype in (QTYPE.AAAA, QTYPE.ANY):
            reply.add_answer(
                RR(rname=question.qname, rtype=QTYPE.AAAA, rclass=1, ttl=300, rdata=AAAA(ip_str))
            )
        # A name the household defined but asked for another record type gets an
        # empty NOERROR (NODATA): forwarding it upstream would leak a private
        # name and usually come back NXDOMAIN, which breaks dual-stack clients.
        return reply.pack()

    def _safe_error(self, payload: bytes, rcode: int) -> bytes | None:
        if not plain_query_counts(payload):
            return header_reply(payload, rcode)  # not worth (or safe) parsing
        try:
            return error_response(payload, rcode)
        except Exception:
            return header_reply(payload, rcode)

    def _prepare(self, payload: bytes, client_ip: str) -> bytes | _Pending | None:
        """Fast path: everything that needs no upstream. Returns a reply, a _Pending
        lookup that still needs resolving, or None (drop)."""
        if not client_is_allowed(client_ip):
            if len(payload) < 4 or payload[2] & 0x80:
                return None  # never answer a response packet, not even with REFUSED
            logger.warning("Refusing DNS request from non-local client %s", client_ip)
            return self._safe_error(payload, RCODE.REFUSED)

        request, early = classify_request(payload)
        if request is None:
            return early
        question = request.q
        domain = str(question.qname).rstrip(".").lower()
        query = QueryDecision(domain, QTYPE.get(question.qtype, str(question.qtype)), False, None)

        # Help that is always reachable (backend/dns/essential.py), None for nearly every name.
        help_group = essential.group_of(essential.match(domain))
        try:
            snapshot = self._get_snapshot()
        except Exception:
            logger.exception("Could not load DNS policy for %s", client_ip)
            if help_group is None:
                return self._safe_error(payload, RCODE.SERVFAIL)
            # No rule the household could have set would stop these, so a broken
            # database must not either.
            snapshot = _Snapshot(settings={}, devices=[], devices_by_ip={}, policies={},
                                 modes={}, custom={})
        # A new device the scanner could not store yet: whoever had this address before
        # must not lend it a name or permission.
        held = client_ip in snapshot.held
        # unknown IP -> no device, never an error
        device = None if held else snapshot.devices_by_ip.get(client_ip)
        if device is None:
            self._learn_address(client_ip)
        try:
            ctx = lookup_context(
                snapshot, device, domain, query.query_type, self.block_sources(), held=held
            )
        except Exception:
            logger.exception("Could not check quarantine for %s", client_ip)
            return self._safe_error(payload, RCODE.SERVFAIL)
        decision = decide_or_allow(ctx)

        if decision.action == BLOCK:
            # NXDOMAIN rather than REFUSED: a REFUSED answer makes many clients
            # retry the router's secondary DNS, which would bypass bedtime and
            # internet pauses.
            try:
                response: bytes | None = _blocked_reply(request, decision)
            except Exception:
                response = self._safe_error(payload, RCODE.NXDOMAIN)
        elif decision.action == REWRITE:
            return _Pending(request, payload, query, decision, device, client_ip, ctx)
        else:
            # The household's own DNS records can't point a help name somewhere else.
            response = None
            if help_group is None:
                response = self._answer_custom(request, snapshot.custom)
                if response is None and is_home_name(domain, question.qtype) and not self._upstream_is_home():
                    # Only the home network could answer this; asking a public resolver would
                    # tell it the names of the family's devices (and let it invent an answer).
                    response = self._safe_error(payload, RCODE.NXDOMAIN)
            if response is None:
                # ANY is never served from here: over UDP it gets the minimal RFC 8482
                # answer (_handle), over TCP _finish resolves it (cache included).
                cached = None if question.qtype == QTYPE.ANY else self.cache.get_with_aliases(
                    request_cache_key(request), request.header.id
                )
                if cached is None:
                    return _Pending(request, payload, query, decision, device, client_ip, ctx)
                response = echo_question(payload, cached[0])
                if cached[1]:
                    decision, response = self._screen_aliases(
                        request, payload, ctx, decision, cached[1], response
                    )
        if response is None:
            return None
        self._record(query, decision, device, client_ip, payload, response)
        return response

    # --- CNAME cloaking ---------------------------------------------------------------

    def _screen_aliases(
        self, request: DNSRecord, payload: bytes, ctx: QueryContext, decision: Decision,
        targets: tuple[str, ...], response: bytes,
    ) -> tuple[Decision, bytes]:
        """Swap an answer for the usual block reply when it is a CNAME to a blocked name
        (CNAME cloaking, DNS-FZ-13). Returns the decision to log and the reply to send."""
        found = alias_decision(ctx, decision, targets)
        if found is None:
            return decision, response
        blocked = found[0]
        try:
            return blocked, _blocked_reply(request, blocked)
        except Exception:
            return blocked, self._safe_error(payload, RCODE.NXDOMAIN) or response

    def redirect_targets(self, domain: str) -> tuple[str, ...]:
        """The names ``domain`` is an alias of, looked up exactly as a device's lookup
        would be (cache first). Empty when there is no answer to look at."""
        if is_home_name(domain, QTYPE.A) and not self._upstream_is_home():
            return ()  # a device's lookup would not leave the home either
        try:
            answer = self._resolve(DNSRecord.question(domain, "A").pack())
            return tuple(alias_targets(DNSRecord.parse(answer)))
        except Exception:
            return ()

    def screen_redirects(
        self, ctx: QueryContext, decision: Decision
    ) -> tuple[Decision, str | None]:
        """What an allowed lookup really gets once its answer is known: the same decision,
        or a block when the site is an alias of a blocked name. For the website check."""
        targets = self.redirect_targets(ctx.domain)
        return alias_decision(ctx, decision, targets) or (decision, None)

    def _finish(self, pending: _Pending) -> bytes | None:
        """Slow path: upstream resolution (or a SafeSearch rewrite), then log."""
        payload = pending.payload
        response: bytes | None = None
        if pending.decision.action == REWRITE:
            response = self._answer_rewrite(payload, pending.decision, pending.ctx)
        decision = pending.decision
        if response is None:
            try:
                response = self._resolve(payload)
            except Exception as exc:
                logger.debug(  # the per-upstream failure line is already logged (throttled)
                    "DNS upstream resolution failed for %s: %s",
                    essential.loggable(pending.query.domain), str(exc) or type(exc).__name__,
                )
                response = self._safe_error(payload, RCODE.SERVFAIL)
            else:
                decision, response = self._screen_upstream_answer(pending, response)
        if response is None:
            return None
        self._record(
            pending.query, decision, pending.device, pending.client_ip, payload, response
        )
        return response

    def _screen_upstream_answer(self, pending: _Pending, response: bytes) -> tuple[Decision, bytes]:
        """Check a freshly resolved answer for CNAMEs or DNAMEs to blocked names."""
        if not response or not may_have_aliases(response):
            return pending.decision, response  # plain A/AAAA answer: nothing to parse
        try:
            targets = alias_targets(DNSRecord.parse(response))
        except Exception:
            return pending.decision, response
        if not targets:
            return pending.decision, response
        return self._screen_aliases(
            pending.request, pending.payload, pending.ctx, pending.decision, targets, response
        )

    def _process(self, payload: bytes, client_ip: str) -> bytes | None:
        result = self._prepare(payload, client_ip)
        if isinstance(result, _Pending):
            return self._finish(result)
        return result

    def addresses_of(self, name: str) -> list[str]:
        """The IPv4 addresses of ``name``, for Home Radar's own use. Nothing is recorded."""
        reply = DNSRecord.parse(self._resolve(DNSRecord.question(name, "A").pack()))
        return [str(record.rdata) for record in reply.rr if record.rtype == QTYPE.A]

    def block_sources(self) -> list:
        """Block lists consulted by the decision pipeline, most dangerous first."""
        return household_sources(self.blocklists, self.categories)

    def _answer_rewrite(self, payload: bytes, decision: Decision, ctx: QueryContext) -> bytes | None:
        """Answer a lookup the pipeline asked to rewrite (SafeSearch). None = resolve normally."""
        from backend.dns import safesearch

        return safesearch.answer(self, payload, decision)

    # --- logging: never on the answer path -------------------------------------------

    def _start_writer(self) -> None:
        with self._writer_lock:
            if self._writer is None or not self._writer.is_alive():
                self._writer = threading.Thread(
                    target=self._log_loop, daemon=True, name="homeradar-dns-log"
                )
                self._writer.start()

    def _record(self, query, decision: Decision, device, client_ip, payload, response) -> None:
        """Queue the lookup for the log writer. Never blocks, never raises.

        Every lookup that could be stored passes through here, so this is the one place
        that keeps help lookups out of the traffic log and of everything built on it
        (counts, habits, alerts, timeline, exports, e-mail), blocked ones included, and
        the second try a device makes under the home network's own ending ("site.org.lan").
        So is another site that the danger list stopped for leading to one of them: the
        entry and the alert would name the help site.
        """
        if (
            _own_lookups
            and (client_ip, int.from_bytes(payload[:2], "big"), query.domain) in _own_lookups
        ):
            return  # the self-test asked this, not a person
        if (decision.is_threat and essential.covers(decision.matched_rule)) or essential.keep_unrecorded(
            query.domain,
            answered=decision.action != BLOCK and _has_answer(response),
            dangerous=decision.is_threat,
        ):
            self._keep_out_of_traffic_monitor(response)
            return
        # Dangerous sites have their own allowance, so ordinary noise cannot hide them.
        if not self._log_limiter.allow(f"{client_ip} threat" if decision.is_threat else client_ip):
            self._count("log_limited")
            return
        item = (query, decision, device, client_ip, len(payload), len(response))
        try:
            self._log_queue.put_nowait(item)
        except queue.Full:
            self._count("log_dropped")
            return
        self._start_writer()

    @staticmethod
    def _keep_out_of_traffic_monitor(response: bytes) -> None:
        if not config.TRAFFIC_MONITOR_ENABLED:
            return
        try:
            essential.remember_addresses(
                record.rdata for record in DNSRecord.parse(response).rr
                if record.rtype in (QTYPE.A, QTYPE.AAAA)
            )
        except Exception:
            logger.warning("Could not keep an address out of the traffic monitor")

    def _log_loop(self) -> None:
        idle_since = time.monotonic()
        while True:
            batch: list = []
            try:
                batch.append(self._log_queue.get(timeout=0.5))
                while len(batch) < 200:
                    batch.append(self._log_queue.get_nowait())
            except queue.Empty:
                pass
            if not batch:
                if self._stop.is_set() or time.monotonic() - idle_since > 10:
                    with self._writer_lock:
                        if self._log_queue.empty():
                            self._writer = None
                            return
                continue
            try:
                self._write_batch(batch)
            finally:
                for _ in batch:
                    self._log_queue.task_done()
            idle_since = time.monotonic()

    def _write_batch(self, batch: list) -> None:
        for attempt in range(3):
            try:
                with get_conn() as conn:
                    for item in batch:
                        try:
                            self._write_log_safely(conn, *item)
                        except Exception:
                            logger.warning("Could not record one DNS request", exc_info=True)
                self._count("log_written", len(batch))
                return
            except Exception as exc:
                logger.warning("Could not record DNS requests (%s); attempt %d", exc, attempt + 1)
                if self._stop.wait(0.5 * (attempt + 1)):
                    break
        # Observability must never reverse a policy decision or grow without bound.
        self._count("log_dropped", len(batch))

    def flush_logs(self, timeout: float = 5.0) -> bool:
        """Wait until queued log entries are written (tests, shutdown)."""
        deadline = time.monotonic() + timeout
        while self._log_queue.unfinished_tasks and time.monotonic() < deadline:
            self._start_writer()
            time.sleep(0.01)
        return not self._log_queue.unfinished_tasks

    def _write_log_safely(self, conn, query, decision, device, client_ip, sent, received) -> None:
        import sqlite3

        try:
            with conn:  # one lookup's rows commit or roll back together
                self._write_log(conn, query, decision, device, client_ip, sent, received)
        except sqlite3.IntegrityError:
            # The device was deleted after the snapshot was taken: log it as unknown.
            with conn:
                self._write_log(conn, query, decision, None, client_ip, sent, received)

    @staticmethod
    def _write_log(conn, query, decision: Decision, device, client_ip, bytes_sent, bytes_received):
        """Log the lookup honestly: only THREAT blocks are 'threats' and raise alerts."""
        blocked = decision.blocked
        is_threat = decision.is_threat
        models.log_traffic(
            conn,
            device_id=device["id"] if device else None,
            domain=query.domain,
            was_blocked=blocked,
            threat_level="warning" if is_threat else "none",
            threat_reason=decision.reason if blocked else None,
            query_type=query.query_type,
            bytes_sent=bytes_sent,
            bytes_received=bytes_received,
            block_category=decision.category if blocked else None,
        )
        bypass.detect(conn, device, query.domain)
        if is_threat:
            who = (device.get("display_name") if device else None) or client_ip
            models.create_alert_once(
                conn,
                device_id=device["id"] if device else None,
                severity="warning",
                title=f"Blocked a dangerous website: {query.domain}",
                description=(
                    f"{who} tried to reach {query.domain}, which is on a list of known "
                    "malware, phishing or scam sites. Home Radar blocked it, so nothing "
                    "was loaded. If this keeps happening, check that device for "
                    "unwanted apps or browser extensions."
                ),
                window_minutes=ALERT_WINDOW_MINUTES,
                # Explicit key: alerts dedupe on (device, alert_key) while open, and the
                # key derived from a title drops the domain. Category + matched domain
                # keeps each dangerous site its own alert, and no open alert of another
                # kind (tracker, policy, an older build's "Blocked DNS request") can
                # ever absorb a threat.
                alert_key=block_alert_key(decision.category, decision.matched_rule or query.domain),
            )

    # --- UDP / TCP request handling -----------------------------------------------------

    def _send_udp(self, payload: bytes, response: bytes | None, client) -> None:
        if response:
            response = truncate_for_udp(payload, response)
        if response and self._socket:
            try:
                self._socket.sendto(response, client)
            except OSError:
                logger.debug("Could not return DNS response to %s", client[0], exc_info=True)

    def _is_stale(self, received: float | None) -> bool:
        if received is not None and time.monotonic() - received > config.DNS_STALE_SECONDS:
            self._count("stale")  # the client has long since retried; answering is waste
            return True
        return False

    def _handle(self, payload: bytes, client: tuple, received: float | None = None) -> None:
        if self._is_stale(received):
            return
        result = self._prepare(payload, client[0])
        if isinstance(result, _Pending) and result.request.q.qtype == QTYPE.ANY:
            # Allowed, but ANY over UDP (unproven source address) is the classic
            # amplification query: answer it locally and minimally (RFC 8482).
            try:
                minimal = _minimal_any_reply(result.request)
            except Exception:
                minimal = None
            if minimal is not None:
                self._record(
                    result.query, result.decision, result.device, result.client_ip,
                    payload, minimal,
                )
                self._send_udp(payload, minimal, client)
                return
        if isinstance(result, _Pending):
            if not self._upstream_pool.submit(self._finish_udp, result, client, received):
                self._count("upstream_busy")
                shed = overload_reply(payload) or self._safe_error(payload, RCODE.SERVFAIL)
                self._send_udp(payload, shed, client)
            return
        self._send_udp(payload, result, client)

    def _finish_udp(self, pending: _Pending, client: tuple, received: float | None) -> None:
        if self._is_stale(received):
            return
        self._send_udp(pending.payload, self._finish(pending), client)

    def _handle_tcp(self, connection: socket.socket, client_ip: str) -> None:
        """Serve pipelined queries until idle, closed, or the connection deadline passes."""
        deadline = time.monotonic() + config.DNS_TCP_CONNECTION_SECONDS
        with connection:
            while not self._stop.is_set():
                try:
                    now = time.monotonic()
                    if now >= deadline:
                        break
                    # Waiting for the next query: bounded by the idle limit.
                    idle_deadline = min(deadline, now + config.DNS_TCP_IDLE_SECONDS)
                    header = self._receive_exact(connection, 2, idle_deadline)
                    size = int.from_bytes(header, "big")
                    if size <= 0:
                        break
                    # Once a query starts it must finish promptly (no slow drip).
                    body_deadline = min(deadline, time.monotonic() + config.DNS_TIMEOUT_SECONDS)
                    payload = self._receive_exact(connection, size, body_deadline)
                    if not self._limiter.allow(client_ip):
                        self._count("rate_limited")
                        break
                    response = self._process(payload, client_ip)
                    if response:
                        connection.settimeout(config.DNS_TIMEOUT_SECONDS)
                        connection.sendall(len(response).to_bytes(2, "big") + response)
                except socket.timeout:
                    self._count("tcp_timeouts")
                    break
                except OSError:
                    logger.debug("TCP DNS connection from %s ended", client_ip, exc_info=True)
                    break
