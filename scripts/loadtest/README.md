# Home Radar load / endurance harness

Drives the **unmodified** appliance (DNS proxy + API + background loops) with a simulated
household and records what happens. Everything stays on `127.0.0.0/8`; no public resolver or
internet host is ever contacted.

| File | Role |
|---|---|
| `fake_upstream.py` | Multi-threaded (SO_REUSEPORT) fake upstream resolver on 127.0.0.1:15353; answers every A/AAAA instantly, TTL 30-600 s per name |
| `gen_data.py` | `blocklist`: N generated blocked domains. `db`: pre-aged household DB (devices, N days of `traffic_logs` with a diurnal curve, alerts) written with the app's real schema |
| `common.py` | Device roster (26 kinds/vendors), Zipf domain popularity, query mix |
| `loadgen.py` | Per-device DNS clients, **each bound to its own 127.0.x.y** (devices are seeded with the same IPs, so `find_device_by_ip` attributes every query), dashboard pollers (`/dashboard` + other pages) and `/ws` holders; driven by `control.json` |
| `sampler.py` | Every 30 s: RSS/VMS/fds/threads/CPU, DB + WAL size, row counts, `/health` + `/dashboard` latency, `database is locked`/ERROR/WARNING counts, DNS cache stats |
| `run_appliance.py` | Starts the real app via uvicorn; replaces `backend.main._run_discovery` with a no-op so ARP/mDNS/SSDP never leave loopback or rewrite seeded device IPs. No application file is modified |
| `stack.py` | `up` / `down` / `ctl` / `upstream stop\|start` / `restart-app` / `mark` for a run directory |
| `scenario.py` | Runs staged load (`name:qps:dash_clients:ws_clients:seconds`) and records stage markers in `stages.csv` |
| `analyze.py` | Per-stage table (qps, loss, p50/p95/p99, CPU, RSS, dashboard/ws latency) |

## Quick start

```bash
python3 -m venv .venv && .venv/bin/pip install -q -r backend/requirements-dev.txt psutil
W=/tmp/hr; mkdir -p $W
.venv/bin/python scripts/loadtest/gen_data.py blocklist --out $W/blocklist.txt --count 800000
.venv/bin/python scripts/loadtest/gen_data.py db --db $W/seed.db --devices 40 --days 33 --per-day 150000   # ~1 min, 825 MB
.venv/bin/python scripts/loadtest/stack.py up $W/run1 --seed $W/seed.db --blocklist $W/blocklist.txt
.venv/bin/python scripts/loadtest/scenario.py $W/run1 busy:8:1:1:600 triple:24:2:2:600
.venv/bin/python scripts/loadtest/analyze.py $W/run1
.venv/bin/python scripts/loadtest/stack.py down $W/run1
```

Output in `RUN/metrics/`: `samples.csv`, `dns_*.jsonl` (5 s windows per generator process),
`web.jsonl`; `RUN/app.log`, `RUN/stages.csv`.

## Caveats

* Client IPs are loopback; `client_is_allowed` accepts loopback, so `HOMERADAR_DNS_ALLOW_PUBLIC_CLIENTS` is not needed.
* The sampler's `/dashboard` and `/health` probes are real load (the Docker `HEALTHCHECK` hits `/health` too). Use `sampler.py --no-probe` for pure-DNS capacity runs.
* The 4-core test VM runs appliance, fake upstream, generator and sampler together; generator saturation is visible as `sent_qps` < `target_qps`.
