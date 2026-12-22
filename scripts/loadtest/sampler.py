"""Metrics sampler: every N seconds records appliance RSS/fds/threads/CPU, SQLite sizes and row
counts, /health + /dashboard probe latency, and tails the app log for lock errors.

Writes CSV. Row counts use max(rowid)-style cheap queries on a read-only connection so the
sampler itself adds negligible load (COUNT(*) on traffic_logs every 30 s would not be negligible).
"""

import argparse
import csv
import os
import re
import sqlite3
import time

import httpx
import psutil

ap = argparse.ArgumentParser()
ap.add_argument("--pid", type=int, required=True)
ap.add_argument("--db", required=True)
ap.add_argument("--api", default="http://127.0.0.1:18000")
ap.add_argument("--out", required=True)
ap.add_argument("--log", default="")
ap.add_argument("--interval", type=float, default=30)
ap.add_argument(
    "--no-probe",
    action="store_true",
    help="skip /health and /dashboard probes (they are real load)",
)
ap.add_argument("--extra-pids", default="", help="name=pid,... (fake upstream, loadgen)")
a = ap.parse_args()

proc = psutil.Process(a.pid)
extra = {}
for item in filter(None, a.extra_pids.split(",")):
    n, p = item.split("=")
    extra[n] = psutil.Process(int(p))
tok = httpx.get(a.api + "/pair/local-token", timeout=30).json()["token"]
hdr = {"X-HomeRadar-Token": tok}
cols = [
    "t",
    "elapsed_s",
    "rss_mb",
    "vms_mb",
    "fds",
    "threads",
    "cpu_pct_total",
    "sys_cpu_per_core",
    "db_mb",
    "wal_mb",
    "traffic_rows",
    "alerts_rows",
    "trust_rows",
    "events_rows",
    "health_ms",
    "health_status",
    "dash_ms",
    "dash_kb",
    "locked_errors",
    "log_errors",
    "log_warnings",
    "dns_cache_entries",
    "dns_cache_hit_rate",
    "dns_upstream_fail",
]
for n in extra:
    cols += [f"{n}_rss_mb", f"{n}_cpu_pct"]
new = not os.path.exists(a.out)
f = open(a.out, "a", newline="")
w = csv.DictWriter(f, fieldnames=cols)
if new:
    w.writeheader()
ro = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True, timeout=5)
proc.cpu_percent(None)
for p in extra.values():
    p.cpu_percent(None)
psutil.cpu_percent(percpu=True)
t_start = time.time()
log_pos = 0
last = {}
while True:
    time.sleep(a.interval)
    row = {"t": round(time.time(), 1), "elapsed_s": round(time.time() - t_start)}
    try:
        mi = proc.memory_info()
        row.update(
            rss_mb=round(mi.rss / 2**20, 1),
            vms_mb=round(mi.vms / 2**20),
            fds=proc.num_fds(),
            threads=proc.num_threads(),
            cpu_pct_total=proc.cpu_percent(None),
        )
    except psutil.NoSuchProcess:
        print("appliance gone", flush=True)
        w.writerow(row)
        break
    row["sys_cpu_per_core"] = "/".join(str(int(x)) for x in psutil.cpu_percent(percpu=True))
    row["db_mb"] = round(os.path.getsize(a.db) / 2**20, 1)
    row["wal_mb"] = (
        round(os.path.getsize(a.db + "-wal") / 2**20, 1) if os.path.exists(a.db + "-wal") else 0
    )
    try:
        for tbl, key in (
            ("traffic_logs", "traffic_rows"),
            ("alerts", "alerts_rows"),
            ("trust_scores", "trust_rows"),
            ("events", "events_rows"),
        ):
            row[key] = (
                ro.execute(f"SELECT COALESCE(MAX(rowid),0) - 0 FROM {tbl}").fetchone()[0]
                if tbl != "traffic_logs"
                else ro.execute("SELECT COALESCE(MAX(id),0) FROM traffic_logs").fetchone()[0]
            )
    except Exception as e:
        row["traffic_rows"] = f"ERR {type(e).__name__}"
    if not a.no_probe:
        try:
            t0 = time.perf_counter()
            r = httpx.get(a.api + "/health", timeout=120)
            row["health_ms"] = round((time.perf_counter() - t0) * 1000)
            row["health_status"] = r.status_code
        except Exception as e:
            row["health_ms"] = -1
            row["health_status"] = type(e).__name__
        try:
            t0 = time.perf_counter()
            r = httpx.get(a.api + "/dashboard", headers=hdr, timeout=120)
            row["dash_ms"] = round((time.perf_counter() - t0) * 1000)
            row["dash_kb"] = round(len(r.content) / 1024, 1)
        except Exception:
            row["dash_ms"] = -1
    try:
        r2 = httpx.get(a.api + "/dns/stats", headers=hdr, timeout=30)
        if r2.status_code == 200:
            j = r2.json()
            c = j.get("cache", {})
            row["dns_cache_entries"] = c.get("entries")
            row["dns_cache_hit_rate"] = c.get("hit_rate")
            row["dns_upstream_fail"] = sum(
                u.get("failures", 0) for u in j.get("upstreams", {}).values()
            )
    except Exception:
        pass
    if a.log and os.path.exists(a.log):
        with open(a.log, "r", errors="replace") as lf:
            lf.seek(log_pos)
            chunk = lf.read()
            log_pos = lf.tell()
        row["locked_errors"] = len(re.findall(r"database is locked", chunk))
        row["log_errors"] = len(re.findall(r"\bERROR\b", chunk))
        row["log_warnings"] = len(re.findall(r"\bWARNING\b", chunk))
    for n, p in extra.items():
        try:
            row[f"{n}_rss_mb"] = round(p.memory_info().rss / 2**20, 1)
            row[f"{n}_cpu_pct"] = p.cpu_percent(None)
        except psutil.NoSuchProcess:
            pass
    w.writerow(row)
    f.flush()
