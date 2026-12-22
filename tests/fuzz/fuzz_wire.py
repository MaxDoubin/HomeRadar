"""Over-the-wire DNS fuzzing against the REAL appliance (python -m backend.main) on loopback.

    python -m tests.fuzz.fuzz_wire --phases all --seconds 20 --procs 4

Starts tests/fuzz/fake_upstream.py on 127.0.0.1:<port> and the appliance with DNS on another high port,
pointed ONLY at the fake upstream. Nothing leaves 127.0.0.0/8. Devices 127.0.0.2 (internet paused),
127.0.0.3 (quarantined), 127.0.0.4 (allow/block rules) are pre-seeded so clients bound to those
source addresses exercise per-device policy. Blocked names: blocked.test, evil.test.
Phases: baseline garbage blocked amplify slowloris connflood slowupstream failover cachepoison reflect alertflood
Results -> tests/fuzz/findings/wire.json
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import random
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from dnslib import DNSRecord, QTYPE, RCODE

from tests.fuzz import common
from tests.fuzz.common import (
    FINDINGS,
    ROOT,
    build_query,
    mutate,
    seed_packet,
    tcp_roundtrip,
    udp_roundtrip,
)
from tests.fuzz.fake_upstream import start as start_upstream

PHASES = "baseline garbage blocked amplify slowloris connflood slowupstream failover cachepoison reflect alertflood udpflood".split()
BLOCKED = ["blocked.test", "evil.test"]


def free_port(kind=socket.SOCK_DGRAM):
    """A port free for BOTH UDP and TCP on loopback."""
    for _ in range(100):
        with socket.socket(socket.AF_INET, kind) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        other = socket.SOCK_STREAM if kind == socket.SOCK_DGRAM else socket.SOCK_DGRAM
        try:
            with socket.socket(socket.AF_INET, other) as o:
                o.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
    raise RuntimeError("no free port")


class Appliance:
    def __init__(self, upstream_port: int, extra_env: dict | None = None):
        self.tmp = Path(tempfile.mkdtemp(prefix="fuzz-wire-"))
        self.upstream_port = upstream_port
        self.dns_port = free_port()
        self.api_port = free_port(socket.SOCK_STREAM)
        self.db = str(self.tmp / "h.db")
        env = dict(
            os.environ,
            HOMERADAR_DNS_ENABLED="true",
            HOMERADAR_DNS_HOST="127.0.0.1",
            HOMERADAR_DNS_PORT=str(self.dns_port),
            HOMERADAR_DNS_UPSTREAMS="127.0.0.1",
            HOMERADAR_DNS_UPSTREAM="127.0.0.1",
            HOMERADAR_DNS_UPSTREAM_PORT=str(upstream_port),
            HOMERADAR_DATA_DIR=str(self.tmp),
            HOMERADAR_DB_PATH=self.db,
            HOMERADAR_API_PORT=str(self.api_port),
            HOMERADAR_MDNS_ADVERTISE="false",
            HOMERADAR_ARP_SCAN_INTERVAL="86400",
            HOMERADAR_BLOCKLIST_AUTO_UPDATE="false",
            HOMERADAR_BLOCKLIST_PATH=str(self.tmp / "blocklist.txt"),
            PYTHONPATH=str(ROOT),
        )
        env.update(extra_env or {})
        (self.tmp / "blocklist.txt").write_text("\n".join(BLOCKED) + "\n")
        from backend.db import models

        models.init_db(self.db)
        with models.get_conn(self.db) as c:

            def mk(mac, ip):
                return models.upsert_device(c, mac=mac, ip=ip, hostname=None, vendor=None)

            p, q, r = (
                mk("aa:00:00:00:00:02", "127.0.0.2"),
                mk("aa:00:00:00:00:03", "127.0.0.3"),
                mk("aa:00:00:00:00:04", "127.0.0.4"),
            )
            models.set_device_policy(c, p, internet_enabled=False)
            models.set_device_authorization(c, q, 2)
            models.set_device_policy(
                c, r, blocked_domains=["kids.test"], allowed_domains=["allowed.test"]
            )
        py = os.environ.get("FUZZ_PYTHON", sys.executable)
        self.log = open(self.tmp / "appliance.log", "w")
        self.proc = subprocess.Popen(
            [py, "-m", "backend.main"], cwd=ROOT, env=env, stdout=self.log, stderr=subprocess.STDOUT
        )
        self.addr = ("127.0.0.1", self.dns_port)
        for _ in range(100):
            if udp_roundtrip(build_query("warmup.test"), self.addr, 0.5):
                return
            if self.proc.poll() is not None:
                raise RuntimeError(
                    "appliance died: " + (self.tmp / "appliance.log").read_text()[-800:]
                )
        raise RuntimeError("appliance DNS never came up")

    def alive(self):
        return self.proc.poll() is None

    def stats(self) -> dict:
        pid = self.proc.pid
        try:
            rss = int(
                [line for line in open(f"/proc/{pid}/status") if line.startswith("VmRSS")][0].split()[1]
            )
            thr = int(
                [line for line in open(f"/proc/{pid}/status") if line.startswith("Threads")][0].split()[1]
            )
            fds = len(os.listdir(f"/proc/{pid}/fd"))
        except Exception:
            return {"alive": False}
        return {"alive": True, "rss_kb": rss, "threads": thr, "fds": fds}

    def sql(self, q):
        with sqlite3.connect(self.db, timeout=30) as c:
            return c.execute(q).fetchall()

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except Exception:
            self.proc.kill()


# ---------------------------------------------------------------- probes
def probe(addr, seconds: float, names=None, timeout=1.5, tcp=False, src="127.0.0.1") -> dict:
    """Sequential legit queries; returns qps / success / latency percentiles."""
    ok = fail = 0
    lat = []
    end = time.time() + seconds
    i = 0
    while time.time() < end:
        i += 1
        name = (
            (names or (lambda i: f"probe{random.getrandbits(40)}.example.test"))(i)
            if callable(names) or names is None
            else names[i % len(names)]
        )
        qid = random.getrandbits(16)
        t = time.perf_counter()
        r = (tcp_roundtrip if tcp else udp_roundtrip)(
            build_query(name, "A", qid=qid), addr, timeout, src
        )
        d = time.perf_counter() - t
        good = False
        if r:
            try:
                x = DNSRecord.parse(r)
                good = x.header.id == qid and x.header.rcode == 0 and bool(x.rr)
            except Exception:
                pass
        if good:
            ok += 1
            lat.append(d)
        else:
            fail += 1
    lat.sort()

    def pct(p):
        return round(lat[min(len(lat) - 1, int(len(lat) * p))] * 1000, 1) if lat else None

    return {
        "ok": ok,
        "fail": fail,
        "qps": round(ok / seconds, 1),
        "p50_ms": pct(0.5),
        "p99_ms": pct(0.99),
        "success_rate": round(ok / max(1, ok + fail), 3),
    }


def _bg(fn, *args):
    p = mp.Process(target=fn, args=args, daemon=True)
    p.start()
    return p


# ---------------------------------------------------------------- attackers (run in child processes)
def _udp_fuzzer(addr, seconds, seed, q, pps=0):
    rng = random.Random(seed)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.setblocking(False)
    sent = got = parsed_bad = 0
    in_bytes = out_bytes = 0
    end = time.time() + seconds
    maxratio = 0.0
    while time.time() < end:
        pkt = (
            mutate(rng, seed_packet(rng, BLOCKED + ["allowed.test"]))
            if rng.random() < 0.95
            else rng.randbytes(rng.randrange(1, 900))
        )
        try:
            s.sendto(pkt[:65000], addr)
            sent += 1
            in_bytes += len(pkt)
        except OSError:
            pass
        try:
            while True:
                d = s.recvfrom(65535)[0]
                got += 1
                out_bytes += len(d)
                try:
                    DNSRecord.parse(d)
                except Exception:
                    parsed_bad += 1
        except BlockingIOError:
            pass
        if pps and sent % 100 == 0:
            time.sleep(max(0, sent / pps - (time.time() - (end - seconds))))
        elif sent % 2000 == 0:
            time.sleep(0.01)
    q.put(
        {
            "sent": sent,
            "responses": got,
            "unparseable_responses": parsed_bad,
            "in_bytes": in_bytes,
            "out_bytes": out_bytes,
        }
    )


def _tcp_slowloris(addr, n, hold, q):
    socks = []
    for _ in range(n):
        try:
            s = socket.create_connection(addr, timeout=2)
            s.sendall(b"\x04\x00")
            socks.append(s)  # claim a 1024-byte message, then trickle
        except OSError:
            break
    t = time.time()
    while time.time() - t < hold:
        for s in socks:  # trickle one byte every ~2s so a per-recv timeout never fires
            try:
                s.sendall(b"\x01" if time.time() - t > 1 else b"")
            except OSError:
                pass
        time.sleep(2)
    q.put(len(socks))
    for s in socks:
        s.close()


def _tcp_flood(addr, n, hold, q):
    socks = []
    for _ in range(n):
        try:
            socks.append(socket.create_connection(addr, timeout=2))
        except OSError:
            break
    time.sleep(hold)
    q.put(len(socks))
    for s in socks:
        s.close()


def _drop_flood(addr, seconds, rate_sleep, q):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    n = 0
    end = time.time() + seconds
    while time.time() < end:
        s.sendto(build_query(f"drop{random.getrandbits(48)}.example.test"), addr)
        n += 1
        if rate_sleep:
            time.sleep(rate_sleep)
    q.put(n)


# ---------------------------------------------------------------- phases
def phase_baseline(A, U, a, R):
    R["baseline_udp"] = probe(A.addr, 5)
    R["baseline_tcp"] = probe(A.addr, 3, tcp=True)
    R["baseline_blocked"] = probe(A.addr, 1, names=["x.blocked.test"])  # must all "fail" (NXDOMAIN)


def phase_garbage(A, U, a, R, pps=1500, tag="garbage"):
    """Moderate fuzz stream (pps per process) while a probe measures legit service."""
    before = A.stats()
    q = mp.Queue()
    ps = [_bg(_udp_fuzzer, A.addr, a.seconds, a.seed + i, q, pps) for i in range(a.procs)]
    t0 = time.time()
    R["garbage_probe_during"] = probe(A.addr, a.seconds)
    res = [q.get() for _ in ps]
    [p.join() for p in ps]
    tot = {k: sum(r[k] for r in res) for k in res[0]}
    time.sleep(2)
    R[tag] = dict(
        tot,
        alive=A.alive(),
        before=before,
        after=A.stats(),
        ratio_bytes=round(tot["out_bytes"] / max(1, tot["in_bytes"]), 2),
        pps=round(tot["sent"] / a.seconds),
    )
    t = time.time()
    while time.time() - t < 150 and probe(A.addr, 1, timeout=1)["success_rate"] < 0.9:
        pass
    R[tag + "_recovery_s"] = round(time.time() - t, 1)
    R[tag + "_final"] = A.stats()


def phase_udpflood(A, U, a, R):
    """Unthrottled UDP fuzz flood from every core."""
    phase_garbage(A, U, a, R, pps=0, tag="udpflood")


def phase_blocked(A, U, a, R):
    """Every qtype x name-variant for blocked names, per source device. All must come back NXDOMAIN, ID/qid echoed, never reach upstream."""
    viol = []
    n = 0
    before = U.counts.get("queries", 0)
    qtypes = [t for t in common.ALL_QTYPES if t not in (0,)][:80]

    def variants(d):
        return [d, d.upper(), d + ".", "a." + d, "A.B." + d.upper() + ".", "MiXeD." + d]

    for d in BLOCKED:
        for v in variants(d):
            for qt in qtypes:
                for tcp in (False, True):
                    if tcp and qt not in (1, 16, 255, 65):
                        continue
                    pkt = build_query(
                        v, qt, qid=random.getrandbits(16), edns=random.choice([None, 4096])
                    )
                    r = (tcp_roundtrip if tcp else udp_roundtrip)(pkt, A.addr, 2)
                    n += 1
                    try:
                        x = DNSRecord.parse(r) if r else None
                    except Exception:
                        x = None
                    if x is None or x.header.rcode != RCODE.NXDOMAIN or x.rr:
                        viol.append(
                            {
                                "name": v,
                                "qtype": qt,
                                "tcp": tcp,
                                "rcode": None if x is None else x.header.rcode,
                            }
                        )
    # hostile-label subdomains of blocked names
    for bad in [b"*", b"a b", b"+", b"=", b"\xe9", b"\x00", b"a.b", b"\xff"]:
        pkt = common.raw_query([bad + b"x", b"blocked", b"test"])
        r = udp_roundtrip(pkt, A.addr, 2)
        n += 1
        try:
            x = DNSRecord.parse(r) if r else None
        except Exception:
            x = None
        if x is None or x.header.rcode != RCODE.NXDOMAIN:
            viol.append(
                {"hostile_label": bad.hex(), "rcode": None if x is None else x.header.rcode}
            )
    # per-device policy: paused / quarantined devices get nothing, allowed.test/kids.test per rules
    for src, name, want_nx in [
        ("127.0.0.2", "ok.example.test", True),
        ("127.0.0.3", "ok.example.test", True),
        ("127.0.0.4", "kids.test", True),
        ("127.0.0.4", "SUB.KIDS.TEST.", True),
        ("127.0.0.4", "allowed.test", False),
        ("127.0.0.1", "ok.example.test", False),
    ]:
        r = udp_roundtrip(build_query(name), A.addr, 2, src=src)
        n += 1
        x = DNSRecord.parse(r) if r else None
        if x is None or (x.header.rcode == RCODE.NXDOMAIN) != want_nx:
            viol.append(
                {
                    "src": src,
                    "name": name,
                    "want_nxdomain": want_nx,
                    "rcode": None if x is None else x.header.rcode,
                }
            )
    R["blocked"] = {
        "checks": n,
        "violations": viol[:40],
        "violation_count": len(viol),
        "upstream_queries_for_blocked": U.counts.get("queries", 0) - before,
    }


def phase_amplify(A, U, a, R):
    out = {}
    for label, name, qt, edns in [
        ("big TXT edns4096 udp", "big1.example.test", "TXT", 4096),
        ("big TXT no-edns udp", "big2.example.test", "TXT", None),
        ("ANY edns", "any.example.test", "ANY", 4096),
        ("blocked A", "x.blocked.test", "A", None),
    ]:
        pkt = build_query(name, qt, edns=edns)
        r = udp_roundtrip(pkt, A.addr, 2)
        out[label] = {
            "req": len(pkt),
            "resp": len(r) if r else 0,
            "ratio": round((len(r) if r else 0) / len(pkt), 1),
        }
    pkt = build_query("big3.example.test", "TXT", edns=4096)
    r = tcp_roundtrip(pkt, A.addr, 3)
    out["big TXT tcp"] = {
        "req": len(pkt) + 2,
        "resp": len(r) + 2 if r else 0,
        "ratio": round(((len(r) + 2) if r else 0) / (len(pkt) + 2), 1),
    }
    # repeat from cache: cached response is served without re-asking upstream
    out["max_ratio"] = max(v["ratio"] for v in out.values())
    R["amplify"] = out


def phase_slowloris(A, U, a, R):
    base = A.stats()
    q = mp.Queue()
    p = _bg(_tcp_slowloris, A.addr, 200, a.seconds + 4, q)
    time.sleep(2)
    during = probe(A.addr, a.seconds, timeout=2)
    udp_during = during
    tcp_during = probe(A.addr, 3, tcp=True, timeout=2)
    blocked_during = probe(A.addr, 2, names=["x.blocked.test"], timeout=2)
    mid = A.stats()
    n = q.get()
    p.join()
    t = time.time()
    while time.time() - t < 60:
        if probe(A.addr, 1, timeout=1)["success_rate"] > 0.9:
            break
    R["slowloris"] = {
        "connections_opened": n,
        "udp_probe_during": udp_during,
        "tcp_probe_during": tcp_during,
        "blocked_probe_during_(timeouts=fail)": blocked_during,
        "stats_before": base,
        "stats_during": mid,
        "recovery_s_after_attack": round(time.time() - t, 1),
        "alive": A.alive(),
    }


def phase_connflood(A, U, a, R):
    base = A.stats()
    q = mp.Queue()
    ps = [_bg(_tcp_flood, A.addr, 3000, a.seconds + 3, q) for _ in range(2)]
    time.sleep(3)
    during = probe(A.addr, a.seconds, timeout=2)
    mid = A.stats()
    n = sum(q.get() for _ in ps)
    [p.join() for p in ps]
    time.sleep(a.seconds * 0 + 5)
    R["connflood"] = {
        "connections_opened": n,
        "probe_during": during,
        "stats_before": base,
        "stats_during": mid,
        "stats_after": A.stats(),
        "probe_after": probe(A.addr, 3, timeout=2),
        "alive": A.alive(),
    }


def phase_slowupstream(A, U, a, R):
    """Queries the upstream never answers (3s timeout each) tie up the 32-thread pool; do legit/blocked queries still get answered?"""
    base = A.stats()
    q = mp.Queue()
    ps = [_bg(_drop_flood, A.addr, a.seconds, 0.002, q) for _ in range(2)]
    time.sleep(2)
    legit = probe(A.addr, a.seconds - 2, timeout=2)
    blocked = probe(A.addr, 2, names=["x.blocked.test"], timeout=2)
    sent = sum(q.get() for _ in ps)
    [p.join() for p in ps]
    mid = A.stats()
    t = time.time()
    while time.time() - t < 120 and probe(A.addr, 1, timeout=1)["success_rate"] < 0.9:
        pass
    R["slowupstream"] = {
        "drop_queries_sent": sent,
        "legit_probe_during": legit,
        "blocked_probe_during_(timeouts=fail)": blocked,
        "stats_before": base,
        "stats_at_end_of_flood": mid,
        "recovery_s": round(time.time() - t, 1),
    }


def phase_failover(A, U, a, R):
    """(1) single upstream: garbage / wrong-txid / silent replies. (2) two upstreams [garbage, good] via the dns_upstream setting:
    a healthy second upstream must rescue the query and the broken one must be demoted."""
    out = {}
    for n in ("garbage", "wrongid", "drop", "nxdomain"):
        qid = random.getrandbits(16)
        t = time.perf_counter()
        r = udp_roundtrip(build_query(f"{n}f.example.test", qid=qid), A.addr, 8)
        x = DNSRecord.parse(r) if r else None
        out["single_" + n] = {
            "secs": round(time.perf_counter() - t, 2),
            "rcode": x.header.rcode if x else None,
            "id_matches": bool(x and x.header.id == qid),
        }
    good2 = start_upstream(A.upstream_port, "127.0.0.2")
    from backend.db import models

    try:
        with models.get_conn(A.db) as c:
            models.set_settings(c, {"dns_upstream": "127.0.0.1,127.0.0.2"})
        udp_roundtrip(
            build_query("warm-a.example.test"), A.addr, 3
        )  # upstream #1 (fast, healthy) becomes preferred
        U.force = "garbage"  # ...then it starts returning junk; #2 stays healthy
        res = []
        for i in range(10):
            r = udp_roundtrip(build_query(f"ok{i}{random.getrandbits(32)}.example.test"), A.addr, 5)
            x = DNSRecord.parse(r) if r else None
            res.append(x.header.rcode if x else None)
        out["two_upstreams_first_turns_garbage_rcodes(0=ok,2=SERVFAIL)"] = res
        out["healthy_second_upstream_queries"] = good2.counts.get("queries", 0)
    finally:
        U.force = None
        good2.stop()
        with models.get_conn(A.db) as c:
            c.execute("delete from settings where key='dns_upstream'")
    R["failover"] = out


def phase_cachepoison(A, U, a, R):
    """Upstream that answers a different question / wrong txid: does the proxy relay and CACHE it?"""
    out = {}
    pkt = build_query("wrongq1.example.test", "A", qid=0x4242)
    r = udp_roundtrip(pkt, A.addr, 5)
    x = DNSRecord.parse(r) if r else None
    out["wrongq_reply_question"] = str(x.q.qname) if x and x.questions else None
    out["wrongq_reply_answers"] = [str(rr.rdata) for rr in x.rr] if x else None
    r2 = udp_roundtrip(build_query("wrongq1.example.test", "A", qid=0x4243), A.addr, 5)
    x2 = DNSRecord.parse(r2) if r2 else None
    out["wrongq_second_query_served_from_cache_with_foreign_answer"] = (
        bool(x2 and any(str(rr.rdata) == "6.6.6.6" for rr in x2.rr))
        and U.counts.get("queries", 0) is not None
    )
    pkt = build_query("wrongidcp.example.test", "A", qid=0x1111)
    r = udp_roundtrip(pkt, A.addr, 5)
    x = DNSRecord.parse(r) if r else None
    out["wrongid_reply_id_matches_client"] = bool(x and x.header.id == 0x1111)
    out["wrongid_reply_rcode"] = x.header.rcode if x else None
    pkt = build_query("srcport1.example.test", "A")
    r = udp_roundtrip(pkt, A.addr, 5)
    out["reply_from_foreign_source_port_accepted"] = r is not None
    pkt = build_query("cname1.example.test", "A")
    r = udp_roundtrip(pkt, A.addr, 5)
    x = DNSRecord.parse(r) if r else None
    out["cname_to_blocked_domain_passed_through"] = bool(
        x
        and any(
            "ads.blocked.test" in str(rr.rdata) or "ads.blocked.test" in str(rr.rname)
            for rr in x.rr
        )
    )
    # EDNS/DO cache mixing: populate with EDNS, fetch without; response must not contain OPT
    udp_roundtrip(build_query("edns1.example.test", "A", edns=4096, do=True), A.addr, 3)
    r = udp_roundtrip(build_query("edns1.example.test", "A"), A.addr, 3)
    x = DNSRecord.parse(r) if r else None
    out["opt_record_sent_to_non_edns_client"] = bool(
        x and any(a_.rtype == QTYPE.OPT for a_ in x.ar)
    )
    # 0x20 case randomisation
    udp_roundtrip(build_query("case1.example.test", "A"), A.addr, 3)
    r = udp_roundtrip(build_query("CaSe1.ExAmPlE.test", "A"), A.addr, 3)
    x = DNSRecord.parse(r) if r else None
    out["cached_reply_question_case_differs_from_query"] = bool(
        x and str(x.q.qname) != "CaSe1.ExAmPlE.test."
    )
    R["cachepoison"] = out


def phase_reflect(A, U, a, R):
    out = {}
    q = DNSRecord.question("x.blocked.test")
    q.header.qr = 1
    r = udp_roundtrip(q.pack(), A.addr, 2)
    out["answers_qr1_packet"] = r is not None
    for op in (1, 2, 4, 5):
        q = DNSRecord.question("opcode.example.test")
        q.header.opcode = op
        before = U.counts.get("queries", 0)
        r = udp_roundtrip(q.pack(), A.addr, 3)
        out[f"opcode{op}"] = {
            "answered": r is not None,
            "rcode": DNSRecord.parse(r).header.rcode if r else None,
            "forwarded": U.counts.get("queries", 0) > before,
        }
    q = DNSRecord.question("second.example.test")
    q.add_question(DNSRecord.question("x.blocked.test").q)
    before = U.counts.get("queries", 0)
    r = udp_roundtrip(q.pack(), A.addr, 3)
    out["two_questions_second_blocked"] = {
        "answered": r is not None,
        "forwarded": U.counts.get("queries", 0) > before,
        "rcode": DNSRecord.parse(r).header.rcode if r else None,
    }
    R["reflect"] = out


def phase_alertflood(A, U, a, R):
    n0 = A.sql("select count(*) from alerts")[0][0]
    t0 = A.sql("select count(*) from traffic_logs")[0][0]
    db0 = os.path.getsize(A.db)
    N = 3000
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(2)
    t = time.time()
    ans = 0
    for _ in range(N):
        s.sendto(build_query(f"dga{random.getrandbits(40):x}.blocked.test"), A.addr)
        try:
            s.recvfrom(4096)
            ans += 1
        except socket.timeout:
            pass
    el = time.time() - t
    time.sleep(1)
    R["alertflood"] = {
        "queries": N,
        "answered": ans,
        "seconds": round(el, 1),
        "qps": round(N / el),
        "alerts_created": A.sql("select count(*) from alerts")[0][0] - n0,
        "traffic_rows_created": A.sql("select count(*) from traffic_logs")[0][0] - t0,
        "db_growth_bytes": os.path.getsize(A.db) - db0,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phases", default="all")
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--procs", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--seed", type=int, default=int(time.time()))
    ap.add_argument("--out", default=str(FINDINGS / "wire.json"))
    a = ap.parse_args()
    FINDINGS.mkdir(exist_ok=True)
    phases = PHASES if a.phases == "all" else a.phases.split(",")
    R: dict = {}
    for ph in phases:
        uport = free_port()
        U = start_upstream(uport)
        A = Appliance(uport)  # fresh appliance per phase: attacks must not contaminate each other
        t = time.time()
        print(f"== {ph}", flush=True)
        R.setdefault("start", {})[ph] = A.stats()
        try:
            try:
                globals()["phase_" + ph](A, U, a, R)
            except Exception as e:
                R[ph + "_error"] = repr(e)
            R.setdefault("phase_secs", {})[ph] = round(time.time() - t, 1)
            R[f"end_{ph}"] = A.stats()
            if not A.alive():
                R["CRASHED_IN"] = ph
            R.setdefault("log_tails", {})[ph] = (A.tmp / "appliance.log").read_text()[-600:]
        finally:
            A.stop()
            U.stop()
    Path(a.out).write_text(json.dumps(R, indent=1, default=str))
    print(
        json.dumps({k: v for k, v in R.items() if k != "log_tails"}, indent=1, default=str)[:14000]
    )


if __name__ == "__main__":
    main()
