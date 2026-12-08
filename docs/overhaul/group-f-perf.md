# Group F2: performance hardening

Fixes API-03, API-04, API-05, API-06, INT-13, INT-15 (plus REL-01/02, TST-03/07/08 items).

## What changed

- `backend/db/timeutil.py`: `cutoff_iso(days/hours/minutes)` returns the cutoff in exactly the
  format `_now()` writes (`datetime.now(timezone.utc).isoformat()`), so `created_at >= ?` is a
  lexical, index-seekable comparison. Every writer in the codebase stores that format; the schema
  has no `CURRENT_TIMESTAMP` defaults. A legacy `YYYY-MM-DD HH:MM:SS` row would sort marginally
  earlier than an ISO row of the same day (space < `T`); none are produced by this code.
- Predicates only (no scoring logic) converted in models, trust_scoring, anomaly_detection, habits,
  trackers, email_digest and maintenance. `MIN(julianday(...))` first-activity lookups and
  `threat_cache.expires_at` are left unchanged.
- `schema.sql` block `-- Group F: hardening`: `traffic_logs(device_id, created_at)`,
  `alerts(created_at)`, `events(device_id, created_at)`. `init_db` runs
  `CREATE INDEX IF NOT EXISTS`, so existing DBs get them on upgrade.
- Covering `idx_traffic_created_cover(created_at, domain, was_blocked, device_id, bytes_sent,
  bytes_received, block_category)` is created in `models.init_db` after the column upgrades,
  because older databases gain `block_category` there. It has a one-time build cost on big DBs
  and adds write/disk cost per traffic row.
- `traffic_summary`: one pass (`GROUP BY bucket, +domain, block_category`; unary plus keeps the
  planner off `idx_traffic_domain`), folded in Python. The same pass yields group A's
  threats/trackers/other split; the older fields are unchanged.
- WebSocket: one shared snapshot task (3 s, only while clients are connected, in a worker thread),
  broadcast to single-slot per-client queues; token checks via `to_thread`; cap of 50 sockets
  (close 1013). A client message still forces an immediate fresh snapshot. Message shape unchanged.
- `main.py`: trust and maintenance passes run in `asyncio.to_thread` with `get_conn` opened in the
  thread; `loop_status` dict records `last_run`/`last_error`. `recalculate_all` and `audit_all`
  commit per device (short write transactions). `audit_device` resolves only findings that vanished.
- `cleanup_database`: batched deletes (5000 rows, commit per batch, 10 ms pause), sargable cutoff,
  then `wal_checkpoint(TRUNCATE)` and `incremental_vacuum` (only when auto_vacuum=INCREMENTAL, which
  is set for brand-new DBs only; existing DBs are never VACUUMed).

## Benchmark (synthetic 1,000,000-row traffic_logs, 20 devices, 40 days, best of 3)

| Operation | Before | After |
|---|---|---|
| traffic_summary 24 h | 1473 ms | 46 ms |
| traffic_summary 7 d | 1937 ms | 356 ms |
| device_bandwidth_timeseries (24 h) | 30.2 ms | 2.7 ms |
| list_traffic (one device, limit 200) | 29.7 ms | 0.7 ms |
| cleanup delete (250k rows, 30 d retention) | 4067 ms, one write lock | ~20.9 s total in 51 batches (about 0.4 s lock each) |

The cleanup total is longer because six indexes are now maintained per deleted row and the
batches pause, but no single write lock exceeds roughly 0.4 s, so DNS logging is not stalled
for seconds. The load-test session measured top_domains at 9.2 s on a 4.95M-row DB before the
covering index and `+domain`.

## Tests

`tests/test_group_f_perf.py`: query plans, index upgrade path, summary values, batched delete,
auto_vacuum, event loop not blocked, shared snapshot, cap, `/health` under a slow trust pass,
loop scheduling after failure, per-device commits, 200k-row scale test, fan-out/backpressure.
No existing tests were changed.
