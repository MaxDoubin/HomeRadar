"""Small thread-safe TTL-aware DNS response cache."""
from __future__ import annotations

import threading
import time
from collections import OrderedDict

from dnslib import DNSRecord, QTYPE, RCODE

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
        self._entries: OrderedDict[tuple, tuple[float, int, bytes]] = OrderedDict()
        self._lock = threading.RLock()
        self.hits = 0
        self.misses = 0

    def get(self, key: tuple, request_id: int) -> bytes | None:
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or entry[0] <= now:
                self._entries.pop(key, None)
                self.misses += 1
                return None
            expires, original_ttl, packed = entry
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
        return response.pack()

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
        with self._lock:
            self._entries[key] = (time.monotonic() + ttl, ttl, response.pack())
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
