"""Micro-benchmark: how the proxy writes traffic_logs (fresh connection + INSERT + commit per query,
N threads, as in backend/dns/proxy.py:402) vs a single writer thread batching commits.
Uses a scratch copy of the schema; run: bench_writes.py DB_PATH"""

import os
import sqlite3
import sys
import threading
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from backend import config  # noqa

db = sys.argv[1]


def conn():
    c = sqlite3.connect(db, timeout=30)
    c.execute("PRAGMA busy_timeout=30000")
    c.execute("PRAGMA synchronous=NORMAL")
    c.execute("PRAGMA foreign_keys=ON")
    return c


def per_query(nthreads, secs=8):
    stop = time.time() + secs
    n = [0]
    lat = []

    def w():
        while time.time() < stop:
            t = time.perf_counter()
            c = conn()
            c.execute(
                "INSERT INTO traffic_logs (device_id,domain,bytes_sent,bytes_received,was_blocked,threat_level,query_type,created_at) VALUES (1,'x.com',70,120,0,'none','A',datetime('now'))"
            )
            c.commit()
            c.close()
            lat.append(time.perf_counter() - t)
            n[0] += 1

    ts = [threading.Thread(target=w) for _ in range(nthreads)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    lat.sort()
    return n[0] / secs, lat[len(lat) // 2] * 1000, lat[int(len(lat) * 0.99)] * 1000


def batched(batch, secs=8):
    c = conn()
    stop = time.time() + secs
    n = 0
    while time.time() < stop:
        c.executemany(
            "INSERT INTO traffic_logs (device_id,domain,bytes_sent,bytes_received,was_blocked,threat_level,query_type,created_at) VALUES (1,'x.com',70,120,0,'none','A',datetime('now'))",
            [()] * batch,
        )
        c.commit()
        n += batch
    return n / secs


c = conn()
c.execute("PRAGMA journal_mode=WAL")
c.close()
for nt in (1, 4, 16, 32):
    q, p50, p99 = per_query(nt)
    print(
        f"per-query conn+commit, {nt:2d} threads: {q:8.0f} inserts/s  p50 {p50:6.1f} ms  p99 {p99:7.1f} ms",
        flush=True,
    )
for b in (1, 50, 500):
    print(f"single writer, batch {b:3d}: {batched(b):9.0f} inserts/s", flush=True)
