"""Household simulator: per-device DNS clients (each bound to its own 127.0.x.y) plus
dashboard pollers and /ws WebSocket holders.

Everything is driven by a control file (JSON, re-read every second) so a run can be ramped,
bursted or paused from the outside:
  {"qps": 10, "dash_clients": 2, "dash_interval": 5, "ws_clients": 2}
Writes one JSON line per 5 s window per worker to <outdir>/dns_<k>.jsonl and web.jsonl.
Traffic is strictly loopback.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import multiprocessing as mp
import os
import random
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import QueryMix, roster  # noqa: E402

WINDOW = 5.0


def pct(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(len(xs) * p))], 2)


def read_control(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


def build_query(name: str, qtype: str, txid: int) -> bytes:
    out = struct.pack(">HHHHHH", txid, 0x0100, 1, 0, 0, 0)
    for label in name.split("."):
        b = label.encode()
        out += bytes([len(b)]) + b
    return out + b"\x00" + struct.pack(">HH", 28 if qtype == "AAAA" else 1, 1)


async def dns_worker(k, nprocs, ndev, dns_addr, control, outdir, seed):
    loop = asyncio.get_running_loop()
    devs = [d for d in roster(ndev) if d["i"] % nprocs == k]
    socks, mixes = [], []
    for d in devs:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setblocking(False)
        s.bind((d["ip"], 0))
        socks.append(s)
        mixes.append(QueryMix(seed * 1000 + d["i"]))
    cum, acc = [], 0.0
    for d in devs:
        acc += d["weight"]
        cum.append(acc)
    total_weight_all = sum(d["weight"] for d in roster(ndev))
    share = acc / total_weight_all
    pending = {}  # (sock_idx, txid) -> (t0, blocked)
    win = dict(sent=0, recv=0, timeouts=0, nx=0, servfail=0, other=0, lat=[], lat_blk=[], err=0)
    rnd = random.Random(seed)
    txctr = [0] * len(devs)

    def on_readable(idx):
        s = socks[idx]
        while True:
            try:
                data = s.recv(4096)
            except (BlockingIOError, InterruptedError):
                return
            except OSError:
                win["err"] += 1
                return
            if len(data) < 12:
                continue
            txid = struct.unpack(">H", data[:2])[0]
            ent = pending.pop((idx, txid), None)
            if ent is None:
                continue
            ms = (time.perf_counter() - ent[0]) * 1000
            win["recv"] += 1
            (win["lat_blk"] if ent[1] else win["lat"]).append(ms)
            rcode = data[3] & 0xF
            if rcode == 3:
                win["nx"] += 1
            elif rcode == 2:
                win["servfail"] += 1
            elif rcode != 0:
                win["other"] += 1

    for i, s in enumerate(socks):
        loop.add_reader(s.fileno(), on_readable, i)

    out = open(os.path.join(outdir, f"dns_{k}.jsonl"), "a", buffering=1)
    t_win = time.time()
    ctl = {"qps": 0}
    last_ctl = 0.0
    tick = 0.005
    next_t = time.perf_counter()
    while True:
        if time.time() - last_ctl > 1:
            c = read_control(control)
            if c is not None:
                ctl = c
            last_ctl = time.time()
            if ctl.get("stop"):
                break
        rate = float(ctl.get("qps", 0)) * share
        lam = rate * tick
        if lam <= 0:
            n = 0
        elif lam < 30:
            L = math.exp(-lam)
            p = 1.0
            n = 0
            while True:
                p *= rnd.random()
                if p <= L:
                    break
                n += 1
        else:
            n = max(0, int(rnd.gauss(lam, math.sqrt(lam))))
        for _ in range(n):
            x = rnd.random() * acc
            idx = next(i for i, c in enumerate(cum) if c >= x)
            name, qt = mixes[idx].next()
            txctr[idx] = (txctr[idx] + 1) & 0xFFFF
            txid = txctr[idx]
            pending[(idx, txid)] = (time.perf_counter(), name.startswith("track"))
            try:
                socks[idx].sendto(build_query(name, qt, txid), dns_addr)
                win["sent"] += 1
            except OSError:
                win["err"] += 1
                pending.pop((idx, txid), None)
        if time.time() - t_win >= WINDOW:
            cutoff = time.perf_counter() - 4.0
            dead = [key for key, v in pending.items() if v[0] < cutoff]
            for key in dead:
                pending.pop(key)
                win["timeouts"] += 1
            rec = {
                "t": round(time.time(), 1),
                "worker": k,
                "target_qps": ctl.get("qps", 0) * share,
                "sent": win["sent"],
                "recv": win["recv"],
                "timeouts": win["timeouts"],
                "nx": win["nx"],
                "servfail": win["servfail"],
                "other": win["other"],
                "err": win["err"],
                "qps_sent": round(win["sent"] / WINDOW, 1),
                "qps_recv": round(win["recv"] / WINDOW, 1),
                "p50": pct(win["lat"], 0.5),
                "p95": pct(win["lat"], 0.95),
                "p99": pct(win["lat"], 0.99),
                "max": round(max(win["lat"] + win["lat_blk"] + [0]), 2),
                "blk_p50": pct(win["lat_blk"], 0.5),
                "blk_p99": pct(win["lat_blk"], 0.99),
                "inflight": len(pending),
            }
            out.write(json.dumps(rec) + "\n")
            win.update(
                sent=0, recv=0, timeouts=0, nx=0, servfail=0, other=0, err=0, lat=[], lat_blk=[]
            )
            t_win = time.time()
        next_t += tick
        delay = next_t - time.perf_counter()
        if delay < -0.5:
            next_t = time.perf_counter()  # generator itself overloaded; note via target vs sent
        await asyncio.sleep(max(0, delay))


def dns_main(*a):
    asyncio.run(dns_worker(*a))


async def web_main(api, control, outdir):
    import httpx
    import websockets

    async with httpx.AsyncClient(base_url=api, timeout=60) as c:
        r = await c.get("/pair/local-token")
        token = r.json()["token"]
    hdr = {"X-HomeRadar-Token": token}
    stats = {
        "dash": [],
        "dash_err": 0,
        "dash_other": [],
        "ws_snap": [],
        "ws_gap": [],
        "ws_connects": 0,
        "ws_drops": 0,
        "ws_open": 0,
    }
    out = open(os.path.join(outdir, "web.jsonl"), "a", buffering=1)
    tasks = {"dash": [], "ws": []}
    ctl = {}
    paths = [
        "/dashboard",
        "/devices",
        "/alerts",
        "/traffic?limit=200",
        "/traffic/summary",
        "/inventory/summary",
        "/habits/summary",
    ]

    async def dash_client(i):
        async with httpx.AsyncClient(base_url=api, headers=hdr, timeout=120) as c:
            await asyncio.sleep(random.random() * 2)
            while True:
                t0 = time.perf_counter()
                # a real dashboard page load fetches /dashboard every refresh plus an occasional other page
                p = "/dashboard" if random.random() < 0.7 else random.choice(paths)
                try:
                    r = await c.get(p)
                    ms = (time.perf_counter() - t0) * 1000
                    (stats["dash"] if p == "/dashboard" else stats["dash_other"]).append(ms)
                    if r.status_code != 200:
                        stats["dash_err"] += 1
                except Exception:
                    stats["dash_err"] += 1
                await asyncio.sleep(float(ctl.get("dash_interval", 5)))

    async def ws_client(i):
        url = api.replace("http", "ws") + f"/ws?token={token}"
        while True:
            try:
                async with websockets.connect(url, max_size=2**24) as ws:
                    stats["ws_connects"] += 1
                    stats["ws_open"] += 1
                    last = time.perf_counter()
                    try:
                        while True:
                            msg = await ws.recv()
                            now = time.perf_counter()
                            stats["ws_gap"].append((now - last) * 1000)
                            last = now
                            stats["ws_snap"].append(len(msg))
                    finally:
                        stats["ws_open"] -= 1
            except Exception:
                stats["ws_drops"] += 1
                await asyncio.sleep(2)

    async def reconcile():
        while True:
            c = read_control(control)
            if c is not None:
                ctl.update(c)
            if ctl.get("stop"):
                os._exit(0)
            for kind, fn, want in (
                ("dash", dash_client, int(ctl.get("dash_clients", 0))),
                ("ws", ws_client, int(ctl.get("ws_clients", 0))),
            ):
                lst = tasks[kind]
                while len(lst) < want:
                    lst.append(asyncio.create_task(fn(len(lst))))
                while len(lst) > want:
                    lst.pop().cancel()
            await asyncio.sleep(1)

    async def writer():
        while True:
            await asyncio.sleep(WINDOW)
            rec = {
                "t": round(time.time(), 1),
                "dash_n": len(stats["dash"]),
                "dash_p50": pct(stats["dash"], 0.5),
                "dash_p95": pct(stats["dash"], 0.95),
                "dash_max": round(max(stats["dash"] + [0]), 1),
                "other_n": len(stats["dash_other"]),
                "other_p95": pct(stats["dash_other"], 0.95),
                "other_max": round(max(stats["dash_other"] + [0]), 1),
                "dash_err": stats["dash_err"],
                "ws_open": stats["ws_open"],
                "ws_msgs": len(stats["ws_gap"]),
                "ws_gap_p50": pct(stats["ws_gap"], 0.5),
                "ws_gap_p95": pct(stats["ws_gap"], 0.95),
                "ws_gap_max": round(max(stats["ws_gap"] + [0]), 1),
                "ws_msg_bytes": (stats["ws_snap"] or [0])[-1],
                "ws_connects": stats["ws_connects"],
                "ws_drops": stats["ws_drops"],
            }
            out.write(json.dumps(rec) + "\n")
            for k in ("dash", "dash_other", "ws_snap", "ws_gap"):
                stats[k] = []
            stats["dash_err"] = 0

    await asyncio.gather(reconcile(), writer())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dns", default="127.0.0.1:15354")
    ap.add_argument("--api", default="http://127.0.0.1:18000")
    ap.add_argument("--control", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--devices", type=int, default=40)
    ap.add_argument("--procs", type=int, default=2)
    ap.add_argument("--seed", type=int, default=int(time.time()) % 1000)
    ap.add_argument("--no-web", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    host, port = a.dns.rsplit(":", 1)
    procs = [
        mp.Process(
            target=dns_main,
            args=(k, a.procs, a.devices, (host, int(port)), a.control, a.outdir, a.seed),
        )
        for k in range(a.procs)
    ]
    if not a.no_web:
        procs.append(mp.Process(target=lambda: asyncio.run(web_main(a.api, a.control, a.outdir))))
    for p in procs:
        p.start()
    for p in procs:
        p.join()
