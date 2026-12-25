#!/usr/bin/env python3
"""Summarise a run directory per stage: DNS qps/loss/latency, web latencies, appliance CPU/RSS.

  analyze.py RUN_DIR [--csv out.csv]
Latency percentiles per stage are the mean of the 5 s window percentiles (worst window shown as max-p99);
the generator keeps raw per-window samples so each window percentile is exact.
"""

import csv
import glob
import json
import os
import statistics as st
import sys

run = sys.argv[1]
stages = [
    (float(t), n)
    for t, n in (line.strip().split(",", 1) for line in open(os.path.join(run, "stages.csv")))
]
dns = []
for f in glob.glob(os.path.join(run, "metrics", "dns_*.jsonl")):
    for line in open(f):
        try:
            dns.append(json.loads(line))
        except Exception:
            pass
web = []
try:
    for line in open(os.path.join(run, "metrics", "web.jsonl")):
        try:
            web.append(json.loads(line))
        except Exception:
            pass
except FileNotFoundError:
    pass
samples = list(csv.DictReader(open(os.path.join(run, "metrics", "samples.csv"))))


def num(x):
    try:
        return float(x)
    except Exception:
        return None


def m(xs):
    xs = [x for x in xs if x is not None]
    return round(st.mean(xs), 2) if xs else None


def mx(xs):
    xs = [x for x in xs if x is not None]
    return round(max(xs), 2) if xs else None


rows = []
for i, (t0, name) in enumerate(stages):
    t1 = stages[i + 1][0] if i + 1 < len(stages) else t0 + 1e9
    if name in ("up", "scenario_end"):
        continue
    skip = 10  # drop first 10 s of each stage: ramp settling
    d = [r for r in dns if t0 + skip <= r["t"] < t1]
    if not d:
        continue
    by_t = {}
    for r in d:
        by_t.setdefault(round(r["t"] / 5), []).append(r)
    sent = sum(r["sent"] for r in d)
    recv = sum(r["recv"] for r in d)
    span = max(1, len(by_t)) * 5
    w = [r for r in web if t0 + skip <= r["t"] < t1]
    s = [r for r in samples if t0 + skip <= float(r["t"]) < t1]
    rows.append(
        {
            "stage": name,
            "target_qps": round(sum(r["target_qps"] for r in by_t[next(iter(by_t))])),
            "sent_qps": round(sent / span, 1),
            "recv_qps": round(recv / span, 1),
            "loss_pct": round(100 * (sent - recv) / max(1, sent), 2),
            "timeouts": sum(r["timeouts"] for r in d),
            "servfail": sum(r["servfail"] for r in d),
            "p50_ms": m([r["p50"] for r in d]),
            "p95_ms": m([r["p95"] for r in d]),
            "p99_ms": m([r["p99"] for r in d]),
            "worst_p99_ms": mx([r["p99"] for r in d]),
            "max_ms": mx([r["max"] for r in d]),
            "app_cpu_pct": m([num(x["cpu_pct_total"]) for x in s]),
            "rss_mb": mx([num(x["rss_mb"]) for x in s]),
            "threads": mx([num(x["threads"]) for x in s]),
            "fds": mx([num(x["fds"]) for x in s]),
            "dash_p95_ms": m([r["dash_p95"] for r in w]),
            "dash_max_ms": mx([r["dash_max"] for r in w]),
            "ws_gap_p95_ms": m([r["ws_gap_p95"] for r in w]),
            "ws_gap_max_ms": mx([r["ws_gap_max"] for r in w]),
            "ws_drops": mx([r["ws_drops"] for r in w]),
            "health_ms_max": mx([num(x["health_ms"]) for x in s]),
            "locked": sum(int(num(x.get("locked_errors")) or 0) for x in s),
        }
    )
if "--csv" in sys.argv:
    out = sys.argv[sys.argv.index("--csv") + 1]
    with open(out, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
cols = [
    "stage",
    "target_qps",
    "sent_qps",
    "recv_qps",
    "loss_pct",
    "p50_ms",
    "p95_ms",
    "p99_ms",
    "worst_p99_ms",
    "max_ms",
    "app_cpu_pct",
    "rss_mb",
    "dash_p95_ms",
    "health_ms_max",
]
print(" ".join(f"{c[:12]:>12}" for c in cols))
for r in rows:
    print(" ".join(f"{str(r[c]):>12}" for c in cols))
