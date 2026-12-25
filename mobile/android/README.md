# Home Radar for Android

Companion app for a Home Radar appliance on your home network. Kotlin, Jetpack Compose, minSdk 26, compileSdk 34.
Shared design notes for both phone apps live in `../CONTRACT.md`.

## Architecture

- `:core` (pure JVM, no Android deps, unit-tested)
  - `model/` API models. Decoding is lenient: every field except ids has a default, `null` is coerced to the default,
    and `devices`/`alerts` decode row by row (a bad row is logged through `DecodeLog` and dropped, never fatal).
    Optional newer fields: `display_name`, `trust{score,factors}`, alert `explanation`/`recommended_action`,
    `grade`, `threats_blocked`, `trackers_blocked`. The security score is nullable (unknown, never a fake 0).
  - `insights/` Kotlin port of `frontend/src/insights.js` (`letterGrade`, `gradeVerdict`, `explainAlert`,
    `overviewHeadline`, `deviceName`) plus severity sorting and relative-time labels.
  - `net/` `HomeRadarClient` (REST), `DashboardSocket` (websocket with 10 s pings, last-frame tracking, generation-guarded
    reconnects), `ApiErrors` (friendly FastAPI error text), `NetworkSafety` (`isPrivateLanHost`, address helpers).
  - `state/AlertCatchUp` pure diff of fetched alerts against the persisted per-appliance `lastSeenAlertId`.
- `:app` (Compose UI, ViewModel, notifications, WorkManager)
  - `DashboardViewModel` owns client and socket. On connect and on every app resume it primes the UI from
    `GET /dashboard`, loads `GET /health`, and runs the alert catch-up. A watchdog recycles a socket that has been silent
    for about 10 s, and a network-available callback reconnects promptly; backoff resets only after a real frame.
  - `connect/ConnectionStore` keeps the token in EncryptedSharedPreferences. Creation is guarded: on a Keystore failure the
    prefs file and master key are deleted and the phone is treated as unpaired. It is opened off the main thread.
  - `connect/PhonePrefs` per-phone prefs in DataStore (never the appliance-wide `notifications_enabled`).
  - `notify/` `NotificationPlanner` (pure, tested) decides what to post; `AlertNotifier` posts it; `BackgroundMonitor`
    schedules `AlertPollWorker`.

## Features

Overview (household grade, verdict, headline, reasons, threats/trackers blocked when the appliance sends them, appliance
health card from `GET /health`, "Last updated Ns ago", "Connecting..." and "Can't reach your appliance" states with Retry).
Alerts (severity chip and colour bar, sorted by severity then time, device name, relative time, plain-English explanation
and recommended action, Resolve, Block with confirm, Trust, "Showing 25 of N" when the list is truncated).
Devices (display name preferred, friendly fallback names, last seen, expandable trust score and factors, Trust, Block with
confirm and Undo, Pause internet via `PUT /devices/{id}/policy`). Device rename is not offered: the appliance has no rename
route yet. Settings (per-phone switches, appliance settings with DNS preset picker and IP validation, scan, "Sign out of
this phone").

## Notifications and background monitoring

- "Notifications on this phone" (default on) gates every notification. "Background monitoring" (default off, opt-in) schedules
  a WorkManager periodic poll (15 minute minimum) of `GET /alerts?unresolved_only=true`.
- New alerts are those with `id > lastSeenAlertId`, stored per appliance address. A restart does not re-baseline, so alerts
  that arrived while the app was closed notify on the next launch/resume. The first pairing seeds the id without notifying.
  Forgetting or unpairing resets the stored id.
- More than 3 new alerts become one summary notification. Channels per severity: critical (high), warning (default),
  info (low). Tapping a notification opens the Alerts tab.

## Cleartext policy

The appliance speaks plain HTTP. Android's network security config cannot express CIDR ranges, so it cannot say "private
LAN only", and denying cleartext would break pairing by LAN IP. So the global `usesCleartextTraffic` flag is gone and
`res/xml/network_security_config.xml` states the policy explicitly, while the real gate is code: `isPrivateLanHost()`
(RFC1918, link-local, loopback, `.local`, single-label names, IPv6 link-local/ULA). ConnectScreen warns and requires an
explicit confirmation before pairing with any other host. Backups and device transfer are excluded (`data_extraction_rules`).

## Pairing

Enter or discover the address, then type the 6-digit code shown on the appliance. The address is saved only after the claim
succeeds. Five wrong codes pause pairing for 5 minutes.

## Build and test

```
export ANDROID_HOME=/opt/android-sdk   # and local.properties: sdk.dir=/opt/android-sdk
cd mobile/android
gradle --no-daemon :core:test :app:testDebugUnitTest :app:assembleDebug
# release-style version: gradle ... -PversionCode=7
```
