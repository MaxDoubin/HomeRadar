"""Small thread-safe TTL-aware DNS response cache."""
from __future__ import annotations

import threading
import time
from collections import OrderedDict

from dnslib import CNAME, DNSRecord, QTYPE, RCODE
from dnslib.dns import RDMAP

from backend import config


def request_cache_key(request: DNSRecord) -> tuple:
    """Key a lookup by everything that can change the answer: name, type, class,
    and the EDNS/DNSSEC bits (a DO or CD query must not get a non-DNSSEC answer)."""
    question = request.questions[0]
    edns = False
    do = False
    for record in request.ar:
        if record.rtype == QTYPE.OPT:
            edns = True
            do = bool(record.ttl & 0x8000)
            break
    return (
        str(question.qname).lower(), question.qtype, question.qclass,
        edns, do, bool(request.header.cd), bool(request.header.rd),
    )


def cache_key(payload: bytes) -> tuple:
    return request_cache_key(DNSRecord.parse(payload))



class DNAME(CNAME):
    """DNAME redirects everything under a name (RFC 6672). dnslib reads the record as
    opaque bytes unless it has a class for it; its target is never sent compressed."""

    def pack(self, buffer):
        buffer.encode_name_nocompress(self.label)


RDMAP["DNAME"] = DNAME

_ALIAS_MARKERS = (b"\x00\x05\x00\x01", b"\x00\x27\x00\x01", b"\x00\x40\x00\x01", b"\x00\x41\x00\x01")


def may_have_aliases(packed: bytes) -> bool:
    """Cheap pre-check: could this packed reply hold a CNAME or DNAME (or SVCB/HTTPS alias)?

    Looks for the record's TYPE+CLASS bytes, so the common plain A/AAAA answer is
    ruled out without parsing. False positives only cost a parse.
    """
    return any(marker in packed for marker in _ALIAS_MARKERS)


def alias_targets(response: DNSRecord) -> tuple[str, ...]:
    """Every name an answer redirects to: CNAME targets, the names a DNAME moves the
    looked-up name to, plus SVCB/HTTPS alias-mode targets (priority 0), lowercase
    without the trailing dot, in answer order."""
    targets: list[str] = []
    for record in response.rr:
        if record.rtype == QTYPE.DNAME:
            # "old.example DNAME new.example" sends a.b.old.example to a.b.new.example.
            # The server normally adds that as a CNAME too; don't rely on it.
            owner = "." + str(record.rname).rstrip(".").lower()
            moved = str(record.rdata).rstrip(".").lower()
            names = [str(q.qname).rstrip(".").lower() for q in response.questions] + targets
            under = [name[: -len(owner)] + "." + moved for name in names if name.endswith(owner)]
            targets.extend(name for name in under or [moved] if moved and name not in targets)
            continue
        if record.rtype == QTYPE.CNAME:
            target = getattr(record.rdata, "label", None)
        elif record.rtype in (QTYPE.HTTPS, QTYPE.SVCB) and getattr(record.rdata, "priority", 1) == 0:
            target = getattr(record.rdata, "target", None)
        else:
            continue
        if isinstance(target, (list, tuple)):  # dnslib keeps SVCB targets as raw labels
            target = b".".join(bytes(label) for label in target).decode("ascii", "replace")
        name = str(target).rstrip(".").lower() if target is not None else ""
        if name and name not in targets:
            targets.append(name)
    return tuple(targets)


def question_end(payload: bytes) -> int | None:
    """Offset just past the question NAME that follows the 12-byte header, or None
    when it is cut short or (never valid in a query) uses a compression pointer."""
    end = 12
    size = len(payload)
    while True:
        if end >= size:
            return None
        length = payload[end]
        if length == 0:
            return end + 1
        if length > 63:
            return None
        end += 1 + length


def echo_question(request_payload: bytes, response: bytes) -> bytes:
    """Return ``response`` with the question section spelled exactly as the client asked.

    Clients that randomise the case of the name they ask for (DNS 0x20) drop a reply
    whose question differs by even one letter's case. A cached or shared answer was
    built for whoever asked first, so its question is rewritten to this client's
    spelling. Done on the raw bytes: the question name directly follows the 12-byte
    header in both packets, so equal-length names that differ only in ASCII case can
    be swapped without parsing (compression pointers into it stay valid).
    """
    end = question_end(request_payload)
    if end is None or len(response) < end + 4:
        return response
    asked = request_payload[12:end]
    answered = response[12:end]
    if asked == answered or asked.lower() != answered.lower():
        return response  # already right, or not the same name: nothing safe to do
    return response[:12] + asked + response[end:]


def _negative_ttl(response: DNSRecord) -> int | None:
    """TTL for NXDOMAIN/NODATA from the SOA in the authority section (RFC 2308)."""
    for record in response.auth:
        if record.rtype == QTYPE.SOA:
            minimum = getattr(record.rdata, "times", (0, 0, 0, 0, record.ttl))[4]
            return min(record.ttl, minimum, config.DNS_NEGATIVE_MAX_TTL)
    return None


class DNSCache:
    def __init__(self, capacity: int = 4096, max_ttl: int = 3600):
        self.capacity = max(1, capacity)
        self.max_ttl = max(1, max_ttl)
        self._entries: OrderedDict[tuple, tuple[float, int, bytes, tuple[str, ...]]] = OrderedDict()
        self._lock = threading.RLock()
        self.hits = 0
        self.misses = 0

    def get(self, key: tuple, request_id: int) -> bytes | None:
        found = self.get_with_aliases(key, request_id)
        return found[0] if found else None

    def get_with_aliases(self, key: tuple, request_id: int) -> tuple[bytes, tuple[str, ...]] | None:
        """A cached answer plus the names it redirects to (CNAME targets), which the
        proxy re-checks against the block rules on every hit: the answer is shared by
        all devices, the decision is per device and the lists change over time."""
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or entry[0] <= now:
                self._entries.pop(key, None)
                self.misses += 1
                return None
            expires, original_ttl, packed, aliases = entry
            self._entries.move_to_end(key)
            self.hits += 1
        response = DNSRecord.parse(packed)
        response.header.id = request_id
        remaining = max(0, min(original_ttl, int(expires - now)))
        for record in (*response.rr, *response.auth, *response.ar):
            # An EDNS OPT record's "ttl" field carries flags (e.g. the DNSSEC OK
            # bit), not a lifetime, so it must not be rewritten.
            if record.rtype == QTYPE.OPT:
                continue
            record.ttl = min(record.ttl, remaining)
        return response.pack(), aliases

    def put(self, key: tuple, payload: bytes) -> bool:
        response = DNSRecord.parse(payload)
        if response.header.tc or response.header.qr != 1:
            return False
        rcode = response.header.rcode
        if rcode == RCODE.NOERROR and response.rr:
            ttl = min(self.max_ttl, min(record.ttl for record in response.rr))
            if ttl > 0:
                ttl = max(ttl, min(config.DNS_CACHE_MIN_TTL, self.max_ttl))
        elif rcode in (RCODE.NXDOMAIN, RCODE.NOERROR) and not response.rr:
            negative = _negative_ttl(response)  # no SOA = nothing to say how long
            if negative is None:
                return False
            ttl = min(self.max_ttl, negative)
        else:
            return False  # SERVFAIL, REFUSED, ... are never cached
        if ttl <= 0:
            return False
        response.header.id = 0
        aliases = alias_targets(response)
        with self._lock:
            self._entries[key] = (time.monotonic() + ttl, ttl, response.pack(), aliases)
            self._entries.move_to_end(key)
            while len(self._entries) > self.capacity:
                self._entries.popitem(last=False)
        return True

    def discard_names(self, matches) -> int:
        """Drop cached answers whose (lowercase, dotless-end) name satisfies ``matches(name)``."""
        with self._lock:
            doomed = [key for key in self._entries if matches(str(key[0]).rstrip("."))]
            for key in doomed:
                del self._entries[key]
            return len(doomed)

    def evict_domain(self, domain: str) -> int:
        """Drop cached answers for ``domain`` and every subdomain of it."""
        name = domain.strip().lower().rstrip(".")
        if not name:
            return 0
        suffix = "." + name
        with self._lock:
            doomed = [
                key for key in self._entries
                if str(key[0]).rstrip(".") == name or str(key[0]).rstrip(".").endswith(suffix)
            ]
            for key in doomed:
                del self._entries[key]
        return len(doomed)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self.hits = 0
            self.misses = 0

    def stats(self) -> dict:
        with self._lock:
            return {
                "entries": len(self._entries),
                "capacity": self.capacity,
                "hits": self.hits,
                "misses": self.misses,
                "hit_rate": round(self.hits / max(1, self.hits + self.misses), 3),
            }
