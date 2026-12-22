"""Generate the test fixtures: a large blocklist and a pre-aged household database.

  gen_data.py blocklist --out FILE --count 800000
  gen_data.py db --db FILE --devices 40 --days 30 --per-day 150000
The DB seed is written directly with sqlite3 (bulk) using the app's real schema, so the
appliance starts with a realistic steady-state month of history (traffic_logs, alerts, trust_scores).
"""

import argparse
import os
import random
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from common import QueryMix, roster, tracker_domain  # noqa: E402


def write_blocklist(path, count):
    with open(path, "w") as f:
        # first 4000 trackers are the ones the simulator actually queries
        for r in range(1, 4001):
            f.write(tracker_domain(r) + "\n")
        n = 4000
        i = 0
        while n < count:
            f.write(f"ads{i}.bulk{i % 5003}-block.{('com', 'net', 'xyz', 'info')[i % 4]}\n")
            i += 1
            n += 1
    print("blocklist", count, os.path.getsize(path) // 1024, "KiB")


def seed_db(path, ndev, days, per_day):
    from backend.db import models

    os.environ.setdefault("HOMERADAR_DB_PATH", path)
    models.init_db(path)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=OFF")
    now = datetime.now(timezone.utc)
    ids = []
    for d in roster(ndev):
        conn.execute(
            """INSERT OR IGNORE INTO devices (mac, ip, hostname, vendor, device_type, fingerprint_confidence,
               open_ports, services, discovery_sources, fingerprint, trust_score, is_authorized, first_seen, last_seen)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                d["mac"],
                d["ip"],
                d["hostname"],
                d["vendor"],
                d["type"],
                0.8,
                "[]",
                "[]",
                '["arp"]',
                "{}",
                70,
                1 if d["i"] % 7 else 0,
                (now - timedelta(days=days)).isoformat(),
                now.isoformat(),
            ),
        )
        ids.append(
            (
                conn.execute("SELECT id FROM devices WHERE mac=?", (d["mac"],)).fetchone()[0],
                d["weight"],
            )
        )
    tot_w = sum(w for _, w in ids)
    rnd = random.Random(1)
    mixes = [QueryMix(100 + i) for i in range(len(ids))]
    # diurnal curve: low 1-6h, peaks 18-23h
    curve = [
        0.3,
        0.2,
        0.15,
        0.1,
        0.1,
        0.15,
        0.4,
        0.8,
        0.9,
        0.8,
        0.8,
        0.9,
        1.0,
        0.9,
        0.9,
        1.0,
        1.2,
        1.5,
        2.0,
        2.2,
        2.3,
        2.0,
        1.2,
        0.6,
    ]
    csum = sum(curve)
    total = 0
    rows = []
    start = now - timedelta(days=days)
    for day in range(days):
        for hour in range(24):
            n = int(per_day * curve[hour] / csum)
            hour_start = start + timedelta(days=day, hours=hour)
            for _ in range(n):
                x = rnd.random() * tot_w
                acc = 0
                k = (
                    len(ids) - 1
                )  # float rounding can leave acc just short of x: fall back to the last device
                for i, (_did, w) in enumerate(ids):
                    acc += w
                    if acc >= x:
                        k = i
                        break
                did = ids[k][0]
                dom, qt = mixes[k].next()
                blocked = dom.startswith("track")
                ts = (hour_start + timedelta(seconds=rnd.random() * 3600)).isoformat()
                rows.append(
                    (
                        did,
                        dom,
                        70,
                        120,
                        int(blocked),
                        "warning" if blocked else "none",
                        "community blocklist" if blocked else None,
                        qt,
                        ts,
                    )
                )
            if len(rows) >= 200000:
                conn.executemany(
                    """INSERT INTO traffic_logs (device_id, domain, bytes_sent, bytes_received, was_blocked,
                    threat_level, threat_reason, query_type, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                    rows,
                )
                total += len(rows)
                rows = []
                conn.commit()
        print("day", day + 1, "of", days, "rows so far", total + len(rows), flush=True)
    conn.executemany(
        """INSERT INTO traffic_logs (device_id, domain, bytes_sent, bytes_received, was_blocked,
        threat_level, threat_reason, query_type, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
        rows,
    )
    total += len(rows)
    # alerts: one per (device, blocked domain, hour) the way create_alert_once does; ~90% already resolved by age
    arows = []
    for day in range(days):
        for _ in range(per_day // 1500):
            did = rnd.choice(ids)[0]
            ts = (start + timedelta(days=day, seconds=rnd.random() * 86400)).isoformat()
            dom = tracker_domain(rnd.randrange(1, 4000))
            arows.append(
                (did, "warning", f"Blocked DNS request: {dom}", "seeded", int(day < days - 2), ts)
            )
    conn.executemany(
        "INSERT INTO alerts (device_id,severity,title,description,is_resolved,created_at) VALUES (?,?,?,?,?,?)",
        arows,
    )
    conn.commit()
    conn.execute("ANALYZE")
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    print(
        "seeded devices",
        len(ids),
        "traffic_logs",
        total,
        "alerts",
        len(arows),
        "db MiB",
        os.path.getsize(path) // 2**20,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("blocklist")
    b.add_argument("--out", required=True)
    b.add_argument("--count", type=int, default=800000)
    d = sub.add_parser("db")
    d.add_argument("--db", required=True)
    d.add_argument("--devices", type=int, default=40)
    d.add_argument("--days", type=int, default=30)
    d.add_argument("--per-day", type=int, default=150000)
    a = ap.parse_args()
    if a.cmd == "blocklist":
        write_blocklist(a.out, a.count)
    else:
        seed_db(a.db, a.devices, a.days, a.per_day)
