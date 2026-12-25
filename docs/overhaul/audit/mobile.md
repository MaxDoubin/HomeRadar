# Audit: Companion apps (mobile/android, mobile/ios): API contract, pairing/reconnect, token storage, notifications, UX, tests

The REST and websocket contract between both apps and the backend is correct today. I checked every endpoint, method, header and field in ApiModels.kt and APIModels.swift against backend/api/routes.py, websocket.py, pairing.py, security.py and live /dashboard, /settings and /alerts output. The int-vs-bool is_resolved split, the 4401 close and 403 handshake handling, and the X-HomeRadar-Token header all match. The one exception is the iOS Health model, which does not match /health. The real problems are elsewhere. First, both apps are thin: they have an overview, a device list with an authorize/block control, a raw alert list and a settings form, and none of the web dashboard's signature features. Second, background alerting does not work, because the websocket is torn down when the app is backgrounded and there is no push. Third, there are several concrete bugs. These are: iOS never resets its notification diff state when switching appliances, iOS notifications only work after the Settings tab has been opened, iOS grays out "warning" alerts, both apps show a false red 0 score before the first snapshot, Android ignores the notifications toggle, and iOS Bonjour addresses are likely malformed. Fourth, the apps send the one shared, never-rotating master token over cleartext HTTP, with Android cleartext allowed for any host. Fifth, error handling shows raw JSON or generic text, and a single bad device row silently kills all live updates. Neither toolchain was available, so everything was verified by reading code and by comparing it with live backend payloads. Nothing was compiled or run.

## MOB-01 — No background alerting on either platform: socket is torn down on backgrounding and there is no push

- **Kind:** feature · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** large
- **Where:** `mobile/android/app/src/main/kotlin/com/homeradar/app/DashboardViewModel.kt` line 85 (line numbers refer to main@f79f4ce)

**Problem.** Android's ProcessLifecycleObserver.onStop calls teardownSocket() and iOS TabbedRootView stops the socket on scenePhase .background. Local notifications therefore only fire while the app is in the foreground, which is exactly when the user is already looking at the alert. A parent whose phone is in a pocket gets no 'unknown device joined' or 'deauth attack' alert. The README and docs/ARCHITECTURE advertise 'mobile notifications', but the delivered behaviour is close to nothing. Both apps also baseline silently after a process restart, so anything that happened while the app was dead is never announced.

**Suggested fix.** Add a real push path that works without Google or Apple credentials in the appliance: an Android foreground service or WorkManager poll of GET /alerts?unresolved_only=true (diffed against the last seen ID) with an ongoing 'Monitoring home network' notification, plus UnifiedPush/ntfy as an option. For iOS, ship APNs via an optional relay, or at minimum a BGAppRefreshTask poll. On launch and on resume, fetch REST /alerts and notify for anything newer than the persisted last-seen alert ID instead of silently baselining.

## MOB-02 — iOS alert differ is never reset when the appliance changes or the phone is unpaired

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `mobile/ios/HomeRadar/HomeRadar/Notifications/LocalAlertNotifier.swift` line 27 (line numbers refer to main@f79f4ce)

**Problem.** LocalAlertNotifier owns one AlertDiffer for the life of AppSession. AppSession.disconnect() and handleUnpaired() clear dashboardState but never reset the notifier. After 'Forget this appliance' and pairing with a different appliance (or a re-flashed one whose alert IDs restart at 1), the old seenAlertIDs are kept and initialized stays true. New alerts whose IDs collide with old ones are silently suppressed. Pre-existing alerts with unseen IDs fire a notification storm. Android avoids this because disconnect() creates a fresh DashboardState().

**Suggested fix.** Add LocalAlertNotifier.reset() (differ = AlertDiffer()) and call it from disconnect(), handleUnpaired() and completeConnection(). Better, key the seen set by appliance address.

**Verifier.** AppSession holds one `let notifier = LocalAlertNotifier()` (HomeRadarApp.swift:55) with a private AlertDiffer. disconnect() and handleUnpaired() reset dashboardState and the socket but never the notifier. Android's disconnect() does recreate DashboardState() (DashboardViewModel.kt:181), so the contrast holds. Colliding IDs are suppressed and unseen IDs fire after a switch.

**Implementation notes.** Add LocalAlertNotifier.reset() and call it from disconnect(), handleUnpaired() and completeConnection(). Reset on unpair is arguably optional when re-pairing to the same appliance, so key reset on address change. The first snapshot after reset must only seed the seen set without firing, so check that AlertDiffer's initialized semantics do this. Add an AlertDiffer/notifier test.

## MOB-03 — iOS notifications stay off after every launch until the Settings tab is opened, and the toggle is the appliance-wide setting

- **Kind:** bug · **Severity:** high · **Verification:** confirmed · **Effort:** small
- **Where:** `mobile/ios/HomeRadar/HomeRadar/Settings/SettingsViewModel.swift` line 109 (line numbers refer to main@f79f4ce)

**Problem.** LocalAlertNotifier.notificationsEnabled defaults to false and is only set in SettingsViewModel.apply(), which runs from SettingsView's .task. SwiftUI TabView builds tab content lazily, so after a cold start no notification can fire until the user visits Settings. The flag also mirrors the appliance's notifications_enabled, a single global value shared with every paired phone and the web UI (backend never reads it elsewhere). Turning it off on one phone silences the setting for all of them on iOS. Declining the OS permission flips the UI toggle to off, but the server still says true until Save is pressed, and Save then writes false to the appliance.

**Suggested fix.** Keep a per-device preference in UserDefaults, default on after the OS permission is granted. Ask for permission right after pairing. Load it in AppSession.init so it does not depend on a screen being visited. Keep the server flag for the digest or drop it from the phone UI.

**Verifier.** notificationsEnabled defaults to false (LocalAlertNotifier.swift:25). The only writers are SettingsViewModel.apply (line 42) and requestNotificationAuthorizationIfNeeded. TabView tab content only gets .task when its tab is first shown, so after a cold start notifications stay off until Settings is opened. The flag mirrors the global backend notifications_enabled, which routes.py stores and which nothing else consumes. Declining OS permission sets the local toggle false while the server value is unchanged until Save, which then writes false. The Android SettingsScreen defaults to true.

**Implementation notes.** Load the flag in AppSession.init or on connect, not from a view. Use a per-device UserDefaults preference. Check UNUserNotificationCenter.getNotificationSettings at startup. Do not write the phone's permission state back to the appliance setting. Update SettingsViewModel tests.

## MOB-04 — Android ignores the 'Notifications enabled' setting, so the toggle does nothing; notifications are untappable and ungrouped

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `mobile/android/app/src/main/kotlin/com/homeradar/app/notify/AlertNotifier.kt` line 50 (line numbers refer to main@f79f4ce)

**Problem.** Settings shows a 'Notifications enabled' switch backed by /settings, but AlertNotifier.notifyNewAlerts never consults it, so turning it off has no effect on Android while it does on iOS. Notifications have no contentIntent, so tapping one does nothing (it should open the Alerts tab), and they are posted one per alert with no group or summary, so a burst of 25 alerts is 25 heads-up notifications. They also use the generic android.R.drawable.ic_dialog_alert icon, put the raw description in the body, and use IMPORTANCE_HIGH for info-level alerts.

**Suggested fix.** Gate on a per-device preference. Add a PendingIntent that deep-links to Alerts, with the alert id as an extra. Group with setGroup plus a summary notification. Map severity to channel importance (critical = high, warning = default, info = low). Ship a proper monochrome small icon.

**Verifier.** AlertNotifier.notifyNewAlerts (AlertNotifier.kt:50-66) has no PendingIntent, no group, and no preference check. DashboardViewModel:259 calls it unconditionally, and no Kotlin code reads notifications_enabled outside SettingsScreen. It uses android.R.drawable.ic_dialog_alert and IMPORTANCE_HIGH for all severities. The setting is a no-op on Android.

**Implementation notes.** Gating on the server-wide flag has the same shared-state problem as MOB-03, so use a per-device pref. notify(alert.id, ...) uses the alert id as the notification id; that is fine, but a summary notification needs its own id. Add the contentIntent with FLAG_IMMUTABLE. Cap the burst size, since a first snapshot after pairing could otherwise notify for every existing alert; check how DashboardState seeds the first snapshot.

## MOB-05 — iOS severity colours use values the backend never sends: 'warning' renders gray

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `mobile/ios/HomeRadar/HomeRadar/Alerts/AlertsView.swift` line 77 (line numbers refer to main@f79f4ce)

**Problem.** The backend's severities are info, warning and critical (schema.sql, trust_scoring severity_weights, alert producers). severityColor maps critical/high to red, medium to orange and low to yellow, and everything else, including the very common 'warning', falls to gray, the same as info. Warnings are therefore visually identical to noise. Android's AlertRow shows no severity at all, only the title.

**Suggested fix.** Map critical to red, warning to orange and info to blue/gray, keeping high/medium/low only as defensive aliases. Add a severity chip and a left colour bar on Android, and sort by severity then time.

**Verifier.** severityColor (AlertsView.swift:75-81) handles critical/high, medium and low, and everything else is gray. The backend only emits critical, warning and info (schema.sql:33, backend producers). 'warning' is the most common non-critical value, so it renders gray. The finding's claim that Android shows only the title was not checked against AlertRow in detail.

**Implementation notes.** Add warning->orange and info->blue/gray. Keep the aliases. Check any iOS snapshot or UI tests that expect gray.

## MOB-06 — Both apps show a red '0 / Action recommended' score and '0 devices' before the first snapshot or when the appliance is unreachable

- **Kind:** bug · **Severity:** low · **Verification:** plausible · **Effort:** small
- **Where:** `mobile/android/app/src/main/kotlin/com/homeradar/app/DashboardViewModel.kt` line 39 (line numbers refer to main@f79f4ce)

**Problem.** DashboardUiState and DashboardState.empty default securityScore to 0, and the ScoreRing maps score under 65 to red 'Action recommended'. Neither app calls GET /dashboard or /status for an initial load; they wait for the first websocket frame. If the appliance is off, or the websocket is blocked, a new user sees a scary red 0 and 'No devices seen yet' indefinitely, which reads as a compromised network. The loaded/unknown state is not modelled at all.

**Suggested fix.** Make the score nullable (null = unknown). Show a skeleton or 'Connecting to your Home Radar...' and a clear 'Can't reach your appliance' state with retry and the saved address. Call getDashboard() on connect and on resume to prime the UI, and keep a last-known cache with a 'Last updated 5 min ago' label.

**Verifier.** Android DashboardUiState defaults securityScore=0 (DashboardViewModel.kt:39), and ScoreRing is red below 65 and renders the number. Nothing calls getDashboard()/dashboard(). In this repo only the iOS client definition at HomeRadarClient.swift:134 exists, with no callers. So the app shows a red 0 until the first websocket frame. Impact is limited because a reachable appliance sends a frame within about 3 seconds. The persistent red 0 appears only when the appliance is unreachable. I did not confirm the exact iOS Overview rendering.

**Implementation notes.** Model the unknown state with a nullable score. Reuse ConnectionState/socketState for an 'offline' view. Update Overview tests and previews.

## MOB-07 — Apps lack the web dashboard's core value features: alert explanations, device detail/trust breakdown, privacy/trackers, bedtime, vulnerabilities, household grade

- **Kind:** feature · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** large
- **Where:** `mobile/android/app/src/main/kotlin/com/homeradar/app/alerts/AlertsScreen.kt` line 1 (line numbers refer to main@f79f4ce)

**Problem.** The backend already exposes everything needed: GET /devices/{id}/trust (score plus factors), /privacy/report (per-device tracker companies), /bedtime and PUT /devices/{id}/policy, /vulnerabilities (CISA KEV matches), /traffic/summary, /habits/summary, /health and /dns/stats. The apps use none of them. Alerts show only raw backend text (e.g. a deauth alert mentioning 'Flipper Zero') with no plain-English meaning or recommended action. The explainAlert, letterGrade, overviewHeadline and deviceName helpers live in frontend/src/insights.js, so the phone cannot reuse them. The README lists Device Detail and Traffic as 'explicitly out of scope'. For a parent, the web UI's key actions (pause the kids' tablet at bedtime, see which trackers are hitting a device) are missing on the device they carry.

**Suggested fix.** Add, in priority order: (1) alert detail with explanation and actions (resolve, block device, open device); (2) device detail with trust factors, privacy/tracker summary and bedtime or 'pause internet' via /devices/{id}/policy; (3) a home screen with letter grade, headline and a 'what to fix' list; (4) a vulnerabilities and health card. Move the shared copy logic server-side so the web and both apps stay consistent: add `explanation`/`recommended_action` to alert rows and a /household/summary endpoint returning grade, headline and tips, then render it natively.

## MOB-08 — Master token travels in cleartext, Android allows cleartext to ANY host, and there is no per-device revocation

- **Kind:** security · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `mobile/android/app/src/main/AndroidManifest.xml` line 19 (line numbers refer to main@f79f4ce)

**Problem.** The appliance only speaks HTTP. Every request and the websocket upgrade carry the long-lived X-HomeRadar-Token header, and the one pairing token gives full read/write access (block devices, change DNS upstream, download backups). Android sets usesCleartextTraffic=true globally with no network_security_config. If a user types a public hostname or a VPN address, the master token is sent in the clear over the internet, with no warning. iOS is better scoped (NSAllowsLocalNetworking), but still nothing warns on non-LAN addresses. Because pairing returns the same single token to every phone and browser (pairing.get_or_create_token), a lost phone can only be revoked by POST /pair/regenerate, which signs out every device, and the apps have no UI for it. They also have no way to list paired devices.

**Suggested fix.** Short term: add res/xml/network_security_config.xml that permits cleartext only for RFC1918, link-local, *.local and localhost, and warn in ConnectScreen/ConnectView when the entered host is not private. Add a 'Sign out all devices' action using /pair/regenerate. Longer term: issue a distinct token per paired device (name plus last-seen), so a single phone can be revoked, and offer optional HTTPS with trust-on-first-use certificate pinning.

**Verifier.** AndroidManifest.xml:19 sets usesCleartextTraffic=true globally, with no network_security_config in res/xml. The token goes in a header over http/ws. The pairing design shares one token across devices (per the finding's pairing.py reference). Neither app calls /pair/regenerate, since grep finds no hits in the mobile sources. iOS uses NSAllowsLocalNetworking, which is narrower. This is a real hardening gap, but the product is an intentionally HTTP-only LAN appliance, and the exposure requires the user to enter a non-LAN address. 'High' is overstated.

**Implementation notes.** Android's network-security-config cannot express CIDR ranges. It only allows domain rules, so RFC1918 scoping must be done in code with a pre-connect host check and warning, or by dropping the global flag and listing domains. Per-device tokens need backend schema, pairing and revocation UI work, so treat that as a separate larger item. 'Sign out all devices' via /pair/regenerate also invalidates the current phone, so it needs a re-pair flow.

## MOB-09 — EncryptedSharedPreferences init is unguarded, runs on the main thread, and the dependency is alpha/deprecated: keystore failure crash-loops the app

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `mobile/android/app/src/main/kotlin/com/homeradar/app/connect/ConnectionStore.kt` line 38 (line numbers refer to main@f79f4ce)

**Problem.** securePrefs is created lazily with EncryptedSharedPreferences.create and MasterKey, inside currentToken(). That is first called from DashboardViewModel's main-thread coroutine (refreshConnectionState), so the Keystore work blocks the UI thread. There is no try/catch. Well-known failure modes (KeyStoreException, AEADBadTagException or InvalidProtocolBufferException after a device restore, OS update or biometric reset) throw on every launch with no recovery short of 'Clear data'. The dependency is androidx.security:security-crypto 1.1.0-alpha06, an alpha artifact that Google has since deprecated.

**Suggested fix.** Wrap creation in try/catch. On failure, delete the prefs file and MasterKey alias, treat the phone as unpaired and show the re-pair notice. Initialise on Dispatchers.IO before the first read. Plan a migration to a Keystore-backed AES-GCM key wrapping a DataStore value (Tink) instead of the alpha library.

**Verifier.** ConnectionStore.kt:33-47 creates EncryptedSharedPreferences lazily inside currentToken() with no try/catch. refreshConnectionState (DashboardViewModel.kt:197-198) calls currentToken() from a viewModelScope.launch collector in init, which runs on Dispatchers.Main. The dependency is security-crypto 1.1.0-alpha06 (app/build.gradle.kts:59). Keystore corruption crash-loops the app. The probability is low but the failure is well documented. allowBackup=false reduces the restore-case risk.

**Implementation notes.** Catch GeneralSecurityException/IOException, delete the prefs file and the MasterKey alias, then treat the phone as unpaired. addressFlow collection in the VM collects on Main, so wrap the call in withContext(Dispatchers.IO). saveToken/clearToken are also called on Main. Migrating off the library is optional.

## MOB-10 — One undecodable device or alert silently drops every snapshot, leaving the app stuck 'Reconnecting' with no logging

- **Kind:** reliability · **Severity:** low · **Verification:** plausible · **Effort:** small
- **Where:** `mobile/android/core/src/main/kotlin/com/homeradar/core/net/DashboardSocket.kt` line 102 (line numbers refer to main@f79f4ce)

**Problem.** Android's onMessage wraps decoding in runCatching and discards failures. iOS uses `try?` and returns. Device declares device_type, trust_score, is_authorized, first_seen and last_seen as non-null with no defaults. If any row has a NULL or an unexpected type (the schema columns are nullable with DEFAULT only on omitted columns), the entire frame fails. On iOS, onStateChange(.connected) is only called after a successful decode, so the UI shows 'Connecting/Disconnected' forever while the socket is actually healthy. Nothing is logged and nothing is surfaced to the user.

**Suggested fix.** Give the model defaults (device_type = 'unknown', trust_score = 50, is_authorized = 0, timestamps = ''), and use coerceInputValues = true on Android. Decode devices and alerts element by element, dropping only the bad row. Log decode failures, and mark the socket 'connected' on open, not on first successful decode.

**Verifier.** The code claims are true: Android onMessage uses runCatching with no logging (DashboardSocket.kt:102), iOS uses try? (DashboardSocket.swift:125-128), and Device fields are non-optional. However the schema gives defaults (device_type 'unknown', trust_score 50, is_authorized 0), and first_seen/last_seen are NOT NULL, so a null needs an explicit NULL insert, which is unlikely. The 'stuck Reconnecting' claim is wrong for Android, where _connected=true is set in onOpen. It is only true for iOS, where .connected fires after the first successful decode. Mainly a resilience and observability issue.

**Implementation notes.** On iOS, move onStateChange(.connected) to the URLSession open delegate callback, or at least log decode errors. Android coerceInputValues does not help for a missing non-null key without a default, so defaults are needed. Add a fixture test with a null field.

## MOB-11 — iOS Bonjour result builds malformed host strings (IPv6 without brackets, interface-scoped IPv4/IPv6)

- **Kind:** bug · **Severity:** medium · **Verification:** plausible · **Effort:** small
- **Where:** `mobile/ios/HomeRadar/HomeRadar/Connect/ApplianceDiscovery.swift` line 121 (line numbers refer to main@f79f4ce)

**Problem.** hostString interpolates NWEndpoint.Host.ipv4/.ipv6 addresses with "\(address)", and ConnectView concatenates "\(host):\(port)". IPv6 literals need brackets (http://[fe80::1]:8000), and NWConnection's remoteEndpoint descriptions commonly carry a zone suffix such as '%en0', which is not valid in the URL that HomeRadarClient.resolvedBaseURL builds. A discovered candidate then fails with 'The appliance address isn't valid' or cannot connect. Android's NsdDiscovery does bracket IPv6 but never strips the scope id either.

**Suggested fix.** Prefer IPv4 results. Strip any '%zone' suffix, and wrap IPv6 in brackets. Better, for Bonjour services use the service's `.local` hostname (<hostname>.local from the TXT/SRV) or resolve via NWConnection and use the IPv4 candidate. Validate the candidate with GET /status before offering it.

**Verifier.** hostString (ApplianceDiscovery.swift:121-130) interpolates IPv4Address/IPv6Address directly. Those descriptions can carry a '%en0' scope suffix, and IPv6 gets no brackets. The finding's code observation is accurate. I could not run Swift here to show the exact string. The impact depends on which address NWConnection resolves first. The backend advertises IPv4 only, but the resolved endpoint can still be an IPv6 link-local address. The claim about Android NsdDiscovery not stripping scope ids was not verified.

**Implementation notes.** Prefer IPv4, strip '%...', and bracket IPv6. Alternatively use the service's hostname. Add a unit test with a scoped address.

## MOB-12 — iOS Health model and client.health() do not match the real GET /health payload

- **Kind:** bug · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `mobile/ios/HomeRadar/HomeRadar/Networking/APIModels.swift` line 231 (line numbers refer to main@f79f4ce)

**Problem.** Health declares uptime_seconds and version, which the backend never returns. The real payload is status, database, disk{free_bytes,total_bytes,free_percent}, dns{enabled,listen,upstream}, last_device_seen, last_blocklist_update, backup_count and warnings[]. Both modelled fields always decode to nil, and nothing in the UI uses health(), so a health or diagnostics screen built on it would show nothing. This is the only model-versus-backend mismatch found. Android has no health model at all.

**Suggested fix.** Replace the model with the real fields (disk, dns, warnings, last_blocklist_update). Add a 'Appliance health' card to Overview and Settings in both apps, showing warnings such as 'DNS proxy not listening' and 'blocklists never downloaded', and add a decoding fixture test from a captured real /health response.

**Verifier.** Health in APIModels.swift:231-241 models status, uptime_seconds and version. The backend /health returns status, database, disk, dns, last_device_seen, last_blocklist_update, backup_count and warnings, so uptime_seconds and version decode to nil. Nothing in the UI uses health(). It is dead and wrong, but there is no user-facing bug today.

**Implementation notes.** Fix the model only together with a UI feature that uses it. Add a decoding test from a captured /health JSON. Android needs a new model if it is to be shown.

## MOB-13 — Pairing errors are raw JSON on Android and generic on iOS; lockout and network failures are indistinguishable

- **Kind:** ux · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `mobile/android/app/src/main/kotlin/com/homeradar/app/connect/ConnectScreen.kt` line 136 (line numbers refer to main@f79f4ce)

**Problem.** On Android a wrong code shows 'Could not pair: HomeRadar API error 400: {"detail":"Invalid, expired, or locked-out pairing code"}'. A validation error in Settings likewise shows raw 422 JSON arrays. On iOS every failure, including no route to host, ATS block, timeout, 5-failure 5-minute lockout (pairing._MAX_FAILURES/_LOCKOUT_SECONDS) and a mistyped address, becomes 'Couldn't pair: check the code and try again', which sends the user to retype a code that may be right. Users are never told that five wrong tries lock pairing for 5 minutes.

**Suggested fix.** Parse FastAPI's {detail} (string or list) into a friendly message. Map errors: unreachable ('Can't reach <address>. Are you on the same Wi-Fi?'), 400 ('That code didn't work. It expires after 10 minutes. Five wrong tries pause pairing for 5 minutes'), and timeout. Pre-flight GET /status on the address step to confirm it is a Home Radar appliance, with an inline 'Found Home Radar' check. Add an attempts-remaining hint.

## MOB-14 — One tap on the segmented control blocks a device with no confirmation or explanation; blank names; no trust or last-seen info

- **Kind:** ux · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `mobile/android/app/src/main/kotlin/com/homeradar/app/devices/DevicesScreen.kt` line 63 (line numbers refer to main@f79f4ce)

**Problem.** The Pending/Authorized/Blocked segmented control on each row applies PATCH /devices/{id}/authorization immediately on tap, in both apps. A mis-tap on a parent's phone cuts a family member's device off with no confirm dialog, undo or explanation of what 'Blocked' does. On Android the headline is `device.hostname ?: device.mac`, so a hostname of empty string renders a blank row (iOS handles isEmpty), and the supporting text prints the raw device_type token. Neither app shows trust score, last seen (iOS shows it, Android does not), or friendly names or icons. The web dashboard's name helper deviceName in insights.js is not ported, so the phone shows MACs for unnamed and randomised-MAC devices.

**Suggested fix.** Route Block through a confirm sheet with an explanation and Undo snackbar. Treat blank hostnames as null. Add a friendly-name fallback (vendor + type) and icons per device_type, a 'last seen' string and the trust score with its reasons, and allow search/filter (new/unknown first).

## MOB-15 — No ping or staleness watchdog on either socket: half-open connections leave stale data labelled 'Live'

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `mobile/android/core/src/main/kotlin/com/homeradar/core/net/DashboardSocket.kt` line 58 (line numbers refer to main@f79f4ce)

**Problem.** Android uses a default OkHttpClient (no pingInterval) and iOS a default URLSessionWebSocketTask with no ping. The client never writes after connecting, so when Wi-Fi roams, the phone sleeps or the appliance reboots without a FIN, onFailure may not fire for a long time. The UI keeps showing the last snapshot with the 'Live' chip. The server sends a snapshot every 3 seconds (websocket.py), so absence of frames for about 10 s is a reliable liveness signal that neither app uses. There is also no network-change (ConnectivityManager/NWPathMonitor) trigger to reconnect immediately, and the backoff only resets on a successful open.

**Suggested fix.** Track the time of the last snapshot and mark the connection stale and reconnect after 10 s without a frame. Set OkHttp pingInterval(10s) and call sendPing on URLSessionWebSocketTask. Reconnect immediately on network-available callbacks. Show 'Last updated 12 s ago' in the UI.

**Verifier.** Android DashboardSocket takes a default OkHttpClient (no pingInterval), and the iOS socket has no ping or staleness timer. The only reconnect triggers are close/failure. Half-open sockets can persist for a long time, so stale data stays on screen. The server pushes every 3 seconds, so a missing-frame watchdog is a reliable signal. The stale-data risk is real, but a TCP stack eventually detects the failure.

**Implementation notes.** OkHttp pingInterval needs the server to answer pings; check that the FastAPI/uvicorn websocket replies, which it does by default. For iOS use task.sendPing. Reset the backoff only after a frame, and add a network-callback reconnect.

## MOB-16 — Alerts list is unresolved-only, capped at 25 by the websocket, has no history, no device link and no bulk actions

- **Kind:** ux · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `mobile/android/app/src/main/kotlin/com/homeradar/app/alerts/AlertsScreen.kt` line 30 (line numbers refer to main@f79f4ce)

**Problem.** Both apps render the websocket's alerts[:25] of unresolved alerts. status.open_alert_count can exceed what is listed (Overview says 40, Alerts shows 25) with no paging. GET /alerts (all alerts, resolved too) is implemented in the client but never called, so resolved alerts disappear and cannot be reviewed or un-resolved. Alerts do not show which device they concern (alert.device_id is decoded but unused), have no timestamp, and Android shows no severity. There is no 'resolve all' or swipe action.

**Suggested fix.** Add an Alerts screen backed by GET /alerts with a filter (Open/Resolved), paging, device name, relative time, severity chip, swipe to resolve with Undo, and a 'Resolve all' action. Show 'Showing 25 of N' when truncated.

## MOB-17 — iOS rebuilds four view models on every 3-second snapshot; Overview and Alerts re-render continuously

- **Kind:** bug · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `mobile/ios/HomeRadar/HomeRadar/RootView.swift` line 31 (line numbers refer to main@f79f4ce)

**Problem.** TabbedRootView observes AppSession through @EnvironmentObject, and its body constructs OverviewViewModel(session:), DevicesViewModel, AlertsViewModel and SettingsViewModel inline. @StateObject keeps only the first instance, but each body evaluation still allocates new view models and Combine subscriptions. AppSession.dashboardState is @Published and is reassigned on every frame (about every 3 s) even when equal, although DashboardState is Equatable. Every Devices row, with its segmented Picker, re-renders every 3 seconds, which wastes battery and can make an open picker or scroll feel janky.

**Suggested fix.** Create the view models once as @StateObject in TabbedRootView, or have the views read AppSession directly. In apply(snapshot:), only assign when the new state != the old one, and diff last_seen separately so it does not dirty the whole list.

**Verifier.** TabbedRootView (RootView.swift:31-38) constructs four view models inline in body, and @StateObject keeps only the first, so the extras are wasted allocations. It is also an @EnvironmentObject observer of AppSession. apply(snapshot:) assigns a new dashboardState on every frame, and @Published emits regardless of Equatable, so the views refresh every 3 seconds. This is a performance and polish issue, not a functional bug.

**Implementation notes.** Guard the assignment with `if newState != dashboardState`. Note that last_seen changes every frame, so a pure Equatable guard may not suppress much; consider excluding last_seen from the equality check or diffing it separately. Create the view models once with @StateObject, or have child views read the session directly.

## MOB-18 — iOS tests never execute in CI, Android UI/ViewModel code has no tests, and the iOS app has never been built by the authors

- **Kind:** quality · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `.github/workflows/tests.yml` line 109 (line numbers refer to main@f79f4ce)

**Problem.** The iOS job runs `xcodebuild build-for-testing` only, so XCTests are compiled but never run, even though README.md claims 'iOS static analysis and a simulator build'. ios/README.md states nothing was ever compiled or run. The Android job runs :core:test (pure JVM) and assembleDebug. The app module has zero tests: DashboardViewModel (reconnect, unpair, optimistic updates, dedupe), ConnectionStore and all Compose screens are untested. The decoding tests use hand-written fixtures, not captured real payloads, so contract drift such as MOB-12 goes unnoticed. There are no lint, detekt/ktlint or SwiftLint checks, and no contract test against the real backend app.

**Suggested fix.** Use `xcodebuild test` on a simulator destination. Add ViewModel tests with a fake client/socket (Turbine) and Compose UI tests. Add a backend-driven contract test: dump /dashboard, /ws, /settings and /alerts JSON from the FastAPI TestClient into shared fixtures under tests/fixtures and decode them in both the Kotlin and Swift suites, so a backend change fails mobile CI. Add ktlint/detekt, SwiftLint and Android lint.

## MOB-19 — Android release hygiene: debug APK is the shipped download, no app icon, no wrapper, no dark theme or localisation

- **Kind:** quality · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `mobile/android/app/build.gradle.kts` line 53 (line numbers refer to main@f79f4ce)

**Problem.** desktop.yml copies app-debug.apk to the public download. There is no release signing config, minify or R8, versionCode is fixed at 1, and there is no gradle wrapper (gradlew and the wrapper jar are absent, and CI and the README use a global `gradle`). There is no launcher icon (android:icon is absent from the manifest), only a Light platform theme with default Material colours and no dark theme or brand colour, and strings are hard-coded in Kotlin rather than strings.xml (which holds only app_name). No dataExtractionRules for Android 12+. iOS has no asset catalog, AppIcon or launch screen configured either (project.yml uses an empty UILaunchScreen). After the app placed 3rd in a national challenge, the first-run look matters.

**Suggested fix.** Add the gradle wrapper, a release signingConfig fed by CI secrets, R8 and a versionCode derived from the CI run. Add adaptive launcher and notification icons, a brand-coloured Material3 light and dark colour scheme (dynamic colour on Android 12+), and move strings into resources. Add an AppIcon asset catalog and launch screen on iOS, and an Android README documenting build, pairing and architecture.

## MOB-20 — Pairing flow is manual and fragile: no QR code, non-scrollable layout, address saved before it is verified, success screen skipped on iOS

- **Kind:** ux · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `mobile/android/app/src/main/kotlin/com/homeradar/app/connect/ConnectScreen.kt` line 59 (line numbers refer to main@f79f4ce)

**Problem.** The user must find the appliance address, type it, and then type a 6-digit code read off another screen. There is no QR code containing address plus code, and the pairing code field accepts any text on Android (iOS filters digits). The Android Column is not scrollable, so on a small phone with the keyboard open and discovery results shown, the Next/Pair buttons can be pushed off screen. ConnectScreen persists the address on Next before pairing succeeds, so a typo is kept as the 'saved' address. On iOS, completeConnection() flips isConnected immediately, so RootView swaps to the tabs and the 'Paired!' step never shows. Android's NsdDiscovery calls resolveService concurrently, which fails with FAILURE_ALREADY_ACTIVE on API below 34, and it reads the deprecated serviceInfo.host.

**Suggested fix.** Render a QR code in the dashboard 'Pair a device' panel (homeradar://pair?host=..&code=..) and scan it with CameraX/ML Kit and VisionKit, or support a deep link. Make the screen scrollable. Persist the address only after a successful claim. Constrain the code field to 6 digits with a numeric keyboard and one-time-code autofill. Serialise NSD resolves in a queue and use hostAddresses on API 34+.

## MOB-21 — Settings exposes advanced fields without validation and lacks the controls that matter: bad upstream edits cannot be undone, no health, no device pairing management

- **Kind:** ux · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `mobile/android/app/src/main/kotlin/com/homeradar/app/settings/SettingsScreen.kt` line 1 (line numbers refer to main@f79f4ce)

**Problem.** Settings offers free-text 'DNS upstream' and 'Digest email' edited and saved with a single button. The backend rejects non-IP upstreams with a 422, which surfaces as raw JSON. A wrong but valid upstream silently breaks name resolution for the whole house. Missing: the appliance version and health (warnings such as DNS not listening), 'Pair another device' (/pair/start requires a token and is not wired), 'Sign out all devices', a DNS filtering stats card (/dns/stats, /blocklists), 'Send test digest' and the household name's effect. A 'Scan network now' call blocks for up to 60 s with only a button label. Neither app displays the appliance address or version.

**Suggested fix.** Replace free-text upstream with a preset picker (Cloudflare, Google, Quad9, router default) plus an 'Advanced' field with inline IP validation. Add an appliance card (address, version, health warnings, last blocklist update), a 'Pair another phone' action showing a code with countdown from /pair/start, and a determinate or indeterminate scanning indicator that explains the scan can take a minute.

## MOB-22 — Accessibility and responsiveness gaps in both apps

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `mobile/android/app/src/main/kotlin/com/homeradar/app/overview/OverviewScreen.kt` line 38 (line numbers refer to main@f79f4ce)

**Problem.** The score ring is conveyed by colour and a bare number with no semantics or contentDescription, and red/green/amber is the only status cue (colour-blind users). The Overview Column is not scrollable, so it clips in landscape or with large font sizes. Connection state uses a coloured dot with a text label on iOS, but Android's 'Live' chip is a no-op AssistChip button. Bottom-nav icons carry content descriptions, but list rows have no merged semantics, and the segmented authorization control has no state description. There are no dynamic-type or large-text checks.

**Suggested fix.** Add semantics (contentDescription / accessibilityLabel such as 'Household security score 67 out of 100, needs attention'), pair colour with icons or text, make screens scrollable, replace the clickable chip with a non-interactive status indicator, and test with 200% font scale and TalkBack/VoiceOver.

