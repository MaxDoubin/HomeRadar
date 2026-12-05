# Audit: Reliability under real-world conditions and test-suite quality

I ran my own instance (ports 8800-8808, fake upstream resolver, 1.2M-row traffic DB) and reproduced six real-world failure modes. Healthy-path numbers are fine. On an idle upstream the proxy sustained about 550 qps (400-700 across mixes) with p50 3-50 ms, RSS grew about 112 to 173 MB over about 50k queries with no leak signature, and shutdown took 1.8 s. The weak points are blocking and queuing behaviour:

- **Event loop:** trust, maintenance and WebSocket work runs synchronously on the asyncio event loop. On a month-old DB this freezes the whole API for seconds, and /health reached 28.8 s with 4 dashboards open.
- **DNS under failure:** a dead upstream or a locked DB stalls even blocked or cached answers behind an unbounded 32-worker queue. After a 3,000-query burst, a blocked-domain query got no answer within 120 s.
- **Data growth:** nothing bounds alert growth, and non-sargable `julianday()` filters force full scans of traffic_logs.
- **Self-healing and observability:** the DNS listener, blocklist loop and backup have no retry or atomicity, and /health stays "healthy" when writes are failing.

The 421 backend tests (93% line coverage) and 94 frontend tests pass and are fast (about 21 s). They are mostly mocked unit and integration tests. The gaps are the same failure paths (listener, TCP DNS, loop retry, DB contention), a test DB connection that differs from production, no browser E2E, no frontend or iOS test execution in CI, and no coverage gate.

## REL-01 — Trust, maintenance and WebSocket DB work run synchronously on the event loop, freezing the API on a realistic DB

- **Kind:** reliability · **Severity:** high · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/main.py` line 48 (line numbers refer to main@f79f4ce)

**Problem.** _trust_loop calls audit_all and recalculate_all directly inside an async def (no asyncio.to_thread). _maintenance_loop calls cleanup_database the same way, and the WebSocket handler calls dashboard_snapshot() and _token_is_valid() synchronously. Every one of these is blocking sqlite3 work on the single event-loop thread. recalculate_all took about 8.5 s in one write transaction on a 1.2M-row traffic_logs (one month at about 40k queries/day, 25 devices). While it runs, every HTTP request and WebSocket frame stalls, and so do the dashboard, phone apps and the Docker HEALTHCHECK (5 s timeout, 3 retries). If the DB is write-locked, the busy_timeout (30 s) is spent on the event-loop thread.

**Evidence.** Own instance on a copy of a 1.2M-row DB, TRUST_SCORE_INTERVAL=15: /health spiked to 3.2 s every trust pass (idle baseline 0.36 s). With 4 WebSocket clients attached, /health max latency was 28.76 s (p50 0.4 s) and each client got a snapshot only about every 8 s instead of every 3 s. Separately, holding BEGIN IMMEDIATE for about 20 s made GET /status take 22.3 s, because the trust loop's write busy-waited on the loop thread. Scripts: (scratch tool) and the inline websocket probe.

**Suggested fix.** Wrap the _trust_loop body, cleanup_database and dashboard_snapshot in asyncio.to_thread(...), or make the WebSocket and trust code sync-in-threadpool. Compute the snapshot once per tick and fan it out to all clients instead of once per client. Run recalculate_all per device in short transactions rather than one long write lock. Add a test that /health responds within 1 s while a slow trust pass runs.

**Verifier.** main.py _trust_loop (lines 47-55) and _maintenance_loop call audit_all, recalculate_all and cleanup_database directly in async defs. Only discovery, blocklist update and backup_if_due use asyncio.to_thread. get_conn in backend/db sets busy_timeout 30 s, so a write lock stalls the event loop. The blocking is real. I did not re-run the timing numbers.

**Implementation notes.** Wrap the _trust_loop body and cleanup_database in asyncio.to_thread. In the WebSocket handler, call dashboard_snapshot and _token_is_valid via to_thread, and compute one snapshot per tick for all clients. Existing tests that monkeypatch these loops may need adjusting.

## REL-02 — Non-sargable julianday(created_at) filters force full scans of traffic_logs; dashboard takes 2-4 s at one month of history

- **Kind:** performance · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/db/models.py` line 317 (line numbers refer to main@f79f4ce)

**Problem.** Every windowed query (traffic_summary, trust scoring variance and blocked queries, privacy report, habits, create_alert_once, cleanup_database) filters with julianday(created_at) >= julianday('now', ?), which cannot use idx_traffic_created, so each does a full table scan. traffic_logs is 30-day retention with about 215 bytes per row (5 indexes), so a household reaches 1M+ rows. 16 julianday call sites exist across backend/. The cost shows up in /dashboard, /traffic/summary, the WebSocket snapshot and the trust pass.

**Evidence.** On the 1.2M-row DB: GET /dashboard 3.97 s, /traffic/summary?hours=24 2.16 s, hours=720 3.0 s. Timed in-process: traffic_summary(24h) 2.4 s, privacy_report 1.0 s, habits.summary 1.2 s, dashboard_snapshot 2.3 s. EXPLAIN QUERY PLAN shows SCAN traffic_logs. Replacing the predicate with created_at >= strftime('%Y-%m-%dT%H:%M:%S','now','-24 hours') gives SEARCH USING INDEX idx_traffic_created and ran 0.145 s to 0.025 s (about 6x faster, identical result 39835 rows).

**Suggested fix.** Compare created_at lexicographically against a precomputed ISO cutoff (cutoff = (datetime.now(timezone.utc)-timedelta(hours=h)).isoformat()). Timestamps are all written by _now() in one format. Add a composite index (device_id, created_at) for the per-device trust/habit queries. Consider hourly rollup tables for the timeline and top-domains so dashboard cost no longer scales with raw rows.

**Verifier.** julianday(created_at) >= julianday('now', ?) appears at 21 sites in backend (models.py create_alert_once at line 215 is one). Wrapping the column in a function prevents use of idx_traffic_created, so these are full scans. Created_at is written in one ISO format, so a lexicographic cutoff is a valid replacement. I checked the code, not the timings.

**Implementation notes.** Make sure the cutoff string format matches how _now() writes created_at, including the T separator and timezone suffix. Otherwise rows at the boundary compare wrongly. Also convert the expires_at and alert retention deletes. Add a composite (device_id, created_at) index in schema.sql.

## REL-03 — Unbounded 32-worker queue: a dead or slow upstream makes blocked, cached and bedtime answers stall for minutes

- **Kind:** reliability · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/dns/proxy.py` line 160 (line numbers refer to main@f79f4ce)

**Problem.** All UDP and TCP work goes through one ThreadPoolExecutor(max_workers=32) whose submit queue is unbounded. A cache miss with an unreachable upstream holds a worker for DNS_TIMEOUT (3 s) per upstream. Once 32 are hung, every other query waits in the queue, including ones that need no upstream: blocklisted domains, cache hits, household-blocked devices and bedtime policy. Clients retry every 1-2 s, so the backlog grows faster than it drains, and old queued packets are answered long after the client gave up. Failure to resolve is expected on ISP outages, but local protection and cached answers should survive it.

**Evidence.** Upstream set to 'drop' (fake upstream on 8808). 40 concurrent unique-name clients: only 9 qps answered, all SERVFAIL after about 3-6 s. While that ran, a blocklisted name (ads.doubleclick.net) answered in 2.2 s and a warm cached name took 3.0 s. A burst of 3,000 unique queries (0.4 s of sending) created a backlog of about 3000*3s/32 = about 280 s; a blocked-domain query sent right after got no reply within 120 s. Memory stayed flat (173 MB) because queued payloads are small.

**Suggested fix.** Resolve blocklist, policy, custom-record and cache hits inline in the listener thread or a fast lane, and send only genuine upstream misses to a bounded pool. Drop queued requests older than about DNS_TIMEOUT. Cap queue depth and answer SERVFAIL immediately when full. Query upstreams in parallel or with a short per-upstream timeout (about 1 s) and add serve-stale for expired cache entries when all upstreams fail. Pass the DNS_TIMEOUT pool size through config.

**Verifier.** proxy.py line 160 uses ThreadPoolExecutor(max_workers=32), and the UDP loop submits every packet to it with no bound. _handle runs _process in the pool. Blocklisted, cached and policy answers all go through the same queue as upstream misses, so slow upstreams starve them. The tool shows no cap or age check on queued work.

**Implementation notes.** A fast lane has to handle policy and blocklist decisions before any DB logging (see REL-04). Dropping stale packets needs a timestamp captured at recv time. Note that _resolve's inflight dedupe also waits up to DNS_TIMEOUT times the number of upstreams.

## REL-04 — DNS answers are not sent until the traffic-log write commits, so a locked DB delays every answer up to 30 s

- **Kind:** reliability · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/dns/proxy.py` line 393 (line numbers refer to main@f79f4ce)

**Problem.** _process computes the policy-correct response, then performs log_traffic and create_alert_once inside get_conn() BEFORE returning it to _handle. busy_timeout is 30 s. Any writer holding the lock (the trust pass at about 8 s on big DBs, a backup, a long cleanup_database delete, or a client script) delays every DNS reply, including blocked and cached ones. Real clients time out after 2-5 s, so DNS looks down. The code comment says observability must never reverse a policy decision, but it can still destroy availability. The same call opens up to three new SQLite connections per query (_upstreams, device lookup, logging), which also caps throughput at about 550 qps.

**Evidence.** Held BEGIN IMMEDIATE on the DB for about 20 s while sending three queries (cached, blocked, new): all three took 30.1 s to answer (cached and new returned NOERROR, blocked returned NXDOMAIN), i.e. exactly the busy_timeout. Throughput measurements: household mix 255 qps at 1 client, 580 qps at 8, 550 qps at 32 (p99 667 ms); popular (cached) mix only 704 qps.

**Suggested fix.** Send the response first, then enqueue the log record onto a bounded in-memory queue drained by one writer thread that batches inserts (executemany, one commit per N rows or 1 s). Use a short busy_timeout (e.g. 250 ms) on the DNS path and drop-with-counter on failure. Cache the device/policy/settings lookups for a few seconds instead of a connection per query.

**Verifier.** In _process, log_traffic and create_alert_once run inside get_conn() before the response is returned to _handle. get_conn sets busy_timeout to 30 s, so a write lock delays every reply. The surrounding except only catches the eventual failure. A connection is also opened per query for _upstreams, device and policy lookup, and logging.

**Implementation notes.** Using a short busy_timeout on the DNS path needs a separate connection helper, since get_conn hardcodes 30 s. A batching writer thread must flush on shutdown. Tests that assert log rows exist right after _process will need to flush the queue.

## REL-05 — Unresolved alerts grow without bound and are loaded in full by /alerts, /status and every WebSocket tick

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/api/routes.py` line 335 (line numbers refer to main@f79f4ce)

**Problem.** Blocked-DNS alerts are deduplicated by title, which includes the full domain, so each distinct blocked subdomain creates a new alert. Random-subdomain trackers and DGA-like traffic therefore create thousands of alerts. cleanup_database only deletes RESOLVED alerts older than 180 days, so unresolved ones live forever. list_alerts(unresolved_only=True) fetches all rows with no LIMIT. The WebSocket snapshot calls it every 3 s per client and then slices to 25, and GET /alerts returns everything. /status runs it just to count rows.

**Evidence.** After about 35k load-test queries (4.5k random doubleclick.net subdomains), the alerts table had 6,132 rows. GET /alerts returned 1.44 MB in 92 ms, and /status reported open_alert_count 6133 and security_score 5. Alerts are also the biggest unbounded table, with no cap on size or age.

**Suggested fix.** Group blocked-DNS alerts by registrable domain or tracker company (one alert per device+company per window). Use SELECT COUNT(*) for counts and LIMIT/offset pagination for lists. Auto-resolve or expire info/warning alerts after N days. Add a hard row cap in cleanup_database.

**Verifier.** create_alert_once dedupes on (device_id, title) and the blocked-DNS title contains the domain, so each distinct subdomain creates a new alert. list_alerts(unresolved_only=True) has no LIMIT, and cleanup only deletes resolved alerts (maintenance.py line 115). Unresolved alerts therefore grow without bound.

**Implementation notes.** Group by registrable domain or tracker company. Add COUNT(*) queries for /status and the WebSocket snapshot, and paginate /alerts. Keep the API response shape the frontend and mobile apps expect.

## REL-06 — /health reports 'healthy' and database 'ok' while the DB cannot be written; failures are only logged (837 warnings in 20 s)

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/maintenance.py` line 141 (line numbers refer to main@f79f4ce)

**Problem.** health_report only runs PRAGMA quick_check (a read) and checks free bytes. When writes fail (disk full, quota, read-only remount, EFBIG), DNS keeps answering (good) but traffic logging, alerts, trust history and device updates silently stop. /health still says healthy and the dashboard just shows no data. Each failed DNS log write also emits a full traceback (logger.warning(..., exc_info=True)), about 40 per second here, which floods journald/SD cards. quick_check on every /health call is also O(DB size): 0.36 s on a 214 MB DB, polled every 30 s by Docker and by anything watching /health.

**Evidence.** Instance run under ulimit -f 9500 (kB): DB capped at 9.7 MB, 837 'Could not record DNS request' warnings with 'disk I/O error' tracebacks in 20 s, while GET /health still returned status healthy, database ok, no warnings. A corrupted DB file similarly returned a multi-KB multi-line quick_check dump in the database field.

**Suggested fix.** Track a write-health flag (last successful commit time, consecutive write failures) set by the DNS logger, discovery and maintenance, and degrade /health when writes fail for more than N seconds. Run a cheap write probe (PRAGMA user_version write or a heartbeat row). Cache quick_check and run it hourly in maintenance only; truncate the message to the first line. Rate-limit the repeated warning and drop the traceback. Surface a visible dashboard banner (not just logs).

**Verifier.** health_report runs only PRAGMA quick_check, a disk-free check and a blocklist-file check. It has no write-health signal. The DNS logging failure path uses logger.warning(..., exc_info=True) on every query. quick_check also runs on every /health call. The blocklist-missing warning does exist, which the finding does not claim otherwise.

**Implementation notes.** Truncate the quick_check output to its first line. Rate-limit the log warnings. Keep /health cheap, because Docker polls it.

## REL-07 — Blocklist update runs once at boot and on failure waits 24 h; with auto-update off (Debian example env) 'Loading blocklists…' never clears

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/main.py` line 59 (line numbers refer to main@f79f4ce)

**Problem.** _blocklist_loop does one update at startup, then sleeps BLOCKLIST_UPDATE_HOURS*3600 whatever the outcome. blocklists.update() catches per-source errors and returns them without raising, so a boot-time failure (Wi-Fi/ethernet not up yet, DNS itself not ready, which is very common for an appliance that is the household's DNS) leaves the box with no blocklist for a day. deploy/homeradar.env.example sets HOMERADAR_BLOCKLIST_AUTO_UPDATE=false and the loop does nothing in that case, so the sidebar shows 'Loading blocklists…' forever (this is the lead's observation: App.jsx:884 shows that text whenever blocklistCount is 0). Docker, the Dockerfile and the desktop app set it to true.

**Evidence.** Code read (main.py:59-68, blocklists.py:176-210, deploy/homeradar.env.example:19, frontend/src/App.jsx:884). Test coverage: test_main.py only asserts that an exception is logged, not that failure is retried. With BLOCKLIST_AUTO_UPDATE unset the loop body is never entered.

**Suggested fix.** Retry with exponential backoff (1 min, 5 min, 30 min, then the normal interval) until at least one source succeeds, and add a manual 'Update now' endpoint/button. Default auto-update to true for appliance installs (or ship a bundled starter list). In the UI distinguish 'not downloaded', 'downloading' and 'failed: <friendly error>' using blocklist_metadata.

**Verifier.** config.py defaults BLOCKLIST_AUTO_UPDATE to false, and deploy/homeradar.env.example line 19 also sets it false. _blocklist_loop does nothing when it is false, and after one attempt it sleeps for hours whatever the outcome. App.jsx line 884 shows 'Loading blocklists…' whenever the count is 0. The permanent text for non-auto installs and the 24 h wait after a failed boot-time update are both real.

**Implementation notes.** The Dockerfile is not at the repo root, so check docker/ or deploy/ for where auto-update is set to true. Changing the default will break tests that assume false. The UI needs a distinct state for not downloaded versus failed.

## REL-08 — DNS listener bind failure or listener error is permanent for the life of the process (no retry/rebind)

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/dns/proxy.py` line 172 (line numbers refer to main@f79f4ce)

**Problem.** serve_forever and _serve_tcp bind once; on OSError they record self.failure and return. A UDP recv error breaks the loop with no restart. Typical real causes are the systemd-resolved stub or dnsmasq holding port 53 at boot, or DNS_HOST set to a LAN IP that DHCP has not assigned yet. /health shows 'degraded' with the reason, but the DNS service never self-heals; the household has no DNS filtering until someone restarts the service. The whole app (dashboard, discovery) keeps running, so supervisors do not restart it.

**Evidence.** Held UDP 127.0.0.1:8806 and started DNSProxy there: failure set, thread dead after 1 s. After freeing the port and waiting 3 s the thread was still dead and failure still set.

**Suggested fix.** Wrap serve_forever in a supervisor loop that retries the bind with backoff (5 s, 10 s, 30 s, then every 60 s), clears failure on success and restarts after unexpected OSError. Optionally detect a changed interface address and rebind.

**Verifier.** serve_forever binds once. On OSError it sets self.failure and returns. A UDP recv OSError breaks the loop. Nothing restarts it, and the app keeps running so no supervisor restarts it. The tool shows no retry logic.

**Implementation notes.** Clear self.failure on a successful rebind. Also supervise the TCP thread, which has the same single-bind behaviour. Make sure stop() still terminates the supervisor loop.

## REL-09 — Upstream failover is weak: SERVFAIL/REFUSED counts as success, upstreams are tried serially, and every failure logs a full traceback

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/dns/proxy.py` line 266 (line numbers refer to main@f79f4ce)

**Problem.** _forward returns the first response received and records it as a success regardless of rcode, so an upstream that answers SERVFAIL or REFUSED (broken ISP resolver, DNSSEC failure, rate-limited) is never failed over to the second configured upstream. For dead (silent) upstreams it waits the full 3 s per upstream sequentially, so two dead upstreams cost 6 s per query, after the client has already timed out. Responses are not checked against the request id or question. Each resolution failure logs a 12-line traceback (about 168 in a short test).

**Evidence.** Code read (proxy.py:266-286, 395). With the fake upstream in 'drop' mode, client-visible latency for a miss was about 3 s (single upstream) and the log held 168 warnings with tracebacks after about 250 failed queries.

**Suggested fix.** Treat SERVFAIL/REFUSED as upstream failure (try next, return the best response if all fail). Use 1-1.5 s per-upstream timeouts, or race the top two upstreams. Validate txid and question and ignore mismatched datagrams. Log one line per failure with exponential-backoff suppression and keep the traceback at debug.

**Verifier.** _forward returns the first datagram received and records it as success, whatever the rcode. It tries upstreams one after another with DNS_TIMEOUT (3 s) each. It does not check txid or question on the response. _process logs the resolution failure with exc_info=True.

**Implementation notes.** Keep the SERVFAIL response as a fallback if every upstream fails. Check the txid against the request when adding validation. TCP fallback via _forward_tcp needs the same checks.

## REL-10 — Backups are written directly to their final name; a crash leaves a listed partial/secret-bearing file, and the clock-jump case suppresses backups

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/maintenance.py` line 19 (line numbers refer to main@f79f4ce)

**Problem.** create_backup writes to homeradar-<ts>.db in BACKUP_DIR and then, in the same file, deletes the secret settings rows and runs quick_check; only on exception does it unlink. On SIGKILL or power loss mid-backup, the partial file keeps a valid name, so list_backups lists it as the newest, backup_if_due sees an mtime under 24 h and skips making a good backup, and prune_backups counts it toward retention (eventually evicting good ones). A leftover -journal file next to it is not cleaned up, and rolling that hot journal back would restore the unscrubbed pairing token into the file. Separately, backup_if_due compares file mtime to now: on a Pi with no RTC (clock set from NTP after boot, sometimes backwards) a future-dated newest backup suppresses new backups, and future-named backups sort newest and survive pruning. There is also no restore path at all (no endpoint, CLI or test), so a corrupt DB has no recovery route.

**Evidence.** Killed a child process 0.25 s into backup_if_due of a 214 MB DB: left homeradar-...Z.db (214614016 bytes) plus homeradar-...Z.db-journal (1024 bytes); list_backups returned it as the newest valid backup, and a second backup_if_due returned None. Corrupted a copy of the DB: app started, /health returned 'degraded' with a multi-line quick_check text, and every loop logged 'database disk image is malformed' every cycle with no fallback to the newest backup. Code read for the clock case.

**Suggested fix.** Back up to a hidden temp name in the same directory (e.g. .homeradar-<ts>.db.tmp), scrub secrets and verify, fsync, then os.replace to the final name. Sweep stale temp and -journal files at start. Verify the newest backup opens and passes quick_check in list_backups and backup_if_due. Use the timestamp in the file name or monotonic bookkeeping rather than mtime, and ignore backups dated in the future. Add a documented restore: quarantine the corrupt DB, restore the newest verified backup, and tell the user in the UI.

**Verifier.** create_backup writes directly to the final homeradar-<ts>.db name and only unlinks on exception. list_backups filters by name pattern only and orders by name. backup_if_due uses the mtime of the newest listed backup to decide whether a backup is due. A crash mid-backup would leave a partial file that suppresses new backups. No restore path exists in backend. The clock-skew point follows from reading backup_if_due.

**Implementation notes.** Write to a temp name that the _BACKUP_NAME regex does not match, then os.replace. Sweep stale temp and -journal files at startup. prune_backups and tests that glob homeradar-*.db need to keep working.

## REL-11 — Schema migration is ad-hoc ALTER TABLE for two tables with no version table, no pre-migration backup and no downgrade guard

- **Kind:** reliability · **Severity:** low · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/db/models.py` line 24 (line numbers refer to main@f79f4ce)

**Problem.** init_db runs the whole schema.sql then adds known missing columns on devices and traffic_logs by name. Any future column on another table (alerts, exposure_findings, device_policies, blocklist_metadata) or a data migration has nowhere to live, and a failed half-migration has no backup to fall back on. All four historical schemas I tried upgrade correctly today, so this is a future-proofing risk rather than a current bug.

**Evidence.** Built DBs from the schema.sql at commits b1789ac, 06409a8, cffe3dd and 4bdbad1 with a device and a traffic row each: init_db plus list_devices, traffic_summary and recalculate_all succeeded for all four. tests/test_db_models.py has one legacy-DB test only.

**Suggested fix.** Adopt PRAGMA user_version with ordered migration functions, take a verified backup before applying any migration, refuse to open a DB newer than the code, and add a parametrised test that upgrades each historical schema fixture to the head.

**Verifier.** models.init_db adds missing columns by name for devices and traffic_logs only. A grep for user_version across backend finds nothing, so there is no version table, no pre-migration backup and no downgrade guard. The finding itself calls this a future-proofing risk, so low severity is right.

**Implementation notes.** Introduce PRAGMA user_version with ordered migrations, and keep the existing ALTER TABLE paths as migration 1. Take the backup before applying a migration, not after.

## TST-01 — Integration tests use a different SQLite connection than production (no busy_timeout, no WAL, no FK, no rollback)

- **Kind:** test-gap · **Severity:** high · **Verification:** not verified (feature/UX/docs/test item) · **Effort:** medium
- **Where:** `tests/conftest.py` line 29 (line numbers refer to main@f79f4ce)

**Problem.** patched_db replaces get_conn in seven hand-listed modules with functools.partial(models.get_conn, db_path), which is the bare sqlite3.connect without busy_timeout=30000, WAL, foreign_keys=ON, synchronous=NORMAL or rollback-on-exception. Only tests/test_db_connection.py checks the production pragmas, in isolation. So API, DNS, WebSocket and loop tests never run with the real concurrency settings, and the lock-contention and FK behaviour that REL-01 and REL-04 expose cannot be caught. The module list is also manual: a new module that imports get_conn but is not in the list silently hits the real DB path (the repo has data/homeradar.db checked out).

**Evidence.** conftest.py lines 29-46; test_db_connection.py is the only user of backend.db.get_conn; coverage shows models.py/proxy.py error paths at 82-94% but zero tests hold a write lock while exercising DNS or the API.

**Suggested fix.** Make patched_db point config.DB_PATH at a temp file and call the real backend.db.get_conn/init_db (patch the default-arg binding by passing db_path or re-importing). Add an autouse guard that fails any test that opens the real data/homeradar.db. Add tests/test_db_contention.py: hold BEGIN IMMEDIATE in another connection and assert DNS replies still arrive within about 1 s (xfail until REL-04 is fixed) and /health stays responsive.

## TST-02 — Riskiest untested paths: DNS TCP server, listener failure/restart, inflight waiters, pool exhaustion

- **Kind:** test-gap · **Severity:** high · **Verification:** not verified (feature/UX/docs/test item) · **Effort:** medium
- **Where:** `backend/dns/proxy.py` line 444 (line numbers refer to main@f79f4ce)

**Problem.** Coverage (421 tests, 93% overall) leaves proxy.py at 82% with the DNS security boundary's operational paths uncovered: lines 179-197 (serve_forever loop and OSError exit), 200-207 (stop/shutdown), 261-264 (TCP fallback after truncated upstream reply), 282 (inflight waiter timeout), 325, 390, 399, 440-441 and 444-478 (the whole TCP accept/handle loop, including oversize/zero-length frames and slow clients). No test checks behaviour when the upstream is silent, when the pool is saturated, or when concurrent clients share one worker pool. The existing single-flight test uses time.sleep(0.15)/(0.03) ordering, which can flake on a loaded CI runner.

**Evidence.** Coverage report audit/reliability/cov.txt (term-missing for backend/dns/proxy.py). The functional gaps were confirmed live by REL-03, REL-04 and REL-08.

**Suggested fix.** Add tests/test_dns_proxy_network.py using a real loopback listener and a controllable fake upstream (like (scratch tool)): (1) TCP query round-trip, truncated-UDP-to-TCP retry, zero/oversize length frame; (2) silent upstream returns SERVFAIL within DNS_TIMEOUT*n and blocked/cached queries still answer under 100 ms with 40 hung misses; (3) bind failure then retry once the port is free; (4) SERVFAIL from upstream 1 fails over to upstream 2. Replace sleep-ordering in the single-flight test with threading.Barrier/Event hooks.

## TST-03 — Background-loop tests only assert 'exception is logged'; they patch asyncio.sleep globally and never test retry, scheduling or concurrency

- **Kind:** test-gap · **Severity:** medium · **Verification:** not verified (feature/UX/docs/test item) · **Effort:** small
- **Where:** `tests/test_main.py` line 133 (line numbers refer to main@f79f4ce)

**Problem.** The four loop tests monkeypatch asyncio.sleep to raise CancelledError and check a log line. That asserts implementation details (the loop calls asyncio.sleep once, after the try/except) and would pass with REL-01 (blocking the event loop), REL-07 (24 h retry) and REL-05 untouched. Lines main.py 44-45, 53, 64-65, 76, 93, 105-108 and 234-239 are still reported as not covered, including first-run pairing branches and maintenance failure.

**Evidence.** tests/test_main.py:133-175; coverage output for backend/main.py (92%).

**Suggested fix.** Test behaviour instead: (a) run the loops under a fake clock with a very small interval and assert the second iteration runs after a failure and that a blocklist failure retries sooner than 24 h; (b) run recalculate_all in a slow stub and assert a concurrent request to /health still returns within a bound; (c) assert shutdown cancels loops within 2 s with a loop mid-scan.

## TST-04 — No browser end-to-end test; every UI test mocks fetch, so API/UI contract drift, WebSocket merging and mobile layout are untested

- **Kind:** test-gap · **Severity:** high · **Verification:** not verified (feature/UX/docs/test item) · **Effort:** large
- **Where:** `frontend/src/App.test.jsx` line 1 (line numbers refer to main@f79f4ce)

**Problem.** All 94 frontend tests are jsdom with mocked fetch and WebSocket. Nothing boots the real backend and the built dashboard, so schema drift between /devices, /dashboard, the WebSocket snapshot and the UI is not caught. Examples that matter: the status fields that the WebSocket snapshot must carry, the trust-score list value versus the live factors, the 'Loading blocklists…' state, and the long-name truncation on a 390 px viewport. The 910-line App.jsx is covered only through one 1,059-line test file. Playwright is already usable on the machine.

**Evidence.** find frontend -name '*.test.*' shows 4 files, none driving a real server; .github/workflows/*.yml has no Playwright/E2E job; frontend has no coverage provider installed (no @vitest/coverage-v8), so frontend coverage is unmeasured.

**Suggested fix.** Add e2e/ with Playwright that starts uvicorn in HOMERADAR_DEMO_MODE with a temp DB and runs: first-run pairing/setup wizard; Overview shows grade and counts and updates after POST /demo/simulate-attack via WebSocket; Devices list score equals the drawer's /trust score and the factors sum correctly; block a device then DNS query to it returns NXDOMAIN; offline banner after killing the server then reconnect; run at 1280x800 and 390x844 and assert no horizontal overflow or clipped names; axe-core accessibility scan. Run in CI on one browser. Also add @vitest/coverage-v8 and a threshold.

## TST-05 — CI gates are weaker than they look: no coverage floor, iOS tests never run, Docker smoke only checks /health, static checks on a different workflow

- **Kind:** test-gap · **Severity:** medium · **Verification:** not verified (feature/UX/docs/test item) · **Effort:** medium
- **Where:** `.github/workflows/tests.yml` line 58 (line numbers refer to main@f79f4ce)

**Problem.** tests.yml runs pytest without --cov or --cov-fail-under (coverage is only reported in deep-audit.yml, with no threshold), so coverage can fall silently. The iOS job runs build-for-testing only, so the four Swift test files are compiled but never executed. The Docker job only waits for /health, so a broken DNS port, missing blocklist or unwritable data volume still passes. Backend tests run on Python 3.11/3.12 while the local venv used for this audit is 3.13. There is no test for the Debian/ISO/kiosk deploy paths or for upgrade-from-previous-release.

**Evidence.** tests.yml jobs backend (no --cov), ios (xcodebuild ... build-for-testing), docker (curl /health only); pyproject.toml has no coverage config; frontend job has no coverage step.

**Suggested fix.** Add --cov-fail-under=90 (current is 93%) and a per-file floor for backend/dns/proxy.py and security.py. Change the iOS step to xcodebuild test. Extend the Docker smoke test to send a DNS query to the container, hit /dashboard and /ws, restart the container and check data persisted, and run it read-only as it already does. Add Python 3.13 to the matrix and a nightly job that runs the E2E suite and the soak test below.

## TST-06 — Trust and grade math is barely tested: 5 trust tests with threshold-style asserts, none for score/factor consistency or list-vs-detail parity

- **Kind:** test-gap · **Severity:** medium · **Verification:** not verified (feature/UX/docs/test item) · **Effort:** small
- **Where:** `tests/test_trust_scoring.py` line 52 (line numbers refer to main@f79f4ce)

**Problem.** The suite has 5 tests for trust_scoring (score_device, recalculate_all, household_score) and they assert inequalities such as score < 50 and household <= device. Nothing asserts that 50 + sum(factors) equals the returned score, that clamping at 0/100 behaves, that /devices stored scores equal /devices/{id}/trust, or that a newly discovered device gets a computed score. This is the cause of the lead's observation: /devices serves the stored trust_score (default 50) that is only refreshed every TRUST_SCORE_INTERVAL (300 s) by _trust_loop and never at discovery time, while /devices/{id}/trust recomputes live from factors (+8 +7 +5 +15 +10 = 95), so the two disagree for up to 5 minutes after a device appears. The demo instance now shows 67/95/40 once the loop has run.

**Evidence.** routes.py:285-296 (live score_device) versus stored devices.trust_score set only by recalculate_all/set_trust_score; models.py:359-374; tests/test_trust_scoring.py has 5 test functions; coverage misses trust_scoring.py lines 34, 65, 90.

**Suggested fix.** Add property-style tests: for random device/alert/traffic states assert score == clamp(50+sum(factors)) and reasons mirror factors; assert list_devices score equals the live trust endpoint right after a scan (and make scan_runner call recalculate for new/changed devices); boundary tests at variance 150/151, block penalty caps (25/35/20/25) and household_score with alert penalty cap 35. Make the UI show a 'Calculating…' state when no trust_scores row exists instead of a red 50.

## TST-07 — No soak, load or scale tests; windowed-query performance and growth are unguarded

- **Kind:** test-gap · **Severity:** medium · **Verification:** not verified (feature/UX/docs/test item) · **Effort:** medium
- **Where:** `tests/test_api_routes.py` line 1 (line numbers refer to main@f79f4ce)

**Problem.** The suite runs on tiny fixtures (the whole backend suite takes about 21 s with the slowest test at about 0.1 s), so nothing would have caught REL-02's 2-4 s dashboard on a month of data, the unbounded alert growth in REL-05, or per-10k-query DB growth (about 2.1 MB per 10k queries, about 215 B per row; roughly 260 MB/month at 40k queries/day, more than 1 GB at 200k/day). cleanup_database is tested for correctness only.

**Evidence.** pytest --durations output (cov.txt) shows nothing above 0.1 s; (scratch tool) and timeops.py reproduce the slow paths in seconds.

**Suggested fix.** Add a marked slow test (pytest -m slow, nightly) that builds a 300k-row DB with mkbig-style generation and asserts traffic_summary/dashboard_snapshot/recalculate_all stay under budgets (e.g. 250 ms/500 ms/2 s), that EXPLAIN QUERY PLAN for the windowed queries uses idx_traffic_created, and a DNS soak that sends 20k queries via loadgen and asserts RSS growth under about 30 MB, WAL under 20 MB and alerts count under a cap.

## TST-08 — WebSocket tests depend on the 3 s receive timeout and do not cover backpressure, many clients or reconnect state

- **Kind:** test-gap · **Severity:** low · **Verification:** not verified (feature/UX/docs/test item) · **Effort:** small
- **Where:** `tests/test_websocket.py` line 57 (line numbers refer to main@f79f4ce)

**Problem.** test_second_snapshot_reflects_db_mutation waits for the server's 3 s asyncio.wait_for tick, so it is slow and timing-coupled. There is no test for slow or many clients, snapshot fan-out cost (REL-01), the 4401 close with a revoked token mid-stream beyond the single revocation test, or the dashboard reconnect/stale-data banner. Lines websocket.py 46-48 and 87 are uncovered.

**Evidence.** tests/test_websocket.py lines 57-72; coverage 93% for backend/api/websocket.py with 46-48 (cookie token path) and 87 missing.

**Suggested fix.** Make the snapshot interval configurable (config.WS_INTERVAL_SECONDS) and set it to 0.05 in tests; add a test with 20 simultaneous clients against a 50k-row DB asserting event-loop lag stays under 200 ms; cover the cookie-token branch.

