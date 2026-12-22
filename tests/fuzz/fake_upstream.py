"""Local fake upstream DNS server (127.0.0.1 only) for fuzzing the DNS proxy.

Behaviour is chosen by the FIRST label of the query name so tests are deterministic:

  slow<ms>.*     answer after <ms> milliseconds        garbage.*   reply with random bytes
  drop.*         never answer                          wrongid.*   reply with ID ^ 0xFFFF
  wrongq.*       reply (correct ID) to a DIFFERENT question  (attacker.example. A 6.6.6.6)
  tc.*           UDP: TC=1/empty; TCP: full answer     big.*       ~3.5 KB TXT answer
  cname.*        CNAME -> ads.blocked.test + A         ttl<N>.*    A record with TTL N
  srcport.*      reply from a different UDP source port  nxdomain.*  NXDOMAIN
  <anything else> A 203.0.113.x / AAAA 2001:db8::x / TXT / etc.

Run standalone:  python -m tests.fuzz.fake_upstream --port 45353
Import:          start(port) -> FakeUpstream (thread-based, .stop(), .counts)
"""

from __future__ import annotations

import argparse
import heapq
import os
import random
import socket
import struct
import threading
import time
import zlib

from dnslib import A, AAAA, CNAME, DNSHeader, DNSRecord, MX, NS, QTYPE, RCODE, RR, TXT

from tests.ports import bind_pair


def _answer(req: DNSRecord, qname: str, qtype: int, ttl: int = 60) -> DNSRecord:
    r = req.reply()
    q = req.q
    h = zlib.crc32(qname.lower().encode()) & 0xFF
    if qtype in (QTYPE.A, QTYPE.ANY):
        r.add_answer(RR(q.qname, QTYPE.A, ttl=ttl, rdata=A(f"203.0.113.{h}")))
    if qtype in (QTYPE.AAAA, QTYPE.ANY):
        r.add_answer(RR(q.qname, QTYPE.AAAA, ttl=ttl, rdata=AAAA(f"2001:db8::{h:x}")))
    if qtype in (QTYPE.TXT, QTYPE.ANY):
        r.add_answer(RR(q.qname, QTYPE.TXT, ttl=ttl, rdata=TXT("v=fuzz")))
    if qtype == QTYPE.MX:
        r.add_answer(RR(q.qname, QTYPE.MX, ttl=ttl, rdata=MX("mail.example.test", 10)))
    if qtype == QTYPE.NS:
        r.add_answer(RR(q.qname, QTYPE.NS, ttl=ttl, rdata=NS("ns.example.test")))
    # echo EDNS like a real resolver so DO/size behaviour is exercised
    r.ar = [x for x in req.ar if x.rtype == QTYPE.OPT]
    return r


class FakeUpstream:
    def __init__(self, port: int, host: str = "127.0.0.1", force: str | None = None):
        """Port 0 picks a number that is free for UDP and TCP; see ``addr``."""
        assert host.startswith("127."), "fake upstream must stay on loopback"
        if port:
            self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._udp.bind((host, port))
            self._tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._tcp.bind((host, port))
        else:
            self._udp, self._tcp = bind_pair(host)
        self.addr = self._udp.getsockname()
        self.force = (
            force  # e.g. 'garbage': answer EVERY query as if its first label started with this
        )
        self.counts: dict[str, int] = {}
        self._stop = threading.Event()
        self._heap: list = []
        self._cv = threading.Condition()
        self._alt = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._alt.bind((host, 0))
        self._tcp.listen(256)
        self._threads = [
            threading.Thread(target=t, daemon=True)
            for t in (self._udp_loop, self._sched_loop, self._tcp_loop)
        ]
        for t in self._threads:
            t.start()

    def _count(self, k: str) -> None:
        self.counts[k] = self.counts.get(k, 0) + 1

    # -- response construction -------------------------------------------------
    def respond(self, data: bytes, tcp: bool = False):
        """Return (delay_seconds, reply_bytes|None, use_alt_socket)."""
        try:
            req = DNSRecord.parse(data)
            q = req.q
        except Exception:
            self._count("unparseable")
            return 0, None, False
        qname = str(q.qname)
        first = (self.force or qname.split(".")[0]).lower()
        self._count("queries")
        if first.startswith("slow"):
            digits = "".join(c for c in first[4:] if c.isdigit()) or "1000"
            return int(digits) / 1000, _answer(req, qname, q.qtype).pack(), False
        if first.startswith("garbage"):
            return 0, random.randbytes(random.randrange(1, 300)), False
        if first.startswith("drop"):
            return 0, None, False
        if first.startswith("wrongid"):
            r = _answer(req, qname, q.qtype)
            r.header.id ^= 0xFFFF
            return 0, r.pack(), False
        if first.startswith("wrongq"):
            evil = DNSRecord.question("attacker.example", "A")
            evil.header.id = req.header.id
            r = evil.reply()
            r.add_answer(RR("attacker.example", QTYPE.A, ttl=300, rdata=A("6.6.6.6")))
            return 0, r.pack(), False
        if first.startswith("tc") and not tcp:
            r = req.reply()
            r.header.tc = 1
            return 0, r.pack(), False
        if first.startswith("big"):
            r = req.reply()
            for i in range(30):
                r.add_answer(RR(q.qname, QTYPE.TXT, ttl=60, rdata=TXT("x" * 120 + str(i))))
            return 0, r.pack(), False
        if first.startswith("cname"):
            r = req.reply()
            r.add_answer(RR(q.qname, QTYPE.CNAME, ttl=60, rdata=CNAME("ads.blocked.test")))
            r.add_answer(RR("ads.blocked.test", QTYPE.A, ttl=60, rdata=A("198.51.100.66")))
            return 0, r.pack(), False
        if first.startswith("nxdomain"):
            r = req.reply()
            r.header.rcode = RCODE.NXDOMAIN
            return 0, r.pack(), False
        ttl = 60
        if first.startswith("ttl") and first[3:].isdigit():
            ttl = int(first[3:])
        return 0, _answer(req, qname, q.qtype, ttl).pack(), first.startswith("srcport")

    # -- loops -----------------------------------------------------------------
    def _udp_loop(self):
        self._udp.settimeout(0.2)
        while not self._stop.is_set():
            try:
                data, peer = self._udp.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                delay, reply, alt = self.respond(data)
            except Exception:
                self._count("respond_errors")
                continue
            if reply is None:
                continue
            sock = self._alt if alt else self._udp
            if delay:
                with self._cv:
                    heapq.heappush(
                        self._heap, (time.monotonic() + delay, id(reply), sock, reply, peer)
                    )
                    self._cv.notify()
            else:
                try:
                    sock.sendto(reply, peer)
                except OSError:
                    pass

    def _sched_loop(self):
        while not self._stop.is_set():
            with self._cv:
                while self._heap and self._heap[0][0] <= time.monotonic():
                    _, _, sock, reply, peer = heapq.heappop(self._heap)
                    try:
                        sock.sendto(reply, peer)
                    except OSError:
                        pass
                self._cv.wait(0.05)

    def _tcp_loop(self):
        self._tcp.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self._tcp.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._tcp_conn, args=(conn,), daemon=True).start()

    def _tcp_conn(self, conn):
        with conn:
            conn.settimeout(5)
            try:
                n = int.from_bytes(conn.recv(2), "big")
                data = b""
                while len(data) < n:
                    c = conn.recv(n - len(data))
                    if not c:
                        return
                    data += c
                try:
                    delay, reply, _ = self.respond(data, tcp=True)
                except Exception:
                    return
                if reply is not None:
                    time.sleep(delay)
                    conn.sendall(len(reply).to_bytes(2, "big") + reply)
            except OSError:
                pass

    def stop(self):
        self._stop.set()
        for s in (self._udp, self._alt, self._tcp):
            try:
                s.close()
            except OSError:
                pass


def start(port: int, host: str = "127.0.0.1", force: str | None = None) -> FakeUpstream:
    return FakeUpstream(port, host, force)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=45353)
    a = ap.parse_args()
    f = start(a.port)
    print(f"fake upstream on 127.0.0.1:{a.port}", flush=True)
    try:
        while True:
            time.sleep(5)
    except KeyboardInterrupt:
        f.stop()
