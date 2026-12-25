# Companion-app contract notes (Group H)

Shared design both apps follow. Android = Kotlin (`mobile/android`), iOS = Swift (`mobile/ios`).

## Backward/forward compatible decoding
Every field added by other overhaul groups is OPTIONAL and must default gracefully, so the apps work against
old and new appliances:
- Device: `display_name` (prefer when non-blank), `vendor_name` (the maker as people say it, "Apple"; show it instead of
  `vendor`, which stays the raw registry text, "Apple, Inc."), `trust: {score?, factors?[]}` (factors are free-form: a string,
  or an object with any of `label|name|reason|text|description` and optionally `delta|points|impact`; render best effort).
  `Device.device_type`, `trust_score`, `is_authorized`, `first_seen`, `last_seen` get defaults
  (`"unknown"`, 50, 0, `""`, `""`) so one odd row never breaks a frame. Blank strings (`""`) for hostname count as null.
- Alert: optional `explanation`, `recommended_action` (server-provided, preferred over local copy).
- Snapshot/Status/Dashboard: optional `grade` (string or object with `letter|grade`, `reasons|breakdown|factors`),
  `threats_blocked`, `trackers_blocked`. If absent, compute the letter grade locally (same cutoffs as
  `frontend/src/insights.js` `letterGrade`).
- Lists (`devices`, `alerts`) are decoded element-by-element: a bad element is dropped and logged, never fatal.
- Security score is nullable (unknown) until the first snapshot or REST `/dashboard`; UI shows "Connecting…"/"Can't reach
  your appliance", never a red 0.

## Local alert explanations
Port `explainAlert` (kind, meaning, action, canBlock, canTrust), `overviewHeadline`, `letterGrade`, `gradeVerdict`
from `frontend/src/insights.js` into a pure, unit-tested helper in each app (Kotlin in `:core`, Swift in a plain file).
Severities from the backend: `info`, `warning`, `critical` (aliases high/medium/low tolerated).

## Notifications / background alerting (per-phone, never the appliance-wide `notifications_enabled`)
- Per-phone preferences stored locally: `notificationsEnabled` (default true), `backgroundMonitoringEnabled`
  (default off, opt-in), and the persisted `lastSeenAlertId` PER APPLIANCE ADDRESS.
- On launch/resume (and each background poll) fetch `GET /alerts?unresolved_only=true` and notify for alerts with
  `id > lastSeenAlertId` (never silently baseline on a restart). The very first pairing seeds lastSeenAlertId from the
  current max without notifying. Seen state is keyed by appliance address and reset on forget/unpair/address change.
- Cap bursts: more than 3 new alerts -> one grouped summary notification.
- Android: opt-in WorkManager periodic poll (15 min min) + quiet ongoing notification is NOT required; a periodic
  worker plus on-resume catch-up is the baseline; if a foreground service is added it must be opt-in and low importance.
  iOS: `BGAppRefreshTask` poll.

## Errors
Parse FastAPI `{"detail": string | [{msg, loc}]}` into friendly text. Distinguish: unreachable, timeout, 400 bad/expired
pairing code (+ "five wrong tries pause pairing for 5 minutes"), 401 unpaired, 422 validation, 429 locked-out.

## Network safety
Only private-LAN hosts may be used over cleartext HTTP (RFC1918, 169.254/16, loopback, `.local`, single-label hostnames,
IPv6 link-local/ULA). A non-private host shows a warning and requires an explicit confirmation before pairing.
The Scan list shows whatever calls itself HomeRadar, so the code step shows the chosen address and asks the person to
compare it with the one beside the code on the appliance. `POST /pair/start` returns it as `address` (null when unknown; `local_only` is true when only the computer itself can connect).

## New REST calls to wire (all optional-field-tolerant)
- `PATCH /devices/{id}` or the appliance's rename route, ONLY if it exists in `backend/api/routes.py` -- check it. Device
  rename = whatever the backend supports today (inspect routes.py; group A adds `display_name`); pause/policy =
  `PUT /devices/{id}/policy` (inspect routes.py for the exact body). If a route is absent, the UI hides that action.
- `GET /health` (real shape: status, database, disk{free_bytes,total_bytes,free_percent}, dns{enabled,listen,upstream},
  last_device_seen, last_blocklist_update, backup_count, warnings[]).
- `GET /protection/status` (needs the pairing token; real shape: level `protected|partial|unprotected|off`, headline,
  protected_devices, total_devices, dns_filtering_enabled, dns{listening,listen,answering}, lan_ip,
  lan_access{state `ok|held_back|no_network|unknown`,in_use}, devices[{device_id,name,ip,coverage,last_query_at}], address{state `steady|may_change|moved|no_network|unknown`,address,expected,...}).
  While `lan_access.state` is `held_back` (a Mac that doesn't let Home Radar talk to the home) the level is never
  `protected` and the headline says so, before anything about the address. While `address.state` is `moved` the level is never `protected` and the headline names both addresses. Nor is it
  `protected` while the state is `no_network`, or after a confirmed move until each device has asked again. The Overview's Protection card models only level, headline and
  the two counts. A 404 (older appliance) hides the card.
