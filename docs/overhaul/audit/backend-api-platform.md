# Audit: API, security boundary and data layer

The auth model is simple and mostly sound: constant-time token compare, backup names regex-validated against traversal, parameterised SQL, security headers, and mutating routes gated by `require_token`. The main weaknesses are loopback "bootstrap trust" with no Host or Origin validation (DNS rebinding and cross-site WebSocket), and heavy synchronous work on the asyncio event loop (WebSocket snapshots, trust recalculation, maintenance). The WebSocket path runs full-table `julianday()` scans every 3 seconds per client. There is no input size limit (a 20 MB settings value was accepted and later read per DNS query). Several 500s come from unhandled exceptions (non-ASCII tokens, newline in household name/email). The data layer lacks sargable timestamp predicates, composite indexes, pruning for several tables, and migrations. "Loading blocklists…" is a product of the API reporting only `blocklist_domains: 0`, with no state for never downloaded, disabled, failed or loading. I reproduced these on my own instance (port 8736, scratch DB, since stopped) and on a 1.5M-row synthetic traffic DB.

## API-01 — Loopback trust with no Host/Origin check enables DNS rebinding and cross-site WebSocket against the local API

- **Kind:** security · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/security.py` line 73 (line numbers refer to main@f79f4ce)

**Problem.** Any client whose socket peer is loopback skips authentication and can call GET /pair/local-token, which returns the long-lived management token. Nothing validates the Host header, so a web page that rebinds its DNS name to 127.0.0.1 (or the appliance's own kiosk/desktop browser) is treated as 'the appliance itself' and can read the token, then use every endpoint: backups download, digest send, regenerate. This is most exposed for the Electron desktop app and any Linux/Docker host-network install, where the API is on a well-known 127.0.0.1:8000. /ws also accepts any Origin from loopback with no credential (see API-02). The docstring claims the LAN browser is trusted, but a hostile website in that same browser is not.

**Suggested fix.** Add an allowed-Host check in the middleware (localhost, 127.0.0.1, [::1], the mDNS name, the configured HOMERADAR_PUBLIC_URL host, and the LAN IPs) and reject others with 421/403. For loopback-trusted requests that carry an Origin header, require it to match the Host. Make /pair/local-token require a custom header (e.g. X-HomeRadar-Local: 1) so a simple cross-site request cannot trigger it, and consider a per-launch secret for the desktop app instead of ambient loopback trust.

**Verifier.** security.py dispatch trusts any loopback peer and never looks at Host/Origin. /pair/local-token returns the token to any loopback client, as the code at routes.py:600 shows. DNS rebinding to 127.0.0.1 is therefore feasible against desktop and host-network installs. It needs the attacker page to be open in a browser on the same host, so exposure is narrower than the 'high' label suggests.

**Implementation notes.** Host allow-list middleware must include the mDNS name, LAN IPs, the Electron origin and the test client ('testserver'), or existing tests break. Also apply it to /ws. A custom-header requirement on /pair/local-token means updating the frontend bootstrap and the desktop, Android and iOS clients.

## API-02 — WebSocket accepts any Origin and ignores Origin entirely (cross-site WebSocket hijacking)

- **Kind:** security · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/api/websocket.py` line 62 (line numbers refer to main@f79f4ce)

**Problem.** A credential-free /ws from loopback is allowed, and cookie auth (`homeradar_token`) is accepted too, but the Origin header is never checked. Any website open in the appliance's browser (or on the same site via cookie) can open ws://localhost:8000/ws and stream the live device list, alerts and traffic. Combined with API-01, this reads the household's device inventory and DNS activity from a hostile page.

**Suggested fix.** Before accept(), if an Origin header is present require its host to equal the request Host (or be in config.CORS_ALLOW_ORIGINS); otherwise close 4403. Native apps send no Origin, so they are unaffected.

**Verifier.** websocket.py never reads Origin. Loopback or cookie auth is sufficient to connect, so cross-site WebSocket access works from a browser on the appliance. This is the same attacker model as API-01, and a rebinding page also gets the snapshot over /ws.

**Implementation notes.** Skip the Origin check when the header is absent (native apps). Allow an Origin whose host equals the Host header. The Vite dev proxy and Electron file:// or app:// origins need handling.

## API-03 — WebSocket snapshot runs synchronous full-table SQL on the event loop every 3 s per client

- **Kind:** performance · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/api/websocket.py` line 83 (line numbers refer to main@f79f4ce)

**Problem.** `dashboard_snapshot()` (list_devices, list_alerts, traffic_summary, household_score) and `_token_is_valid()` are blocking sqlite calls executed directly inside an `async def`, once per connected client every 3 seconds. traffic_summary does three `julianday(created_at) >= julianday('now', ?)` scans that cannot use idx_traffic_created, so each snapshot is O(all traffic_logs rows). While it runs, the whole server (REST, other sockets, /health used by Docker's healthcheck) is frozen. Each additional open dashboard/phone multiplies the load, and there is no cap on connections.

**Suggested fix.** Use `await asyncio.to_thread(dashboard_snapshot)` at minimum. Better: compute the snapshot once per tick in a single shared background task and broadcast it, cache the result for ~3-5 s, push only when the data changes, cap concurrent sockets, and fix the underlying scans (API-04).

**Verifier.** The websocket handler is async def and calls dashboard_snapshot() and _token_is_valid() synchronously, so they block the event loop. traffic_summary uses julianday(created_at), as models.py:317-334 shows. The cost scales with row count, and the 3-second loop runs per client. On a typical household DB the stall is smaller than the 1.5M-row bench, but the blocking is real.

**Implementation notes.** Use asyncio.to_thread, or better a shared snapshot cache. Tests that call dashboard_snapshot directly will keep working. Watch for sqlite thread-affinity if a connection is shared across threads; get_conn per call is fine.

## API-04 — Hot queries use julianday() on created_at, defeating idx_traffic_created; missing composite indexes

- **Kind:** performance · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/db/models.py` line 309 (line numbers refer to main@f79f4ce)

**Problem.** traffic_summary, device_bandwidth_timeseries, create_alert_once, cleanup_database, trust scoring and the digest all wrap the column in `julianday(created_at)`, so SQLite scans every row instead of seeking a range. /dashboard, /status-adjacent calls and the WebSocket all call traffic_summary. There is also no (device_id, created_at) index (list_traffic for a device does `USE TEMP B-TREE FOR ORDER BY`), no index covering (created_at, domain, was_blocked) for top_domains/timeline, and no index on alerts(created_at) for the unfiltered /alerts sort or on events(device_id, created_at). The three queries in traffic_summary each rescan the table.

**Suggested fix.** Compute a cutoff ISO string in Python (`(now - timedelta(hours=h)).isoformat()`) and filter `created_at >= ?` (rows are all stored with isoformat +00:00, so lexical comparison works). Add indexes: traffic_logs(device_id, created_at), traffic_logs(created_at, domain, was_blocked), alerts(created_at). Fold the three summary queries into one pass or maintain an hourly rollup table, so the dashboard cost is independent of retention.

**Verifier.** models.py lines 215, 317, 324, 334 and 352 all use julianday(created_at) >= julianday('now', ?), which cannot use idx_traffic_created. trust_scoring.py also uses it for the per-device query. The composite index claims are consistent with the schema.

**Implementation notes.** Check the stored created_at format is uniform isoformat with +00:00, versus SQLite CURRENT_TIMESTAMP 'YYYY-MM-DD HH:MM:SS' defaults. Lexical comparison breaks across the 'T' versus ' ' formats, so normalise or migrate before switching. Rows with the default timestamp format would be mis-filtered.

## API-05 — Background loops run blocking DB/CPU work directly on the event loop (trust, maintenance)

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/main.py` line 48 (line numbers refer to main@f79f4ce)

**Problem.** _trust_loop calls audit_all/recalculate_all synchronously inside the async task, and _maintenance_loop runs cleanup_database synchronously (only backup_if_due uses to_thread). Every 5 minutes the API, WebSockets and /health stall for the duration; with a realistic DB the Docker healthcheck (5 s timeout, 3 retries) can mark the container unhealthy and a restart policy can then restart the appliance in a loop.

**Suggested fix.** Wrap both loop bodies in `await asyncio.to_thread(...)` (each with its own get_conn). Also make the loops self-healing and observable: record last_run/last_error in a status object exposed by /health.

**Verifier.** main.py:48-55 runs audit_all and recalculate_all synchronously inside the async _trust_loop. _maintenance_loop runs cleanup_database synchronously too; only backup_if_due uses to_thread. The event loop does block for the duration. The 9.8 s figure comes from a synthetic 750k-row DB, so on real households it is shorter, but it grows with retention.

**Implementation notes.** Wrap the bodies in a helper run via asyncio.to_thread, with get_conn opened inside the thread. Tests that patch these loops may need adjusting.

## API-06 — Retention DELETE is a single non-sargable, unbatched statement that holds the write lock and blocks DNS logging

- **Kind:** reliability · **Severity:** low · **Verification:** plausible · **Effort:** medium
- **Where:** `backend/maintenance.py` line 109 (line numbers refer to main@f79f4ce)

**Problem.** cleanup_database deletes by `julianday(created_at) < julianday('now', ?)` in one statement. The scan portion of a DELETE happens while the writer lock is held, so every DNS worker thread trying to log_traffic waits (busy_timeout is 30 s). log_traffic sits on the critical path before the DNS reply is returned (proxy.py:402-417), so resolution stalls for the whole delete. After an upgrade or retention change the first pass is huge. There is no VACUUM/incremental_vacuum, so the file never shrinks after pruning, and WAL can grow unbounded under long readers.

**Suggested fix.** Delete in batches (`DELETE ... WHERE id IN (SELECT id FROM traffic_logs WHERE created_at < ? LIMIT 5000)`) with short commits and a sleep between batches, using the sargable cutoff. Enable `PRAGMA auto_vacuum=INCREMENTAL` for new DBs and run `incremental_vacuum`/`wal_checkpoint(TRUNCATE)` after cleanup. Move DNS traffic logging off the response path (queue + single writer thread that batches inserts).

**Verifier.** cleanup_database is a single non-sargable DELETE (maintenance.py:109-113), as claimed. proxy.py:402-417 logs traffic before returning the response. A write lock held for seconds would stall DNS logging, though the write is wrapped in try/except. The 8.4 s timing was not independently reproduced, and a first-run delete of a large backlog is the main case.

**Implementation notes.** Batch the delete, and fix the julianday predicate together with API-04. For VACUUM, note auto_vacuum can only be set at DB creation or via a VACUUM rebuild.

## API-07 — Unbounded growth: events, trust_scores, resolved exposure_findings and unresolved alerts are never pruned; /alerts and /findings are unpaginated

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/db/schema.sql` line 22 (line numbers refer to main@f79f4ce)

**Problem.** cleanup_database prunes only traffic_logs, resolved alerts and threat_cache. The events table (new_device/ip_changed on every DHCP change), trust_scores (a row per score change per device every 5 min cycle), resolved exposure_findings and unresolved alerts grow forever on an appliance meant to run for years. list_alerts and list_findings return every row with no limit/offset, and /dashboard fetches ALL open alerts only to slice [:25] (also for household_score). /devices returns every field including large fingerprint JSON.

**Suggested fix.** Add retention for events (90 d), trust_scores (keep last N per device), resolved findings (30 d) and auto-resolve/expire stale informational alerts. Add `limit`/`offset`/`severity` params to /alerts and /findings with sane maximums, and compute open_alert_count/penalty with SQL COUNT/SUM instead of materialising rows.

**Verifier.** cleanup_database prunes only traffic_logs, resolved alerts and threat_cache (maintenance.py:108-125). Nothing prunes events, trust_scores or exposure_findings. list_alerts has no limit, and the websocket and dashboard slice [:25] after loading everything.

**Implementation notes.** Add retention for events, trust_scores and findings. Add limit/offset to /alerts and /findings with a backward-compatible default, because the frontend and mobile apps currently expect full lists. Use SQL COUNT for household_score.

## API-08 — Every blocklist (ad/tracker) hit raises its own 'warning' alert and is labelled threat_level='warning' -> alert flood and inflated threat counts

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/dns/proxy.py` line 402 (line numbers refer to main@f79f4ce)

**Problem.** For any blocklisted domain the proxy logs threat_level='warning' and calls create_alert_once with title `Blocked DNS request: <domain>`. Because the title embeds the domain, dedupe is per domain per device per hour, so a phone hitting hundreds of ad/tracker domains creates hundreds of open warning alerts, then new ones hourly. This drives open_alert_count, the household score penalty (capped 35) and per-device 'unresolved alerts' factors, buries real alerts, and is the root of the Home page '160 threats blocked today' (see API-09).

**Suggested fix.** Add a `category` column (ad/tracker, malware/threat, policy/parental, custom) to traffic_logs, set threat_level only for real threat-intel/malware lists, and alert only on threat category (dedupe by device+category, summarising counts). Never create per-domain alerts for ad/tracker blocks.

**Verifier.** proxy.py:402-427 sets threat_level='warning' for every decision.blocked and calls create_alert_once with a per-domain title. Blocklist hits are therefore both threats and alert-flood sources. trust_scoring partly works around ad/tracker hits via match_tracker, which shows the team knows about the problem. It also confirms the root cause of 'threats blocked today' counting ad blocks.

**Implementation notes.** Changing threat_level semantics affects trust_scoring, the privacy report, insights and the existing tests. Add a migration for the category column and backfill.

## API-09 — traffic_summary exposes a single 'blocked' number mixing ads, trackers, policy blocks and threats

- **Kind:** design · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `backend/db/models.py` line 309 (line numbers refer to main@f79f4ce)

**Problem.** `blocked` = SUM(was_blocked), which includes ad/tracker blocklist hits, bedtime/internet-pause policy blocks and household-blocked devices. The dashboard labels it 'threats blocked today' (App.jsx:183, 394) and 'blocked threats and trackers' elsewhere. The API provides no breakdown for clients (web, Android, iOS) to label honestly.

**Suggested fix.** Return `blocked_total`, `threats_blocked` (malware/threat category only), `trackers_blocked`, `policy_blocked` from traffic_summary (and per timeline bucket), keep `blocked` as a deprecated alias, and update clients to show 'threats' using only the threat count.

## API-10 — 'Loading blocklists…' forever: API only reports blocklist_domains=0 with no state; auto-update is off by default and first failure waits 24 h

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/main.py` line 59 (line numbers refer to main@f79f4ce)

**Problem.** /status, /dashboard and the WebSocket send `blocklist_domains: blocklists.count` (0 when no file exists). The sidebar renders 'Loading blocklists…' whenever the count is falsy (App.jsx:884), so 'never downloaded', 'auto-update disabled', 'download failed' and 'DNS proxy off' are indistinguishable from 'still loading'. Root causes: BLOCKLIST_AUTO_UPDATE defaults to false in config.py, so _blocklist_loop does nothing outside Docker; /blocklists returns `sources: []` when nothing was ever fetched; and when auto-update is on, a failed first download (offline at boot) does not raise, so the loop sleeps BLOCKLIST_UPDATE_HOURS (24 h) before retrying, even though summarize_update promises 'We'll retry automatically'. /health only warns when DNS is enabled.

**Suggested fix.** Expose `blocklist: {state: 'active'|'never_downloaded'|'updating'|'failed'|'disabled', domains, last_updated, last_error}` in /status, /dashboard and the snapshot. In the loop, retry failed updates with backoff (e.g. 1 min, 5, 30) instead of waiting 24 h, and download on first start when no list exists. The UI should show 'Blocklists not downloaded yet - Update now' or 'Ad blocking off (DNS filtering disabled)'.

**Verifier.** config.BLOCKLIST_AUTO_UPDATE defaults to 'false'. The _blocklist_loop does nothing when it is off, and sleeps 24 h after any attempt, because blocklists.update returns results instead of raising. The API exposes only the count, so the sidebar cannot distinguish the states. The App.jsx:884 detail was not rechecked.

**Implementation notes.** Expose a state object, keep blocklist_domains for backward compatibility with the mobile apps, and update the frontend sidebar copy and tests.

## API-11 — Trust score list value is stale/default 50 and the explained 'factors' omit the +50 baseline, so they never sum to the score

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/monitor/trust_scoring.py` line 116 (line numbers refer to main@f79f4ce)

**Problem.** score_device computes `50 + sum(factors)` but returns only the factors, so the UI shows +8 +7 +5 +15 +10 (=45) next to 95. Independently, GET /devices returns the stored devices.trust_score column, which defaults to 50 in schema.sql and is only refreshed by the 5-minute recalculation loop, while GET /devices/{id}/trust recomputes live; so lists show 50 for new or just-seeded devices and disagree with the detail view. household_score averages these stored values.

**Suggested fix.** Include `{"baseline": 50}` (or a separate `base: 50` field) in the factors payload so they sum to the score, and compute/store the score immediately on device creation, authorization change and resolve/alert events (call score_device in those paths), or return NULL until the first calculation so the UI can show 'Learning...' instead of a red 50.

**Verifier.** trust_scoring.py:112-114 computes score = 50 + sum(factors) but returns only the factors, so the explanation cannot sum to the score. household_score and list_devices use the stored devices.trust_score column, which defaults to 50 until the loop runs. Both root causes match the lead's screenshot observation.

**Implementation notes.** Add the baseline to the factors payload and update the frontend 'Why this trust score' rendering and tests, plus the mobile apps if they render factors. Compute the score on device creation. A NULL score would break household_score unless handled.

## API-12 — No request body size limits; 20 MB custom_dns_records accepted and read on every DNS query

- **Kind:** security · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/api/routes.py` line 77 (line numbers refer to main@f79f4ce)

**Problem.** custom_dns_records has no max_length and its contents are not validated beyond being a JSON object (keys/values need not be hostnames/IPs). No ASGI body-size cap exists. A paired client (or CSRF/rebinding attacker) can store tens of MB, which is returned by GET /settings and re-read by the DNS proxy from SQLite on every query (proxy.py:370) and re-parsed, slowing or OOMing DNS. DevicePolicyUpdate domain lists have 500 items but unbounded item length and no hostname validation; SetupRequest/TimezoneUpdate are bounded.

**Suggested fix.** Cap custom_dns_records (e.g. 64 KB, 500 entries) and validate each key as a hostname and value as an IP; validate domains in DevicePolicyUpdate with the blocklist normalize_domain and a 253-char limit; add a Content-Length/body-size limit middleware (e.g. 256 KB default); cache parsed custom records in the proxy and invalidate on settings change instead of reading per query.

**Verifier.** The custom_dns_records validator (routes.py:98-110) only checks that the value is a JSON object. There is no length cap, and the pairing token or loopback is needed to reach it. The proxy re-reads the setting per query, so the performance concern is plausible. The 20 MB PATCH result was not re-run.

**Implementation notes.** Cap the length at about 64 KB and validate host and IP entries. Limit the body size in middleware with care for the backup downloads and uploads. Cache parsed records with invalidation.

## API-13 — Non-ASCII token or pairing code causes HTTP 500 (hmac.compare_digest TypeError)

- **Kind:** bug · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/pairing.py` line 71 (line numbers refer to main@f79f4ce)

**Problem.** hmac.compare_digest raises TypeError for str operands containing non-ASCII characters. In verify_token the middleware swallows it, but require_token (every mutating route) and redeem_pairing_code (POST /pair/claim) do not, so a malformed header/body returns an unhandled 500 and a stack trace in logs rather than 401/400. It also means a bad guess does not increment the failure counter.

**Suggested fix.** Compare `presented.encode()` with `token.encode()` (bytes) in verify_token and redeem_pairing_code, and add a digits-only/length pattern on PairClaimRequest.code.

**Verifier.** I reproduced the underlying behaviour: hmac.compare_digest('é','a') raises TypeError. pairing.py:71 calls compare_digest on str operands in verify_token. The middleware wraps it in try/except, but require_token and redeem_pairing_code do not, so they return 500.

**Implementation notes.** Encode both operands to bytes, or use secrets.compare_digest on bytes. Add a pattern constraint on PairClaimRequest.code. Also check the code-compare path in redeem_pairing_code.

## API-14 — Pairing lockout is global (anyone on the LAN can deny pairing) and racy (read-modify-write counter lets ~18 guesses through per burst)

- **Kind:** security · **Severity:** low · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/pairing.py` line 79 (line numbers refer to main@f79f4ce)

**Problem.** /pair/claim is public and the fail counter/lock are single global settings. Any LAN host sending 5 bad codes locks pairing for 5 minutes, repeatedly, so a legitimate user can never pair a phone, including while the first-run code is valid (30 min). Failures are also registered when no code is pending. The counter is incremented with unsynchronised get_setting/set_settings, so concurrent requests lose updates: the lock is bypassed by parallel guesses. With a 6-digit code the brute-force risk stays small, but the limiter does not do what it says.

**Suggested fix.** Do the counter update atomically (`UPDATE settings SET value=CAST(value AS INTEGER)+1 ... ` inside BEGIN IMMEDIATE, or an in-process lock), track failures per client IP with exponential backoff plus a smaller global cap, do not count requests when no code is pending, and consider an 8-digit code or 3-guess invalidation of the active code.

**Verifier.** _register_failure (pairing.py:76-86) does an unsynchronised read-modify-write on a global counter and lock, and /pair/claim is public. Any LAN host can therefore lock out pairing, and concurrent guesses lose increments. Neither the 18-guess figure nor the parallel HTTP test was re-run, but the code makes both clear.

**Implementation notes.** Use a threading lock plus per-IP tracking. Keep the global cap but make it larger. Update the tests that assert the lockout after 5 failures.

## API-15 — Digest: newline in household name/email makes every digest 500; SMTP failures are unhandled; no scheduler and no implicit-TLS support

- **Kind:** bug · **Severity:** low · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/alerts/email_digest.py` line 246 (line numbers refer to main@f79f4ce)

**Problem.** household_name (SettingsUpdate/SetupRequest) and digest_email accept '\n' (email check rejects only spaces). A name like 'Smith\nBcc:...' becomes the Subject, and EmailMessage raises ValueError, which /digest/send does not catch (only RuntimeError), so the digest is permanently broken with a bare 500 until the setting is fixed; recipient with '\n' does the same. smtplib.SMTPException/OSError/timeouts are also uncaught (500, no user message). The body is plain text so there is no HTML injection, but the feature is described as a 'weekly' digest while nothing in main.py ever schedules it (only the manual POST /digest/send). SMTP_USE_TLS always uses STARTTLS (port 465 implicit-TLS servers fail), and the SMTP password is read only from env.

**Suggested fix.** Reject control characters in household_name and digest_email (regex), sanitise the subject with `' '.join(name.split())`, catch ValueError/smtplib.SMTPException/OSError in the route and return 502/503 with a friendly message, add a weekly digest task to the lifespan (with last_sent tracking), and support SMTP_SSL when port==465 or an SMTP_SECURITY=ssl|starttls|none setting.

**Verifier.** email_digest.py:74-85 puts household-derived text into message['Subject'] and message['To'] with no sanitising. EmailMessage raises ValueError on a linefeed. smtplib exceptions are not handled, and the lifespan in main.py has no digest scheduling (grep found none). SMTP uses STARTTLS only.

**Implementation notes.** Add a validator on household_name and digest_email. Catch ValueError, SMTPException and OSError in the /digest/send route. Scheduling is a feature request rather than a bug.

## API-16 — Demo mode: remote visitors can mint the token and bypass the demo deny-list (POST /setup, policy, scan, observe)

- **Kind:** security · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/security.py` line 157 (line numbers refer to main@f79f4ce)

**Problem.** In demo mode every remote client is treated as local, so GET /pair/local-token hands any visitor the real token. The deny-list only covers PATCH /settings, backups, digest, regenerate, blocklist and KEV updates. POST /setup (which rewrites household_name, digest_email and dns_upstream) is not denied, so it is an unblocked equivalent of the denied PATCH /settings; PUT /devices/{id}/policy, POST /scan (makes the server scan its LAN), POST /traffic/observe (triggers AbuseIPDB lookups), POST /dns/cache/clear, PUT /bedtime/timezone, PATCH alerts and device authorization are all open to strangers. The pairing token is shared, so one visitor can lock out the owner's deployed demo by editing policies.

**Suggested fix.** Make demo mode an allow-list instead of a deny-list (GET plus the specific simulate-attack/household-activity POSTs), deny /pair/local-token for remote demo visitors, and add rate limiting. Reset demo state on a timer.

**Verifier.** security.py:57-64 lists a deny-list that omits POST /setup, /scan, /traffic/observe and /dns/cache/clear. In demo mode remote visitors are treated as local, so they can reach /pair/local-token. It only affects instances with the demo flag enabled, which the code says must never be used on a real appliance.

**Implementation notes.** Prefer an allow-list. Also deny GET /pair/local-token for remote demo visitors, but the demo frontend may rely on it for bootstrap, so test the demo flow.

## API-17 — Docstring says forwarded headers are ignored, but uvicorn rewrites client.host from X-Forwarded-For; reverse proxy on the same host gives remote clients loopback trust

- **Kind:** security · **Severity:** low · **Verification:** plausible · **Effort:** small
- **Where:** `backend/security.py` line 1 (line numbers refer to main@f79f4ce)

**Problem.** Uvicorn's default proxy_headers=True with forwarded_allow_ips=127.0.0.1 makes request.client.host come from X-Forwarded-For when the peer is loopback. If a reverse proxy (nginx/Caddy/Cloudflare tunnel on the same host) does not set XFF, every remote user appears as 127.0.0.1 and gets full no-token access including /pair/local-token; if it does, the behaviour is different from what the code comment promises. The tests and docs do not cover either deployment. The unprotected `/openapi.json` is also served (docs_url disabled but openapi_url default).

**Suggested fix.** Decide explicitly: run uvicorn with `--no-proxy-headers` (or set forwarded_allow_ips) and add a HOMERADAR_TRUST_PROXY option. Detect proxying (any Forwarded/X-Forwarded-*/Via header present from a loopback peer) and refuse local bootstrap trust in that case. Set `openapi_url=None`. Document reverse-proxy setup in INSTALL.md.

**Verifier.** main.py:239 calls uvicorn.run(app, ...) with default proxy_headers=True, so X-Forwarded-For from a loopback peer is honoured. A same-host reverse proxy that does not set XFF would make remote users look local. This is deployment-dependent and unproven here. The /openapi.json exposure is minor.

**Implementation notes.** Pass proxy_headers=False or an explicit forwarded_allow_ips, and document it. Docker or host-network setups need checking for any reliance on XFF.

## API-18 — Unauthenticated /status and /health leak household details and /health does a full-DB quick_check per call

- **Kind:** security · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/security.py` line 22 (line numbers refer to main@f79f4ce)

**Problem.** /status and /health are public so health checks work, but they expose device count, open alert count, security score, DNS upstream, disk usage, last device seen and backup count to any LAN host. /health runs `PRAGMA quick_check` over the whole database on every request, including the Docker HEALTHCHECK every 30 s; any LAN host can hammer it to burn CPU/IO. /status loads all devices and alerts for household_score.

**Suggested fix.** Make public /health return only {status} (liveness) and move details to an authenticated /health/details; cache the integrity check result for ~10 minutes (run it in the maintenance loop); make /status authenticated or return counts only to token/local clients.

**Verifier.** _PUBLIC_PATHS in security.py:21 includes /status and /health. health_report in maintenance.py:140 runs PRAGMA quick_check on every call. The leak is limited to LAN-visible counts and the cost to a home-LAN DoS, so this is low.

**Implementation notes.** Keep /health liveness public for the Docker healthcheck. Cache quick_check results. Mobile apps may call /status unauthenticated before pairing, so check them before locking it down.

## API-19 — Token in WebSocket query string is written to the access log; one shared never-expiring token for all clients

- **Kind:** security · **Severity:** low · **Verification:** confirmed · **Effort:** large
- **Where:** `backend/api/websocket.py` line 28 (line numbers refer to main@f79f4ce)

**Problem.** The browser path accepts `?token=` and uvicorn's access log records the full URL, so the management token lands in container/journal logs (reproduced). The single token is stored in plaintext in settings, never expires, cannot be revoked per phone, and regenerate logs every device out at once. cookie-based `homeradar_token` is JS-set, so not HttpOnly and not Secure.

**Suggested fix.** Authenticate WebSockets with a first-message auth frame or Sec-WebSocket-Protocol token instead of the query string (and strip query strings from access logs). Move to per-device tokens (name, created, last_used, hashed with SHA-256) with a 'Paired devices' list and individual revoke.

**Verifier.** websocket.py:28 reads the token from query_params, and uvicorn access logs record the URL. The single token lives in settings in plaintext with no per-device revocation, as pairing.py shows. This is a design limitation rather than a fault in the pairing flow.

**Implementation notes.** A first-message auth frame requires frontend and mobile client changes. Keep the query-string fallback temporarily for compatibility. Per-device tokens are a large effort.

## API-20 — Backups: sqlite3.connect used as context manager never closes connections; no restore path; backup includes all history

- **Kind:** reliability · **Severity:** low · **Verification:** plausible · **Effort:** small
- **Where:** `backend/maintenance.py` line 30 (line numbers refer to main@f79f4ce)

**Problem.** `with sqlite3.connect(...) as source, sqlite3.connect(...) as destination` only commits, it does not close, so file handles stay open until GC (on Windows/desktop this blocks unlink after a failed integrity check and keeps the file locked). backup_if_due compares mtime of the newest backup so manual backups reset the schedule. There is no documented or implemented restore, and backups contain full traffic/DNS history while being downloadable with the token (secrets are scrubbed, which is good).

**Suggested fix.** Use contextlib.closing for both connections, write to a temp name and os.replace after quick_check passes, and add a documented restore command (scripts/restore_backup.py) plus an option to exclude traffic_logs from downloads.

**Verifier.** maintenance.py:30-46 uses sqlite3.connect as a context manager, which commits but does not close. That is standard sqlite3 behaviour, so the handle leak is real, but the practical impact is low on Linux. No restore tooling was found.

**Implementation notes.** Use contextlib.closing. Write to a temp name and os.replace after the check passes. Update the backup tests.

## API-21 — Inconsistent API design: GETs with side effects, mixed auth semantics, no error schema or versioning

- **Kind:** design · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `backend/api/routes.py` line 318 (line numbers refer to main@f79f4ce)

**Problem.** GET /devices/{id}/findings runs audit_device, which UPDATEs and INSERTs exposure_findings, so a GET mutates data and can race the trust loop. Mutating routes need a token even from loopback (so local browsers must fetch /pair/local-token first), while reads rely on middleware only; the 401 vs 403 distinction is path-specific. Errors are mixed ({detail:str} vs FastAPI's list-of-objects 422 vs the custom 502 with error_detail), the Blocklist update response carries duplicate legacy fields (source/status/error), PATCH alert returns a different shape than the device endpoints, and there is no /v1 prefix or API version header for the mobile apps. The migration system is only `CREATE TABLE IF NOT EXISTS` plus ALTER ADD COLUMN for two tables (no PRAGMA user_version), so any future non-additive change has no safe path.

**Suggested fix.** Make findings GET read-only (use list_findings, with a POST /devices/{id}/audit to refresh), standardise error envelope ({error:{code,message}}), add `/api/v1` aliasing and an `X-HomeRadar-API-Version` header, and introduce PRAGMA user_version with ordered migration steps run inside a transaction with a pre-migration backup.

## API-22 — No tests for Host/Origin handling, event-loop blocking, oversized bodies, non-ASCII credentials or large-DB performance

- **Kind:** test-gap · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `tests/test_security.py` line 1 (line numbers refer to main@f79f4ce)

**Problem.** Existing tests cover token/cookie/lockout happy paths but nothing for rebinding or cross-origin WebSocket (API-01/02), the 500s in API-13/15, the unbounded body/field sizes (API-12), concurrent pairing guesses (API-14), or query-plan/perf regression on a large traffic_logs table (API-03/04), so these regressions would pass CI.

**Suggested fix.** Add tests: request with `Host: evil.example` returns 421; ws with foreign Origin closes 4403; non-ASCII Authorization -> 401; PATCH /settings over the cap -> 413/422; threaded redeem attempts stay <= 5; EXPLAIN QUERY PLAN assertions that traffic_summary uses idx_traffic_created; newline in household_name rejected.

