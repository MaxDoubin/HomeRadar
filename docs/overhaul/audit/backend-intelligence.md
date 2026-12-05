# Audit: security INTELLIGENCE: backend/monitor/* and backend/insights/*

Trust-50 root cause confirmed. devices.trust_score defaults to 50 (schema.sql:16). New or seeded devices are not scored at discovery or seeding. Scores are only written by the 5-minute _trust_loop (main.py:48) or by POST /trust/recalculate. The "Why this trust score" panel calls GET /devices/{id}/trust (routes.py:285), which recomputes score_device() live, so the reasons describe a different, newer calculation than the stored number. The factors are deltas from a hidden base of 50 that the UI never shows, and a clean authorized device is 50+45=95. A fresh device in my repro read 50 stored vs 70 live. Beyond that, the scoring model has real design problems. Ordinary ad-blocking is double and triple counted as "threats" (a good TV falls to 5 after 20 ordinary ad-domain blocks). Bedtime blocks are counted as blocked requests. Blocking an intruder drops the household grade. Unreviewed devices get +20 for vendor and type identification. The household grade can never exceed A (device max is 95). The anomaly detector has confirmed false positives, and the habits model uses the wrong timezone. AbuseIPDB has no quota handling, no failure caching, and runs synchronously inside a DB connection. The threat-feed import path is dead code. KEV matching is brand-wide and never auto-refreshes. Alert dedupe is per-title with a window shorter than the alert's lifetime, so alerts re-stack. The Isolation Forest implementation itself is correct, cheap (about 35 ms per device-hour) and well explained. Its inputs and timezone handling are the problems. My repro scripts are under (scratch reproduction script) (t1.py, t2.py, t3.py).

## INT-01 — Stored trust score is 50 until the first 5-minute loop, and the explanation is computed live from different state

- **Kind:** bug · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/monitor/trust_scoring.py` line 92 (line numbers refer to main@f79f4ce)

**Problem.** devices.trust_score defaults to 50 (db/schema.sql:16). Discovery (scan_runner/upsert_device) and demo seeding never call score_device. Only _trust_loop (main.py:48, 300s interval) and POST /trust/recalculate write the stored value. In demo mode, seeding happens after the loop's first pass, so every device shows 50 (red, tone < 65) for up to 5 minutes. GET /devices/{id}/trust (routes.py:285) recomputes score_device() live and returns factors, while the device list returns the stale stored number. The UI shows '50 / 100' next to factors summing to +45 because the 50 base is never shown. set_trust_score (models.py:359) also only writes history when the value changes, so a device that scores exactly 50 never gets a history row or a recorded reason.

**Suggested fix.** Make one function the single source of truth. Have the API return the stored score plus the factors persisted with it (a JSON factors column), and always include an explicit base item such as {label:'Starting point', points:50} so the list sums to the score. Call score_device for the device immediately after discovery, after authorize/block actions, and after demo seeding. Always write the first history row. Return 'calculating' instead of 50 when a device has never been scored.

**Verifier.** score_device returns max(0,min(100,50+sum(factors))) but the 50 base is never included in factors/reasons, so listed factors cannot sum to the score. Stored value is only written by recalculate_all (main.py _trust_loop, routes.py:377); set_trust_score (models.py:359) writes history only when value differs, so a device scoring exactly 50 gets no row. Live /devices/{id}/trust recomputes while the list returns the stored value. Only the 'demo seeds after first loop pass' timing claim is inferred, not re-run.

**Implementation notes.** Add an explicit base factor in score_device (check tests asserting on factors/reasons dicts and 'No behavior history yet'). Persist factors with the score or have the list endpoint call the same function. Also call score after authorize/block routes and after discovery upsert. Frontend 'Why this trust score' list needs updating for the base row.

## INT-02 — Trust model mixes 'how well identified' with 'how trustworthy'; a new unreviewed device scores 70 and a spoofed vendor gets +20

- **Kind:** design · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `backend/monitor/trust_scoring.py` line 22 (line numbers refer to main@f79f4ce)

**Problem.** 'recognized manufacturer' +8, 'recognized device type' +7 and 'strong fingerprint' +5 are identity-confidence signals from a spoofable MAC OUI and mDNS/SSDP strings. An attacker device spoofing a Samsung OUI and advertising as a TV starts at 70 before anyone reviews it. The maximum possible score is 95 (50+8+7+5+15+10), so A+ (97) is unreachable and a healthy network cannot reach A until every device is manually authorized. Weights are arbitrary and undocumented.

**Suggested fix.** Separate (1) device status (Unreviewed, Trusted, Blocked, Needs attention) from (2) device health 0-100 that starts at 100 and deducts only for evidenced, fixable issues (critical findings, real threat-intel hits, open alerts). Show identification confidence as a label, not points. A clean authorized device should reach 100.

## INT-03 — Ordinary ad-blocking counts as 'blocked requests', 'threat-intel matches' and 'unresolved alerts', so a healthy device collapses toward 0

- **Kind:** bug · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/monitor/trust_scoring.py` line 44 (line numbers refer to main@f79f4ce)

**Problem.** The DNS proxy (dns/proxy.py:407-427) logs every blocklist hit with threat_level='warning' and creates a per-domain 'Blocked DNS request: <domain>' warning alert. trust_scoring excludes only domains in the ~130-entry TRACKERS table, but blocklists hold 100k+ domains. Any other blocked ad domain counts as -3 blocked (cap -25), -7 'threat-intel match' (cap -35, mislabeled since no threat intel was consulted), and each domain's alert adds -4 (cap -20). That is up to -80 from normal browsing.

**Suggested fix.** Add a block category column to traffic_logs (adblock | malware | policy | custom) set by the proxy; keep threat_level warning/critical only for malware lists or threat-intel hits and score only those. Stop per-domain adblock alerts and aggregate them in the privacy report. At minimum rename the factor and stop counting non-malware blocks.

**Verifier.** proxy.py sets threat_level='warning' whenever decision.blocked and creates a per-domain 'Blocked DNS request' warning alert. trust_scoring only skips domains matched by match_tracker (small table); other blocklist domains add to blocked (-3 each, cap -25), threats (-7 each, cap -35, labelled threat-intel) and unresolved alerts (-4 each, cap -20). Code path verified by reading; the 5-point result follows arithmetically.

**Implementation notes.** The code comment in trust_scoring.py claims ad blocks are excluded, which is only true for TRACKERS. Fix together with INT-04 and INT-10 (add a block category and stop per-domain alerts). household_score also counts these alerts via alert_penalty (cap 35). Update tests that insert was_blocked/warning rows.

## INT-04 — Bedtime/pause/custom-rule blocks lower a child's device trust and the household grade

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/monitor/trust_scoring.py` line 49 (line numbers refer to main@f79f4ce)

**Problem.** The proxy sets was_blocked = decision.blocked or policy_blocked (proxy.py:407), including scheduled pause, paused internet and household-blocked devices. trust_scoring sums was_blocked for non-tracker domains as 'blocked requests' (-3 each, cap -25). A kid's tablet trying to get online during bedtime, which is the feature working, is penalized.

**Suggested fix.** Record policy blocks separately (policy_blocked column) and exclude them from trust, from the 'threats blocked' count and from habit features. Report bedtime attempts as a parental insight ('tried to go online 14 times after bedtime').

**Verifier.** proxy.py logs was_blocked = decision.blocked or policy_blocked (threat_level 'none' for policy blocks). score_device sums was_blocked for non-tracker domains with no threat_level filter, so bedtime/pause blocks produce 'blocked requests' penalties up to -25.

**Implementation notes.** Simplest fix: count only rows with threat_level in warning/critical, or add a policy_blocked column. Also check privacy report 'threats blocked' and habits features (blocked counts) for the same conflation.

## INT-05 — Household grade is unfair and unexplainable: blocking an intruder lowers it, alerts are double/triple counted, averages hide outliers

- **Kind:** design · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `backend/monitor/trust_scoring.py` line 115 (line numbers refer to main@f79f4ce)

**Problem.** household_score = mean(device trust) - min(35, alert weights). (a) A device the family blocked gets -50 (about 0) but stays in the average, so blocking an intruder lowers the grade. (b) Each open alert counts in the device score (-4), again in the household penalty (1/4/10), and often a third time via the blocked/threat factors. (c) A flat mean barely moves for one compromised device among many and lets stale devices dominate. (d) 'New device connected' is a warning that stays open until resolved, costing 4 points by default. (e) No devices returns 100 (A+). (f) /status and /dashboard return only the final number; device_average and alert_penalty exist only in the recalculate response, so the UI cannot explain 'F / 26'. Live demo: avg 67 minus the 35 cap = 32 (F) for a household with simulated alerts and unreviewed devices.

**Suggested fix.** Define the grade as an itemised checklist: start at 100, deduct with caps and per-line reasons for open critical alerts (once each), unreviewed devices, critical exposure findings, no DNS protection or empty blocklist, and a stale KEV catalog. Exclude blocked and resolved items, use a worst-device-aware formula, return {score, grade, deductions:[{label, points, count}]} from /status and /dashboard, and render it under the grade ring. Return 'Setting up' for zero devices.

## INT-06 — Habit model buckets hours in the server's system timezone, not the household timezone used by bedtime and DNS policy

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/monitor/habits.py` line 135 (line numbers refer to main@f79f4ce)

**Problem.** HourBucket.local_hour, latest_local_hour and demo seeding use datetime.astimezone() (system TZ), while bedtime and the proxy use household_now(household_timezone setting / HOMERADAR_TIMEZONE / TZ). In a UTC Docker or ISO deployment with a family in Las Vegas, hour-of-day is offset by 7-8 hours. Explanations ('around 3 AM, when it is usually almost idle') and profile typical_active_hours then use the wrong clock; DST shifts are also unhandled.

**Suggested fix.** Resolve the zone once via dns.policy.timezone_for(models.get_setting(conn,'household_timezone')) and pass it through hourly_buckets, hour_baselines, explain and profile. Store the zone name with device_habits so a timezone change triggers a re-learn.

**Verifier.** habits.py lines 135, 492, 524 call astimezone() with no zone (system TZ), while dns/policy.timezone_for/household_now exist and are not used in monitor/. In a UTC container the hour-of-day is wrong relative to the household clock.

**Implementation notes.** Resolve zone via policy.timezone_for(get_setting('household_timezone')). Existing stored device_habits hour baselines were built with the old zone, so a re-learn or a stored zone name is needed. Tests that monkeypatch TZ may need updating.

## INT-07 — z-score anomaly detector gives false positives on tiny absolute changes and overlapping samples, and trains on the anomaly

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/monitor/anomaly_detection.py` line 38 (line numbers refer to main@f79f4ce)

**Problem.** The loop samples 'last 1 hour' every 5 minutes, so adjacent samples overlap about 92% and variance is badly underestimated. There is no minimum absolute change or floor on standard deviation. A device with 4-6 queries/hour that makes 12 (TV turned on) gets z=9.6; one with 0-1 unique domains that touches 4 gets z=7.6. Each raises a warning with jargon ('9.6 standard deviations high'). The anomalous value is folded into the baseline, and samples>=5 (25 minutes) is enough to alert. It is not time-of-day aware and duplicates the habit model with a noisier signal.

**Suggested fix.** Remove this detector or demote it to a habit-model feature. If kept: non-overlapping hourly samples, >=48 samples, a minimum absolute delta (e.g. >=20 queries and >=5x median), an SD floor, exclusion of flagged values from the baseline, and plain-language alert text.

**Verifier.** observe_metric alerts when samples>=5, value>mean and z>=3 with only a >0 SD guard; no absolute-delta floor, no exclusion of the anomalous value from the baseline (it is folded in right after), and analyze_device samples a rolling 1-hour window each trust cycle (5 min), so samples overlap heavily. Small-count series therefore give huge z-scores.

**Implementation notes.** Mind that analyze_device also invokes habits.analyze_device_habits, so removing the detector must keep that call. Tests for anomaly_detection will need changes.

## INT-08 — AbuseIPDB: no quota/429 handling, failures not cached, blocking network calls inside an open DB connection, and a dead feed-import path

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/monitor/threat_intel.py` line 81 (line numbers refer to main@f79f4ce)

**Problem.** (1) check_ip runs for every distinct (private src, public dst) flow each flush (traffic_analyzer.py:25, 118); the free tier is 1000 checks/day and a household contacts thousands of CDN IPs, so the quota is gone within hours and later calls get HTTP 429. (2) On any exception check_ip returns a 'lookup failed' Reputation without _store, so the same IP is retried next flush with a 10 s timeout each, sequentially. (3) _flush holds one get_conn() transaction across the whole loop, so the SQLite writer is held during those network calls and DNS proxy log_traffic writes can hit 'database is locked'. (4) Failed or unconfigured results are indistinguishable from 'clean' (malicious False, confidence 0), so the UI cannot show 'not checked'. (5) cache_feed_indicators stores feed IPs under a caller-supplied source, but check_ip only reads source='abuseipdb', and nothing outside tests calls it; the feed path and domain reputation are dead or unimplemented. (6) Flow byte counting only tracks outbound (traffic_analyzer.py:87), so bytes_received is always 0 for flows.

**Suggested fix.** Persist a daily request counter and stop near 900/day. Cache failures briefly (15 min) and clean results 24 h. Honour Retry-After and X-RateLimit-Remaining. Collect distinct IPs, look them up outside the DB transaction in a bounded worker, then write. Skip well-known CDN ranges and prioritise novel IPs. Return an 'unchecked' state and show 'Reputation checks: N of 1000 used today'. Wire the feed path to a free downloaded feed (e.g. abuse.ch Feodo) and make check_ip consult all sources. Count inbound bytes too.

**Verifier.** check_ip has no quota counter or 429 branch; failures return without _store (so are retried each flush); record_connection runs inside the _flush get_conn transaction with a 10 s urlopen timeout; unconfigured/failed results look like clean (malicious False, confidence 0). cache_feed_indicators has no non-test caller and check_ip only reads source='abuseipdb'. Inbound bytes (point 6) and the 'database is locked' consequence were not separately reproduced but follow from the code.

**Implementation notes.** Do lookups outside the DB transaction (bounded thread), keep a daily counter in settings, and negative-cache failures. Note this only matters when ABUSEIPDB_API_KEY is set and capture is running (needs root/scapy), so impact is limited to opt-in setups.

## INT-09 — Deauth alert is attributed to the (spoofable) AP MAC and fires on normal Wi-Fi roaming; message speculates about a Flipper Zero

- **Kind:** bug · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/monitor/traffic_analyzer.py` line 69 (line numbers refer to main@f79f4ce)

**Problem.** Deauth frames carry addr2 (transmitter), which an attacker spoofs as the router's BSSID, so the alert and resulting trust penalties land on the household's own router. Real APs send deauth frames for band steering, roaming and timeouts; >=10 frames in a flush window raises a critical alert, which weighs -10 in the household grade. Capture needs monitor mode, but the demo seeds exactly this alert (critical, on two devices).

**Suggested fix.** Make it a network-level alert, not device-attributed. Require a sustained rate (e.g. >=30 frames in 10 s, broadcast or many victims), ignore normal reason codes from the known AP, and use warning severity with hedged wording ('can be normal roaming or a jamming tool').

**Verifier.** traffic_analyzer._packet counts Dot11Deauth by addr2 only; flush raises a critical alert at count>=10 attributed to the device with that MAC, with no reason-code/victim filtering and a Flipper Zero speculation in the text. Transmitter MAC is spoofable and APs legitimately send deauths.

**Implementation notes.** Only reachable in monitor-mode capture setups, plus demo seed data, so severity is lower than the original medium if capture is rare; the demo screenshot exposure still matters. Make it network-level (device_id None) and warning severity; remember the -10 critical weight in household_score.

## INT-10 — Alert dedupe window is shorter than alert lifetime, so open alerts re-stack hourly; adblock creates one alert per domain

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/db/models.py` line 202 (line numbers refer to main@f79f4ce)

**Problem.** create_alert_once suppresses a duplicate only if an unresolved alert with the same (device, title) was created within window_minutes (60 default, 180 for habits/anomaly). A condition that persists with the alert left open is recreated every hour. The key is the title, which embeds the domain or IP, so one noisy device creates one alert per distinct domain (proxy.py:421-427): hundreds per day. ALERT_RETENTION only deletes resolved alerts, so open ones grow without bound; list_alerts has no limit. This saturates the household penalty cap (35) and the sidebar badge.

**Suggested fix.** Dedupe on (device_id, stable alert_key) and refresh the existing unresolved alert (last_seen, occurrence_count) regardless of age. Put domain/IP in the description, convert adblock hits to a daily digest, add occurrence_count/last_seen columns, and age out unresolved info/warning alerts.

**Verifier.** create_alert_once only checks for an unresolved alert created within window_minutes (default 60), keyed on exact title; adblock titles embed the domain so each domain gets its own alert. An alert left open for over an hour is recreated. list_alerts has no limit and retention only removes resolved alerts per the finding (retention not re-read).

**Implementation notes.** A schema change (alert_key, occurrence_count, last_seen) needs a migration in db/schema/migrations and updates to tests, API serializers and the frontend alert list. Cap list_alerts.

## INT-11 — KEV matching is brand-wide: every Apple/Microsoft/Samsung/Cisco device is flagged with unrelated CVEs, and the catalog is never auto-updated

- **Kind:** quality · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `backend/insights/vulnerabilities.py` line 131 (line numbers refer to main@f79f4ce)

**Problem.** _device_entry maps a vendor prefix to a brand and reports ALL catalog entries for that vendor_project (kev_count = len(entries), first 5 shown). The real catalog has hundreds of Microsoft and ~90+ Apple entries, many from 2010-2015, so every Windows laptop, Xbox or iPhone gets 'CISA lists N actively exploited vulnerabilities in products from <brand>', and a Samsung TV is matched against Samsung phone/printer CVEs. The chip-maker exclusion is good, but there is no device_type/product filter, no recency window and no relevance sort. The count is scary and non-actionable. update_catalog runs only when the user presses a button (routes.py:441), with no scheduled refresh. The demo-sample flag is inferred from catalog size <= len(KEV_SAMPLE) plus a setting, so a small real catalog could be mislabeled.

**Suggested fix.** Show only entries whose product maps to the device_type (router, camera, NAS, TV) and that were added in the last 12-24 months or have ransomware use; replace the raw count with 'N recent actively-exploited router issues from <brand>' and a 'check for firmware updates' action. Hide it for phones, laptops and consoles. Add a weekly background KEV refresh using ETag and show 'last updated'. Store an explicit catalog_is_sample flag at seeding.

## INT-12 — Tracker table classifies functional app hosts and vendor websites as trackers, and is too small to match real blocklists

- **Kind:** quality · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `backend/insights/trackers.py` line 36 (line numbers refer to main@f79f4ce)

**Problem.** Matching is by domain suffix with no allow-list. graph.facebook.com is the Facebook/Instagram app API but is labeled 'Meta / Social media tracking'. ichnaea.netflix.com is playback telemetry. Apex domains like sentry.io, branch.io, adjust.com, braze.com, amplitude.com, mixpanel.com, hotjar.com and optimizely.com are also the vendors' public websites, so visiting them counts as a tracker hit. The hand-curated ~130 entries mean most blocked ad domains are 'not trackers', so the privacy report undercounts by an order of magnitude and conflicts with the proxy's blocked count (see INT-03). Categories mix ads, telemetry and TV viewing into one headline.

**Suggested fix.** Drive classification from the blocklist source categories (Disconnect/EasyPrivacy) and keep the curated table for company names. Use exact collection hosts instead of apex domains for vendors with public sites. Add a 'needed for the app to work' category. Report 'other blocked ad domains' instead of dropping them. Add tests that www.sentry.io and www.adjust.com do not match.

## INT-13 — Habit/trust/anomaly SQL scans traffic_logs with unindexable julianday() filters every 5 minutes per device, and re-runs while a device is 'learning'

- **Kind:** performance · **Severity:** low · **Verification:** plausible · **Effort:** medium
- **Where:** `backend/monitor/habits.py` line 180 (line numbers refer to main@f79f4ce)

**Problem.** analyze_device_habits returns early only if device_habits.last_bucket equals the current completed hour. While a device has <48 hourly samples (first two days, and permanently for devices that rarely query DNS), score_hour returns None and no state row is written, so every trust cycle repeats _first_activity, a GROUP BY over the device's full history for per-domain MIN(created_at), and a range scan. All filters wrap created_at in julianday(), so idx_traffic_created cannot be used (the same pattern is in trust_scoring and anomaly_detection: three scans per device per cycle). With 30-day retention and 50-200k rows this is hundreds of ms to seconds of blocking work every 5 minutes. The forest itself is cheap (35 ms per device-hour).

**Suggested fix.** Compare created_at >= ? against a precomputed ISO UTC string so the index is used. Record last_checked for still-learning devices. Keep an incremental per-device hourly rollup table (hour, bytes, queries, domains, new_domains, blocked) and train from it.

**Verifier.** julianday(created_at) filters in trust_scoring.py:39,53, anomaly_detection.py:65, habits.py:150,177,187,448-470 and models.py bucketing do prevent idx_traffic_created use. Early-return and no-state-while-learning behavior consistent with the described code. Actual runtime at 50-200k rows was not measured, so severity of the stall is unproven.

**Implementation notes.** Replace with created_at >= ? using ISO strings in the same format as stored created_at (check the stored format, since julianday handles mixed formats, and a string comparison may break if formats vary). Pair with moving the loop to a thread (INT-15).

## INT-14 — Isolation Forest inputs: new-domain feature resets after retention purge, DNS byte counts are mislabeled as data sent, training set is contaminated, no persistence or calibration

- **Kind:** quality · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `backend/monitor/habits.py` line 122 (line numbers refer to main@f79f4ce)

**Problem.** (1) first_seen per domain comes from MIN(created_at) over retained traffic_logs only; after the 30-day cleanup (maintenance.py:109) a long-used domain looks new again, giving false 'contacted N websites it has never used before' alerts. (2) The model is retrained from raw history on every score with nothing excluding past anomalous hours. (3) DNS proxy rows store bytes_sent=len(payload) and bytes_received=len(response) (proxy.py:415), i.e. DNS packet sizes, so 'sent 12 MB' style explanations are really DNS packet bytes unless the passive sniffer is on (which counts only outbound). (4) Median-of-neighbouring-hours baselines make any activity an outlier for mostly idle devices; only the reasons gate keeps alerts sane. (5) ANOMALY_THRESHOLD=0.70 is a fixed constant, not calibrated per device.

**Suggested fix.** Keep a persistent seen_domains(device_id, domain, first_seen) table not purged by retention. Label byte-based reasons honestly or hide them without real byte data. Trim previously alerted hours from training. Calibrate the threshold from the device's own leave-one-out score distribution. Add a long-running test with a 30-day purge.

## INT-15 — Trust and exposure audits run synchronously on the asyncio loop thread; audit_device blanket-resolves then reopens findings

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/main.py` line 48 (line numbers refer to main@f79f4ce)

**Problem.** _trust_loop calls audit_all(conn) and recalculate_all(conn) directly in an async function, using blocking sqlite3 and pure-Python forest training, which stalls the API and websocket handling for the whole duration every 5 minutes. audit_device runs UPDATE exposure_findings SET is_resolved=1 for all of a device's rows and then upserts the open ones, so findings briefly appear resolved to a concurrent reader and resolution history is lost.

**Suggested fix.** Wrap the loop body in asyncio.to_thread. In audit_device, resolve only findings whose key is not in the new set, in one transaction.

**Verifier.** _trust_loop calls audit_all and recalculate_all synchronously inside an async function with no to_thread, blocking the event loop. audit_device does UPDATE ... SET is_resolved=1 for all device rows, then re-upserts open ones. The 'concurrent reader sees them resolved' claim is overstated because both statements share one transaction (reader sees the prior snapshot under SQLite), but the blanket-resolve pattern still churns rows and the blocking is real.

**Implementation notes.** Use asyncio.to_thread with a fresh get_conn inside the thread (sqlite connections are thread-bound). In audit_device, resolve only keys not in the new set.

## INT-16 — Trust reasons are jargon, mislabeled, and give no action; 'No behavior history yet' hides a red 50; info findings add unfixable noise

- **Kind:** ux · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `backend/monitor/trust_scoring.py` line 93 (line numbers refer to main@f79f4ce)

**Problem.** Reasons read 'recognized manufacturer: +8', 'threat-intel matches: -7' (mostly ad blocks, see INT-03), 'network exposure findings: -6'. A parent cannot tell what they mean or what to do. A device with no factors shows 'No behavior history yet' next to a red 50. Port 80 'Unencrypted web service' (info, -1) applies to every router and printer because they all serve a local admin page. The frontend tone thresholds (>=85 good, >=65 warn, else bad) make a neutral unreviewed device look dangerous.

**Suggested fix.** Return structured factors {label, points, kind, detail, action} in plain language ('Blocked from known malware sites 7 times', 'Review this device and tap Trust if it is yours'). Show 'Unreviewed' as a neutral state instead of a red number. Drop port-80 info findings from scoring.

## INT-17 — '160 threats blocked today' counts every blocked lookup (ads, trackers, bedtime, household-blocked), not threats

- **Kind:** ux · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `backend/db/models.py` line 304 (line numbers refer to main@f79f4ce)

**Problem.** traffic_summary returns blocked = SUM(was_blocked) for all rows in the window. The frontend labels it 'threats blocked today' (App.jsx:183, 394) and 'blocked threats and trackers' (App.jsx:317). was_blocked covers adblock/tracker hits plus scheduled-pause, paused-internet and blocked-device blocks. A family reads 160 as 'we were attacked 160 times'.

**Suggested fix.** Return separate counters from traffic_summary: threats_blocked (malware/phishing list or threat-intel hit), trackers_blocked, paused_by_rules. Label honestly ('160 ads and trackers blocked, 0 threats'). Depends on the block-category column from INT-03.

## INT-18 — Bedtime next-change times ignore DST gaps/overlaps and can show a non-existent clock time; equal start/end shows nothing

- **Kind:** bug · **Severity:** low · **Verification:** plausible · **Effort:** small
- **Where:** `backend/dns/policy.py` line 107 (line numbers refer to main@f79f4ce)

**Problem.** next_schedule_change (used by insights/bedtime.py:50) does now.replace(hour=...) plus timedelta(days=1) on a ZoneInfo datetime. For a boundary inside a spring-forward gap (e.g. 02:30) the result does not exist and 'Goes offline at / Offline until' shows a time that never occurs; across fall-back the fold is ambiguous. Equal start and end are silently treated as no schedule and the Bedtime view shows no entry at all. Midnight crossing (21:00-07:00) is correct in in_window and the proxy and the insight view share code, so they agree.

**Suggested fix.** Compute the next boundary in naive local time and localize with fold handling (normalize non-existent times forward via a UTC round trip). Add tests for 2026-03-08 and 2026-11-01 in America/Los_Angeles. For equal start/end return schedule_valid=false with a message.

**Verifier.** next_schedule_change uses now.replace(hour=...) and timedelta(days=1) on a ZoneInfo-aware datetime, which does not normalize non-existent or ambiguous wall times, so display can show a non-existent time on DST transition days. Not executed; the impact is a once-or-twice-a-year cosmetic error. The equal start/end case relies on parse behavior not fully traced.

**Implementation notes.** Only the displayed time is affected; in_window is evaluated on wall-clock time so enforcement is unaffected. Add tests for 2026-03-08 and 2026-11-01 in America/Los_Angeles.

## INT-19 — Intelligence modules lack tests for the cases that matter: score/factor consistency, adblock vs threat, quota, DST, KEV false positives

- **Kind:** test-gap · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `tests/test_trust_scoring.py` line 1 (line numbers refer to main@f79f4ce)

**Problem.** test_trust_scoring.py has 5 tests, test_anomaly_detection.py 1, test_threat_intel.py 9. There is no test that the stored score equals the live score or that factors sum to score-50, none for policy-blocked lookups, none for blocklist hits outside TRACKERS, none for household score after blocking a device, no AbuseIPDB 429/timeout/quota test, no habits timezone test, no DST test, and no KEV fixture showing a sane message for a Samsung TV or Microsoft laptop.

**Suggested fix.** Add property tests: score == clamp(base + sum(factors)); recalculate_all idempotent; household_score does not drop when a bad device is blocked. Add check_ip failure-path tests (429, timeout, caching), a DST/timezone suite for bedtime and habits, and KEV false-positive fixtures.

## INT-20 — Opportunity: turn the intelligence into a coherent, trustworthy 'Home Health' experience

- **Kind:** feature · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** large
- **Where:** `backend/monitor/trust_scoring.py` line 1 (line numbers refer to main@f79f4ce)

**Problem.** Proposed coherent model. (1) Per device: Status (Unreviewed / Trusted / Blocked / Needs attention) plus a 0-100 Health score that starts at 100 and subtracts only evidenced, fixable issues, with a stored, summing, plain-language breakdown including the base and an action per item. (2) Household: an itemised Home Health checklist (open critical alerts, unreviewed devices, risky ports on routers and cameras, no DNS protection or empty blocklist, stale KEV catalog, router advisories), each linked to a fix, instead of mean(trust) minus alert weights. (3) Show 'Setting up' until the first scan and scoring finish. (4) Alert center: group by cause, dedupe by key, auto-resolve when the condition clears, weekly digest. (5) Parent insights from data already collected: bedtime attempts, per-device top trackers, new devices at night, devices that went quiet. (6) Quota-aware AbuseIPDB plus a free downloaded feed with a 'last checked' status. (7) Device-type-aware, recent-only KEV with weekly refresh. (8) Habits in the household timezone with persistent seen-domains, a 'learning, N of 48 hours' badge, and a snooze that feeds back into the baseline.

**Suggested fix.** Implement in this order: INT-01/03/04 (correctness), INT-05 (grade), INT-10 (alerts), INT-06/13/14 (habits), INT-08/11 (intel feeds), then the UI breakdown.

