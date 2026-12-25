# Home Radar load/endurance summary (INCOMPLETE: session ended early)

Harness: `scripts/loadtest/`. DB: 33 days x 150k q/day = 4.95M traffic_logs rows (826 MB), 40 devices, 800k-domain blocklist,
local fake upstream, loopback only. 4-core VM shared by app, upstream, generator and sampler.
**Not done:** the 2-3 h endurance (cut to ~35 min, then stopped at ~15 min by request), 10x-burst, upstream-outage and
restart-under-load drills never ran; no leak/growth conclusions can be drawn. Only the capacity and dashboard findings below are measured.

## Capacity (DNS only, trust loop + probes off) - docs/perf/capacity_clean_*.csv
| target qps | loss | p50 | p95 | p99 |
|---|---|---|---|---|
| 50 / 100 | 0 | 2.5 ms | 6 ms | 11-12 ms |
| 200 | 0 | 2.8 | 10 | 17 |
| 250 (refine run) | 0.03% | 4.7 | 56 | 124 |
| 300 | 28% | 3.4 s | 3.9 s | 4.4 s |
| 400+ | 19-100% | seconds | | |
Max sustainable ~200-250 qps (app ~1.2-1.8 cores, GIL bound). After an overload (800-1200 qps for ~2 min) the proxy answered nothing for
~165 s after load dropped to 10 qps (recovery.log): unbounded `ThreadPoolExecutor` queue (proxy.py:160,197) processes stale requests.
py-spy at 300 qps (profile_q300_pyspy_raw.txt): ~60% of samples in per-query sqlite connect + 3 PRAGMAs (db/__init__.py:14-16,32-41),
find_device_by_ip (models.py:259), get_setting x2 (models.py:391), get_device_policy, log_traffic INSERT (models.py:277); a cache miss opens a third connection in `_upstreams` (proxy.py:222).
Raw write path itself is fine (bench_writes.txt: 2.5k per-query inserts/s, 200k/s batched).

## Dashboard / event loop on a month-old DB (E1) - e1_*.csv
* /ws runs sync `dashboard_snapshot()` on the event loop (websocket.py:83). traffic_summary top_domains = 9.2 s (models.py:322-329, planner scans idx_traffic_domain), totals/timeline 0.5-0.6 s because `julianday(created_at)` defeats idx_traffic_created (models.py:319,326,336; also trust_scoring.py, anomaly_detection.py, maintenance.py cleanup).
* Result: with 1 dashboard poller + 1 ws client at only 8 qps, /dashboard 10-30 s (p95 35 s), /health (PRAGMA quick_check, system_routes.py) 12-58 s, zero WebSocket snapshots delivered (ws_open 0, drops climbing), /status times out. At 24 qps with 2+2 clients dashboard p95 87 s. DNS at 8 qps: p50 39 ms, p99 121 ms, worst-window p99 7.5 s (vs 3 ms / 7 ms idle); in the earlier probe run DNS lost 19-21% at 50-200 qps when the trust loop/dashboard probe ran.
* Verified fix on a DB copy: raw ISO cutoff + `CREATE INDEX idx_traffic_created_cover ON traffic_logs(created_at, domain, was_blocked, device_id)` + `GROUP BY +domain`: top_domains 9166 -> 100 ms, totals 511 -> 54, timeline 646 -> 85 ms (index +287 MB at 4.95M rows).
* RSS ~210-240 MB stable over the ~15 min observed; VMS grows with threads; fds 47 stable. Growth over hours untested.

## Fixes (priority order)
1. websocket.py: `await asyncio.to_thread(dashboard_snapshot)` + share one cached snapshot (~5 s) across clients; same for `_trust_loop` (main.py:48, runs audit_all/recalculate_all on the loop; writes under one long transaction) and `/health` quick_check (use `PRAGMA quick_check(1)` rarely or cache).
2. Replace `julianday(created_at) >= julianday('now',?)` with `created_at >= <iso cutoff>` everywhere; add covering index above (drop idx_traffic_created); keep top-domains query on it.
3. DNS hot path: one long-lived connection per worker (thread-local) or in-memory caches (settings, policy, ip->device, TTL 5-30 s); queue traffic_logs/alerts writes to a single writer thread with batched commits (500/commit = 200k inserts/s); avoid `create_alert_once` per blocked query.
4. Bound the DNS work queue (drop/SERVFAIL when queue age > client timeout) to avoid the 165 s death spiral.
5. Retention: traffic_logs at 150k/day = ~25 MB/day incl. indexes (~0.8 GB per 30 days, ~1.1 GB with covering index); consider hourly rollups for the dashboard and batched DELETEs (maintenance.py:109).
