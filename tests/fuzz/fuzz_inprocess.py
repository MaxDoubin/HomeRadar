"""In-process DNS fuzzer. Runs one worker process per core for a fixed time.

    python -m tests.fuzz.fuzz_inprocess --seconds 300 --procs 4 [--targets wire,process,cache,policy,blocklist,tcpframe]

Each target hammers one layer of backend/dns/ with random + structure-aware input and checks
(a) no unhandled exception, (b) no slow call (hang / quadratic), (c) an independent oracle
agrees with the code's decision. Findings are de-duplicated by signature and the first
reproducer is written to tests/fuzz/findings/ (hex). A JSON summary goes to stdout.

Point it at different code with  FUZZ_BACKEND_ROOT=/path/to/other/checkout  (default: this repo).
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import json
import multiprocessing as mp
import os
import random
import resource
import sys
import tempfile
import time
import traceback
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

from tests.fuzz import common
from tests.fuzz.common import FINDINGS, ref_blocked

SLOW = 0.5  # seconds: any single call slower than this is a finding


class Findings:
    def __init__(self, target: str):
        self.target = target
        self.items: dict[str, dict] = {}
        self.iterations = 0
        self.slowest = 0.0

    def add(self, kind: str, sig: str, repro: bytes | str | None, detail: str = "") -> None:
        key = f"{kind}:{sig}"
        item = self.items.setdefault(
            key, {"kind": kind, "sig": sig, "count": 0, "detail": detail[:600]}
        )
        item["count"] += 1
        if "repro" not in item and repro is not None:
            item["repro"] = repro.hex() if isinstance(repro, (bytes, bytearray)) else str(repro)

    def exc(self, repro, e: BaseException) -> None:
        tb = traceback.extract_tb(e.__traceback__)[-1]
        self.add(
            "exception", f"{type(e).__name__}@{Path(tb.filename).name}:{tb.lineno}", repro, repr(e)
        )


def _import_backend(tmp: Path):
    os.environ.update(
        {
            "HOMERADAR_DB_PATH": str(tmp / "fuzz.db"),
            "HOMERADAR_DATA_DIR": str(tmp),
            "HOMERADAR_BLOCKLIST_PATH": str(tmp / "bl.txt"),
            "HOMERADAR_MDNS_ADVERTISE": "false",
            "HOMERADAR_DNS_ENABLED": "false",
        }
    )
    root = os.environ.get("FUZZ_BACKEND_ROOT")
    if root:
        sys.path.insert(0, root)
    from backend.db import models

    models.init_db(str(tmp / "fuzz.db"))
    return models


BLOCKED = {"blocked.test", "ads.example.com", "evil.net", "tracker.co.uk"}


def _make_proxy(tmp: Path, models):
    import functools
    from backend.dns import proxy as P
    from backend.dns.blocklists import BlocklistManager

    bm = BlocklistManager(tmp / "bl.txt")
    bm.replace(set(BLOCKED))
    with models.get_conn(str(tmp / "fuzz.db")) as conn:

        def dev(mac, ip):
            return models.upsert_device(conn, mac=mac, ip=ip, hostname=None, vendor=None)

        paused, quarantined, rules = (
            dev("aa:00:00:00:00:02", "127.0.0.2"),
            dev("aa:00:00:00:00:03", "127.0.0.3"),
            dev("aa:00:00:00:00:04", "127.0.0.4"),
        )
        models.set_device_policy(conn, paused, internet_enabled=False)
        models.set_device_authorization(conn, quarantined, 2)
        models.set_device_policy(
            conn, rules, blocked_domains=["kids-block.test"], allowed_domains=["allowed.test"]
        )
        models.set_settings(
            conn,
            {
                "custom_dns_records": json.dumps(
                    {
                        "nas.home": "192.168.1.5",
                        "Printer.Home.": "192.168.1.6",
                        "v6.home": "fd00::1",
                    }
                )
            },
        )
    P.get_conn = functools.partial(models.get_conn, str(tmp / "fuzz.db"))
    px = P.DNSProxy(bm, port=0, dynamic_upstream=False)
    px.forwarded: list[bytes] = []

    def fake_forward(payload):
        px.forwarded.append(payload)
        from dnslib import DNSRecord, A, RR, QTYPE

        req = DNSRecord.parse(payload)
        r = req.reply()
        if (
            str(req.q.qname).lower().startswith("c")
        ):  # some names are CNAME-cloaked onto a blocked host
            from dnslib import CNAME

            r.add_answer(RR(req.q.qname, QTYPE.CNAME, ttl=30, rdata=CNAME("cdn.evil.net")))
            r.add_answer(RR("cdn.evil.net", QTYPE.A, ttl=30, rdata=A("203.0.113.66")))
        else:
            r.add_answer(RR(req.q.qname, QTYPE.A, ttl=30, rdata=A("203.0.113.9")))
        return r.pack()

    px._forward = fake_forward
    return px, P


# ------------------------------------------------------------------ targets
def t_wire(rng, F, tmp, models):
    """Raw bytes -> inspect_query / error_response / truncate_for_udp / udp_size_limit / cache_key."""
    from backend.dns import proxy as P
    from backend.dns.cache import cache_key
    from backend.dns.blocklists import BlocklistManager

    bm = BlocklistManager(tmp / "bl.txt")
    bm.replace(set(BLOCKED))
    pkt = (
        common.mutate(rng, common.seed_packet(rng, list(BLOCKED)))
        if rng.random() < 0.9
        else rng.randbytes(rng.randrange(0, 600))
    )
    for fn in (
        lambda: P.inspect_query(pkt, bm),
        lambda: P.error_response(pkt),
        lambda: P.truncate_for_udp(pkt, pkt),
        lambda: P.udp_size_limit(pkt),
        lambda: cache_key(pkt),
    ):
        t = time.perf_counter()
        try:
            fn()
        except Exception as e:  # expected for garbage: only dnslib DNSError/ValueError/IndexError-ish. Record the *type* so surprising ones stand out
            if type(e).__name__ not in {
                "DNSError",
                "DNSLabelError",
                "ValueError",
                "IndexError",
                "struct.error",
                "error",
                "UnicodeError",
                "UnicodeDecodeError",
                "BufferError",
            }:
                F.exc(pkt, e)
        dt = time.perf_counter() - t
        F.slowest = max(F.slowest, dt)
        if dt > SLOW:
            F.add("slow", "wire", pkt, f"{dt:.2f}s")


_PROCESS_STATE: dict = {}  # one proxy per target, built on first use and reused for the whole run


def t_process(rng, F, tmp, models, state=_PROCESS_STATE):
    """Full DNSProxy._process (real policy/blocklist/DB/cache/custom DNS; forwarder stubbed) with oracles."""
    from dnslib import DNSRecord, RCODE

    if "px" not in state:
        state["px"], state["P"] = _make_proxy(tmp, models)
    px = state["px"]
    client = rng.choice(
        ["127.0.0.1", "127.0.0.1", "127.0.0.2", "127.0.0.3", "127.0.0.4", "10.0.0.9", "8.8.8.8"]
    )
    r = rng.random()
    if r < 0.25:
        pkt = common.hostile_label_name(rng, rng.choice(sorted(BLOCKED)))
    elif r < 0.85:
        pkt = common.seed_packet(
            rng, sorted(BLOCKED) + ["allowed.test", "kids-block.test", "nas.home"]
        )
        if rng.random() < 0.5:
            pkt = common.mutate(rng, pkt)
    else:
        pkt = rng.randbytes(rng.randrange(0, 200))
    before = len(px.forwarded)
    t = time.perf_counter()
    try:
        resp = px._process(pkt, client)
    except Exception as e:
        F.exc(pkt, e)
        return
    dt = time.perf_counter() - t
    F.slowest = max(F.slowest, dt)
    if dt > SLOW:
        F.add("slow", "process", pkt, f"{dt:.2f}s")
    forwarded = len(px.forwarded) > before
    try:
        req = DNSRecord.parse(pkt)
        qn = str(req.q.qname)
    except Exception:
        req = None
    if resp is not None:
        try:
            rr = DNSRecord.parse(resp)
            if req is not None and rr.header.id != req.header.id:
                F.add("id-mismatch", "response id != request id", pkt)
            if not rr.header.qr:
                F.add("bad-response", "QR bit clear in response", pkt)
        except Exception as e:
            F.add("bad-response", "unparseable response", pkt, repr(e))
    if req is None or not req.questions:
        return
    if (
        pkt[2] & 0x80 and resp is not None
    ):  # the QR bit on the wire (not dnslib's view of a mutated header)
        F.add("reflection", "answers a packet that already has QR=1", pkt)
    if req.header.opcode != 0 and forwarded:
        F.add("opcode", f"forwards opcode {req.header.opcode} upstream", pkt)
    if len(req.questions) > 1 and forwarded:
        F.add("multi-question", "forwards QDCOUNT>1 upstream after checking only question 1", pkt)
    # decision oracle (public clients are refused regardless)
    if client == "8.8.8.8":
        if pkt[2] & 0x80:
            return  # a response packet gets no reply at all, from anyone (DNS-FZ-22)
        if resp is None or DNSRecord.parse(resp).header.rcode != RCODE.REFUSED:
            F.add("wrong-decision", "public client not REFUSED", pkt)
        return
    # The block/allow oracle only applies to what the proxy treats as a lookup: one standard QUERY.
    # Responses are dropped, other opcodes get NOTIMP and QDCOUNT != 1 gets FORMERR (DNS-FZ-07/08/09),
    # whatever the name is; the checks above already cover those.
    if (
        pkt[2] & 0x80
        or req.header.opcode != 0
        or len(req.questions) != 1
        or int.from_bytes(pkt[4:6], "big") != 1
    ):
        if forwarded:
            F.add(
                "wrong-decision", "a packet that is not a single standard query was forwarded", pkt
            )
        return
    must_block = ref_blocked(qn, BLOCKED) or client in ("127.0.0.2", "127.0.0.3")
    if client == "127.0.0.4":
        low = qn.lower().rstrip(".")
        must_block = must_block or (low == "kids-block.test" or low.endswith(".kids-block.test"))
    if must_block and (
        forwarded or resp is None or DNSRecord.parse(resp).header.rcode != RCODE.NXDOMAIN
    ):
        F.add(
            "wrong-decision",
            "blocked name resolved/forwarded",
            pkt,
            f"client={client} qname={qn!r} forwarded={forwarded}",
        )
    if resp is not None:
        got = DNSRecord.parse(resp)
        if got.questions and str(got.q.qname) != qn:
            F.add(
                "question-echo",
                "reply does not copy the question name as asked (0x20)",
                pkt,
                f"asked={qn!r} got={str(got.q.qname)!r}",
            )
        # CNAME cloaking: no reply may carry a record that names a blocked domain
        # (a device's own allow rule covers the site it names even when an ad host serves it)
        allowlisted = client == "127.0.0.4" and ref_blocked(qn, {"allowed.test"})
        if (
            not must_block
            and not allowlisted
            and any(ref_blocked(str(x.rdata), BLOCKED) for x in got.rr if x.rtype == 5)
        ):
            F.add(
                "wrong-decision",
                "CNAME to a blocked name returned to the client",
                pkt,
                f"client={client} qname={qn!r}",
            )


def t_cache(rng, F, tmp, models):
    from dnslib import A, DNSRecord, QTYPE, RR, EDNS0
    from backend.dns import cache as C

    clock = [1000.0]
    real = C.time.monotonic
    C.time.monotonic = lambda: clock[0]
    try:
        c = C.DNSCache(rng.choice([1, 2, 4, 16]), rng.choice([1, 30, 3600]))
        names = [f"n{i}.example.test" for i in range(6)]
        live: dict[tuple, tuple[float, int]] = {}
        for _ in range(200):
            op = rng.random()
            name = rng.choice(names)
            key = (name + ".", 1, 1)
            if op < 0.4:
                ttl = rng.choice([0, 1, 5, 60, 300, 86400, 2**31, 2**32 - 1])
                q = DNSRecord.question(name)
                r = q.reply()
                r.add_answer(RR(name, QTYPE.A, ttl=ttl, rdata=A("1.2.3.4")))
                if rng.random() < 0.3:
                    r.add_ar(EDNS0(udp_len=4096, flags="do"))
                c.put(key, r.pack())
            elif op < 0.8:
                rid = rng.getrandbits(16)
                try:
                    out = c.get(key, rid)
                except Exception as e:
                    F.exc(None, e)
                    continue
                if out is not None:
                    rec = DNSRecord.parse(out)
                    if rec.header.id != rid:
                        F.add("cache", "cached reply carries wrong id")
                    for rr_ in rec.rr:
                        if rr_.ttl > c.max_ttl:
                            F.add("cache", "ttl above max_ttl")
                    for rr_ in rec.ar:
                        if rr_.rtype == QTYPE.OPT and rr_.ttl == 0 and False:
                            pass
            else:
                clock[0] += rng.choice([0.4, 1, 5, 100, 4000])
            if len(c._entries) > c.capacity:
                F.add("cache", "exceeds capacity")
    finally:
        C.time.monotonic = real


def _ref_policy(policy, domain, now):
    if not policy.get("internet_enabled", True):
        return True
    d = domain.lower().rstrip(".")
    labels = d.split(".")
    parents = {".".join(labels[i:]) for i in range(len(labels) - 1)}

    def norm(e):
        return e.strip().lower().rstrip(".")

    if any(norm(e) in parents for e in policy.get("allowed_domains", [])):
        return False
    if any(norm(e) in parents for e in policy.get("blocked_domains", [])):
        return True
    s, e = policy.get("block_start"), policy.get("block_end")
    if s and e:
        s_, e_ = dtime.fromisoformat(s), dtime.fromisoformat(e)
        n = now.time()
        if s_ == e_:
            return False
        return (s_ <= n < e_) if s_ < e_ else (n >= s_ or n < e_)
    return False


def t_policy(rng, F, tmp, models):
    from backend.dns import policy as POL

    odd_clocks = [
        "24:00",
        "2100",
        "21",
        "21:00Z",
        "21:00+05:00",
        "٢١:٠٠",
        "",
        " 21:00",
        "21:00:00.5",
        "T21:00",
        "99:99",
        "garbage",
    ]

    def clock():
        seconds = f":{rng.randrange(60):02d}" if rng.random() < 0.3 else ""
        return f"{rng.randrange(24):02d}:{rng.randrange(60):02d}{seconds}"

    def odd_clock():
        return rng.choice(odd_clocks)

    pol = {
        "internet_enabled": rng.random() < 0.8,
        "block_start": clock() if rng.random() < 0.8 else odd_clock(),
        "block_end": clock() if rng.random() < 0.8 else odd_clock(),
        "blocked_domains": [
            common.rand_domain(rng, ["x.test", "y.test"]) for _ in range(rng.randrange(4))
        ],
        "allowed_domains": [
            common.rand_domain(rng, ["x.test", "z.test"]) for _ in range(rng.randrange(3))
        ],
    }
    if rng.random() < 0.2:
        pol = rng.choice(
            [
                None,
                {},
                {"allowed_domains": None},
                {"blocked_domains": "x.test"},
                {"blocked_domains": [5]},
            ]
        )
    dom = common.rand_domain(rng, ["x.test", "y.test", "z.test"])
    dom = rng.choice([dom, dom.upper(), dom + "."])
    now = datetime(2025, 1, 1) + timedelta(seconds=rng.randrange(86400), days=rng.randrange(300))
    try:
        got = POL.evaluate_policy(pol, dom.lower().rstrip("."), now).blocked
    except Exception as e:
        F.exc(json.dumps([pol, dom]), e)
        return
    clean = pol and all(isinstance(v, (bool, str, list)) or v is None for v in pol.values())
    try:
        if clean and all(
            isinstance(pol.get(k) or [], list)
            and all(isinstance(x, str) for x in (pol.get(k) or []))
            for k in ("blocked_domains", "allowed_domains")
        ):
            want = _ref_policy(pol, dom, now)
            if want != got:
                F.add(
                    "wrong-decision",
                    "policy differs from reference",
                    json.dumps([pol, dom, str(now)]),
                    f"got={got} want={want}",
                )
    except Exception:
        pass  # reference choked on odd clocks; exceptions in the code under test are what we record
    # allow/deny round-trip: an exact rule must always hit
    d = common.rand_domain(rng)
    if POL.evaluate_policy({"blocked_domains": [d]}, d).blocked is not True:
        F.add("wrong-decision", "exact blocked_domains rule did not block", d)
    if (
        POL.evaluate_policy({"blocked_domains": [d], "allowed_domains": [d]}, d).blocked
        is not False
    ):
        F.add("wrong-decision", "allowlist did not beat blocklist", d)


_FORMS = [".{d}", "*.{d}", "{D}.", " {d} ", "http://{d}/", "||{d}^", "{d}:443", "{d}/", "xn--"]


def t_blocklist(rng, F, tmp, models):
    from backend.dns import blocklists as B

    parts = []
    for _ in range(rng.randrange(1, 40)):
        d = common.rand_domain(rng)
        r = rng.random()
        parts.append(
            rng.choice(
                [
                    f"0.0.0.0 {d}",
                    f"127.0.0.1\t{d}  # c",
                    f"{d}",
                    f"||{d}^",
                    f"||{d}^$third-party",
                    f"*.{d}",
                    f"{d.upper()}.",
                    f"::1 {d}",
                    f"@@||{d}^",
                    f"{d}##.banner",
                    f"! see {d} for details",
                    f"# {d}",
                    "[Adblock Plus 2.0]",
                    f"{d},{common.rand_domain(rng)}##.ad",
                    "x" * rng.choice([100, 70000]) + "." + d,
                    ".".join(["a" * 63] * 5),
                    d + "\x00",
                    d + "\r",
                    "\x00" * 50,
                    "𝔢𝔳𝔦𝔩." + d,
                    "bücher.de",
                    "xn--bcher-kva.de",
                    "İ.test",
                    "K.test",
                    "a" * 300,
                    "0.0.0.0",
                    "999.999.999.999",
                    "1.2.3.4",
                ]
            )
        )
    text = rng.choice(["\n", "\r\n", "\r", "\n\n"]).join(parts)
    t = time.perf_counter()
    try:
        out = B.parse_blocklist(text)
    except Exception as e:
        F.exc(text.encode("utf-8", "surrogatepass"), e)
        return
    dt = time.perf_counter() - t
    F.slowest = max(F.slowest, dt)
    if dt > SLOW:
        F.add(
            "slow",
            "parse_blocklist",
            text[:2000].encode("utf-8", "replace"),
            f"{dt:.2f}s for {len(text)} chars",
        )
    for dom in out:
        if (
            B.normalize_domain(dom) != dom
            or len(dom) > 253
            or any(len(x) > 63 for x in dom.split("."))
        ):
            F.add(
                "blocklist", "accepted a non-canonical / over-long domain", dom.encode(), dom[:100]
            )
    # lines that must NOT yield a block entry
    cache: list = []

    def listed_elsewhere():
        """What the list blocks without its comment and cosmetic lines (a random domain can also be on a real line)."""
        if not cache:
            cache.append(
                B.parse_blocklist(
                    "\n".join(
                        x
                        for x in text.splitlines()
                        if not x.strip().startswith("!") and "##" not in x
                    )
                )
            )
        return cache[0]

    for line in text.splitlines():
        ll = line.strip()
        if "##" in ll and not ll.startswith(("#", "!")):
            host = ll.split("##", 1)[0]
            if host in out and "," not in host and host not in listed_elsewhere():
                F.add(
                    "false-positive",
                    "cosmetic filter 'site##selector' blocks the whole site",
                    line.encode("utf-8", "replace"),
                )
        if ll.startswith("@@"):
            dd = ll[4:].split("^", 1)[0]
            if dd in out and not any(
                p.startswith(("0.0.0.0", "||" + dd)) and dd in p for p in parts if p != line
            ):
                F.add(
                    "false-positive",
                    "adblock exception rule @@||d^ produced a block entry",
                    line.encode(),
                )
        if (
            ll.startswith("!")
            and len(ll.split()) > 1
            and any(
                w in out and w.count(".") and w not in listed_elsewhere() for w in ll.split()[1:]
            )
        ):
            F.add(
                "false-positive",
                "domain mentioned in a '!' comment line gets blocked",
                line.encode("utf-8", "replace"),
            )
    # matching oracle
    bm = B.BlocklistManager(tmp / "bl2.txt")
    bm._domains = set(out)
    for dom in list(out)[:5]:
        for name in (dom, "x." + dom, "A.B." + dom.upper(), dom + ".", "EVIL." + dom + "."):
            if not bm.is_blocked(name):
                F.add("wrong-decision", "listed domain / subdomain not blocked", name.encode())
        name = rng.choice(["a b", "*", "a+b", "\x00", "é", "a=b", "a/b", "a_b"]) + "." + dom
        if not bm.is_blocked(name):
            F.add(
                "bypass",
                "subdomain with a non-LDH label char escapes the blocklist",
                name.encode("utf-8", "replace"),
                repr(name),
            )


_TCPFRAME_STATE: dict = {}  # one proxy per target, built on first use and reused for the whole run


def t_tcpframe(rng, F, tmp, models, state=_TCPFRAME_STATE):
    """_handle_tcp with a scripted connection: random lengths/partial reads. Must terminate, never raise."""
    if "px" not in state:
        state["px"], state["P"] = _make_proxy(tmp, models)
    px = state["px"]
    pkt = (
        common.mutate(rng, common.seed_packet(rng, sorted(BLOCKED))) if rng.random() < 0.7 else b""
    )
    mode = rng.randrange(5)
    stream = {
        0: len(pkt).to_bytes(2, "big") + pkt,
        1: (len(pkt) + rng.randrange(1, 9)).to_bytes(2, "big") + pkt,
        2: b"\x00\x00" + pkt,
        3: b"\xff\xff" + pkt,
        4: len(pkt).to_bytes(2, "big")[:1],
    }[mode]

    class Conn:
        def __init__(s):
            s.buf = stream
            s.sent = b""
            s.calls = 0

        def settimeout(s, v):
            pass

        def recv(s, n):
            s.calls += 1
            if s.calls > 70000:
                raise OSError("too many reads")
            out, s.buf = s.buf[:n], s.buf[n:]
            return out

        def sendall(s, d):
            s.sent += d

        def __enter__(s):
            return s

        def __exit__(s, *a):
            return False

    c = Conn()
    t = time.perf_counter()
    try:
        px._handle_tcp(c, "127.0.0.1")
    except Exception as e:
        F.exc(stream, e)
        return
    dt = time.perf_counter() - t
    if dt > SLOW:
        F.add("slow", "tcp", stream, f"{dt:.2f}s")
    if mode == 0 and c.sent:
        n = int.from_bytes(c.sent[:2], "big")
        if n != len(c.sent) - 2:
            F.add("tcpframe", "response length prefix != body length", stream)


TARGETS = {
    "wire": t_wire,
    "process": t_process,
    "cache": t_cache,
    "policy": t_policy,
    "blocklist": t_blocklist,
    "tcpframe": t_tcpframe,
}


def worker(target: str, seconds: float, seed: int, q):
    tmp = Path(tempfile.mkdtemp(prefix=f"fuzz-{target}-"))
    import logging

    logging.disable(logging.CRITICAL)
    models = _import_backend(tmp)
    rng = random.Random(seed)
    F = Findings(target)
    fn = TARGETS[target]
    rss0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    end = time.time() + seconds
    n = 0
    while time.time() < end:
        for _ in range(50):
            try:
                fn(rng, F, tmp, models)
            except Exception as e:  # harness bug: record, keep going
                F.add(
                    "harness-error",
                    f"{type(e).__name__}:{e}"[:80],
                    None,
                    traceback.format_exc()[-400:],
                )
            n += 1
    F.iterations = n
    q.put(
        {
            "target": target,
            "seed": seed,
            "iterations": n,
            "slowest_s": round(F.slowest, 4),
            "rss_growth_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - rss0,
            "findings": F.items,
        }
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--procs", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--targets", default=",".join(TARGETS))
    ap.add_argument("--seed", type=int, default=int(time.time()))
    ap.add_argument("--out", default=str(FINDINGS / "inprocess.json"))
    a = ap.parse_args()
    targets = a.targets.split(",")
    FINDINGS.mkdir(exist_ok=True)
    q = mp.Queue()
    results = []
    # every target gets the same wall time; run in waves of --procs processes
    jobs = [(targets[k % len(targets)], a.seed + k) for k in range(max(a.procs, len(targets)))]
    for i in range(0, len(jobs), a.procs):
        ps = [
            mp.Process(target=worker, args=(t, a.seconds, sd, q)) for t, sd in jobs[i : i + a.procs]
        ]
        for p in ps:
            p.start()
        for _ in ps:
            results.append(q.get())
        for p in ps:
            p.join()
    merged: dict[str, dict] = {}
    total = collections.Counter()
    for r in results:
        total[r["target"]] += r["iterations"]
        for k, v in r["findings"].items():
            m = merged.setdefault(f"{r['target']}/{k}", dict(v, count=0))
            m["count"] += v["count"]
    out = {
        "iterations": dict(total),
        "total_iterations": sum(total.values()),
        "workers": [{k: v for k, v in r.items() if k != "findings"} for r in results],
        "findings": merged,
    }
    Path(a.out).write_text(json.dumps(out, indent=1, default=repr))
    print(json.dumps({"iterations": out["iterations"], "total": out["total_iterations"]}, indent=1))
    for k, v in sorted(merged.items()):
        print(
            f"[{v['count']:>6}] {k}\n         repro={str(v.get('repro'))[:160]}\n         {v['detail'][:200]}"
        )


if __name__ == "__main__":
    main()
