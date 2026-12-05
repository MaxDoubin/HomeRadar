# Audit: React dashboard code (frontend/src, public, scripts, vite config, tests)

The dashboard is compact and mostly well written: the production bundle is one chunk of 287 KB (88 KB gzip) and the service worker never caches API calls. Two real bugs reproduce under a scratch vitest config. The "new alert" highlight never clears once snapshots keep arriving, and the WebSocket keeps reconnecting after the app unmounts. The token flow also has a flaw: after a browser restart the stored token is not restored to the cookie the WebSocket needs, so the page can sit on "Reconnecting…" while HTTP works. Several mutation handlers (resolve alert, authorize/block/reset, create backup, setup wizard finish) have no error handling, so failures are silent. The drawer, report card and setup wizard have no focus trap, no Escape handling and no focus restore; the codebase has no keydown handler anywhere. The trust-score confusion the lead saw is partly a UI problem: the drawer lists factors but never shows the base 50 or a sum, and shows a device-list score that may differ from the /trust score. The "Loading blocklists…" and "threats blocked" mislabels are confirmed in code. The App.jsx monolith (910 lines, 13 components) and the frontend's absence from CI lint/type checks are the main maintainability gaps.

## FE-01 — "New alert" highlight never clears while WebSocket snapshots keep arriving

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 788 (line numbers refer to main@f79f4ce)

**Problem.** The effect depends on [data.alerts]. The backend pushes a fresh snapshot every ~3s, and each snapshot produces a new alerts array reference. Each re-run first runs the cleanup, which clears the 8s timer. The re-run then finds `fresh` empty and returns before creating a new timer. The ids added to freshAlertIds are therefore never removed, so the pulsing alert-new style stays on screen until reload. The code comment promises a fixed window. The Notification path shares the same effect.

**Suggested fix.** Move the clearing timer out of the effect that depends on data.alerts. Store {id: expiresAt} and prune it with a separate interval or a single timeout started when ids are added, with a ref-held timer that is not cancelled by re-runs. Alternatively only update state when the alert id set actually changes (compare ids, not array identity). Add a test with fake timers.

**Verifier.** App.jsx 788-815: the effect depends on [data.alerts] and returns a cleanup that clears the 8s timer. Each WS snapshot replaces alerts with a new array, so the cleanup cancels the timer. The re-run finds no fresh ids and returns before creating a new timer, so the ids stay in freshAlertIds. The mechanism holds when snapshots carry alerts, which is the normal case.

**Implementation notes.** Severity is closer to medium: it is only a cosmetic pulse and a stale highlight. Notifications are unaffected by the timer bug. Use a ref-held timer or per-id expiry outside the effect. Add a fake-timer test in App.test.jsx.

## FE-02 — WebSocket reconnect loop survives unmount and has no backoff or auth-failure handling

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 775 (line numbers refer to main@f79f4ce)

**Problem.** The effect cleanup does clearTimeout(retry) and socket.close(). The socket's onclose then fires asynchronously, calls setConnected(false) and schedules a new setTimeout(connect, 2500), so the reconnect loop outlives the component. Under React.StrictMode (main.jsx) the first mount's loop leaks in dev. In tests and any future route unmount it leaks a socket forever. Reconnect is a fixed 2.5s with no backoff or jitter. Close code 4401 (revoked or missing token) is ignored, so a revoked token retries forever without showing the pairing screen. onerror calls socket.close(), which is a no-op if ensureToken rejected and socket is null, so no reconnect ever happens in that case. JSON.parse in onmessage is unguarded. A slow /dashboard response can overwrite a newer snapshot, because load() replaces data via setData while snapshots merge into it.

**Suggested fix.** Add a `disposed` flag in the effect. Check it in onclose and in the retry timer. Use exponential backoff with jitter (1s to 30s) that resets on the first snapshot. On code 4401, clear the token and trigger pairing. Wrap JSON.parse in try/catch. Pull the connect logic into a useDashboardSocket hook.

**Verifier.** The cleanup calls socket.close(), which sets wrapper.closed and closes the underlying socket if it exists. wrapper.onclose is still assigned, so it fires, calls setConnected(false) and schedules setTimeout(connect, 2500) after the clearTimeout. The loop therefore survives unmount. Reconnect has a fixed 2.5s delay with no backoff. api.js ignores close code 4401 (backend/api/websocket.py:73 does send it). JSON.parse in onmessage is unguarded. If ensureToken rejects, onerror calls close() with a null socket, so no reconnect happens. All of these are in the code.

**Implementation notes.** Add a disposed flag checked in onclose and in the retry timer. Note that wrapper.close() only sets closed=true, but the retry timer calls connect() which creates a new wrapper, so the flag must live in the effect. Handle event.code===4401 by clearing the token and re-running the pairing flow (see api.js:178-187 for the existing 401 handling). The 'slow /dashboard overwrites a newer snapshot' point is minor and speculative.

## FE-03 — Token restored from localStorage is never re-set as the cookie the WebSocket depends on

- **Kind:** bug · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `frontend/src/api.js` line 10 (line numbers refer to main@f79f4ce)

**Problem.** On load the token comes from localStorage (line 11), but the cookie used for WS auth is written only inside setStoredToken(), which runs only after pairing or local-token bootstrap. The cookie has no Max-Age, so it is a session cookie. After the browser (or PWA/phone) restarts, localStorage still has the token and HTTP calls work through the header, but the cookie is gone. The WebSocket then connects without credentials and the server closes it with 4401 from any non-local address. The UI shows "Reconnecting…" forever and live updates never come. The cookie is also not HttpOnly (JS-set), has no Secure flag on HTTPS, and holds the same long-lived token that sits in localStorage, so any XSS exposes it.

**Suggested fix.** On module load, if a token exists, also (re)write the cookie. Add Secure when location.protocol is https and a long Max-Age. Better, have the backend set an HttpOnly SameSite=Strict cookie on pairing and send the token as the first WS message or a short-lived WS ticket, so the long-lived token is not JS-readable.

**Verifier.** api.js:10-13 loads the token from localStorage. bootstrapToken (129) returns inMemoryToken immediately without calling setStoredToken. The cookie is written only in setStoredToken (line 25) with no Max-Age, so it is a session cookie. The backend WS auth reads the cookie only (websocket.py:50). After a browser or phone restart, a remote paired client has the token in localStorage and no cookie, so the WS closes with 4401 and the UI stays on Reconnecting. Local clients are unaffected because they are allowed without a token.

**Implementation notes.** Minimal fix: on module load, if a token is found, re-write the cookie. Add Secure when location.protocol is https. Also consider a Max-Age. Pairing flow at api.js:110 and the 401 path at 187 also call setStoredToken. The HttpOnly or WS-ticket redesign is optional and larger.

## FE-04 — Sidebar says "Loading blocklists…" forever when no blocklists are downloaded

- **Kind:** ux · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 884 (line numbers refer to main@f79f4ce)

**Problem.** The text is `blocklistCount ? "Blocking N known bad domains" : "Loading blocklists…"`. blocklist_domains is 0 both while loading and when blocklists were never downloaded or the download failed. The dashboard and WebSocket status only carry the count. The user sees a permanent spinner-like message and no way to fix it. The accurate state is already known in Settings ("Blocklists haven't downloaded yet."). In the live demo, /blocklists returns domain_count 0 and sources [].

**Suggested fix.** Show "Blocklists not downloaded yet. Update in Settings" (a link/button to Settings) when status is loaded and the count is 0. Reserve "Loading…" for before the first /dashboard response, tracked with an explicit `loaded` flag. Optionally add blocklist state (ok/stale/never) and last-updated time to status.

## FE-05 — "Threats blocked today" is really all blocked DNS lookups, including ads and trackers

- **Kind:** ux · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 183 (line numbers refer to main@f79f4ce)

**Problem.** The Home fact, the report card (line 394) and the Activity panel all use traffic.blocked, which counts every blocked query. The Traffic page (line 317) correctly says "blocked threats and trackers", but Home and the printed report card say "threats". In the demo that is 163 of 726 lookups, which overstates danger and misleads a household. It also contradicts the Privacy page, which separates tracker from blocked counts. Pluralization is handled but the claim is wrong.

**Suggested fix.** Label it "Blocked lookups" or "ads, trackers and threats blocked". Ideally the backend splits blocked into threat vs tracker categories (it already has a category per domain) and Home shows "N threats and M trackers blocked". Use the same wording in the report card.

## FE-06 — Trust explanation never shows the base score or a total, so factors cannot add up to the number shown

- **Kind:** ux · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 296 (line numbers refer to main@f79f4ce)

**Problem.** The drawer prints only trust.reasons and shows device.trust_score from the device list, not trust.score. The factors for a typical trusted device (+8 +7 +5 +15 +10 = 45) only equal the displayed 95 once an unlisted base of 50 is added. The user sees five bonuses and a different number. The list score and the /trust score can also diverge, since the list value is the stored one. Cause of the "every device 50 in red" observation: a score of 50 falls in tone() < 65, so it is always rendered danger red, even though 50 is the neutral starting point (no evidence either way). The colour implies danger for devices that are simply new.

**Suggested fix.** Render "Starting point 50", then each signed factor, then "= score", using trust.factors, and use trust.score in the drawer header. Show a neutral colour for the unknown/neutral band (about 45-55 or while is_authorized===0) and add an accessible label such as "Trust 50 of 100, not enough information yet". Add a column header or tooltip on mobile.

## FE-07 — Device drawer shows the previous device's data and races on fast switching

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 241 (line numbers refer to main@f79f4ce)

**Problem.** DeviceDrawer is always mounted (device may be null), and the fetch effect never resets trust, traffic, policy or findings when device changes. It also has no cancelled flag. Opening device B briefly shows device A's trust reasons, policy toggles (editable and saveable against B's endpoint), findings and recent websites. If A's slower response lands after B's, A's data stays. Saving the policy then PUTs A's policy onto B. A failed fetch leaves stale data silently (.catch(() => {})). The `selected` object is a snapshot copy, so the header trust score, status and last_seen go stale while WebSocket snapshots update the list underneath.

**Suggested fix.** Render <DeviceDrawer key={device.id}> (or reset all state at the top of the effect). Add a cancelled flag. Store only selectedId and derive the device from data.devices so it stays live. Show error states instead of swallowing them.

**Verifier.** DeviceDrawer (App.jsx 241-262) is always mounted. The effect depends on [device] and never resets trust, traffic, policy or findings. There is no cancel guard, and the catches are empty. On device switch the old data stays visible until the new responses arrive, and a failed fetch leaves stale data. If the policy save uses the stale policy state against the new device's endpoint, that would be the worst case. The stale selected snapshot is also real.

**Implementation notes.** Use key={device?.id} or reset state at the top of the effect. Add a cancelled flag. Store selectedId and derive the device from data.devices. Check the policy-save handler uses the current device id.

## FE-08 — Drawer, report card and setup wizard have no focus management, Escape handling or focus restore

- **Kind:** accessibility · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `frontend/src/App.jsx` line 276 (line numbers refer to main@f79f4ce)

**Problem.** The drawer declares role=dialog aria-modal=true but does nothing to match. Focus stays on the opener behind the backdrop, Tab walks through the page underneath, Escape does nothing (no keydown handler exists anywhere in the frontend), and focus is not restored on close. The background is not inert and does not get aria-hidden. The close button is the first DOM child but is not focused on open. ReportCard (line 377) has the same problems. SetupWizard (line 446) is a full-screen blocking modal with no role=dialog, aria-modal or focus trap, so keyboard and screen-reader users can interact with the dashboard behind it. The pairing overlay in api.js does focus its input but has no trap either.

**Suggested fix.** Create a shared <Modal> using the native <dialog> element or a small focus-trap hook. It should move focus in on open, trap Tab, close on Escape, restore focus to the opener, set inert on the shell while open, and lock scroll. Use it for the drawer, report card and setup wizard. Add a test with userEvent.keyboard('{Escape}').

**Verifier.** There are no Escape or keydown handlers in the frontend. The drawer is declared as a modal dialog without focus handling, and the wizard and report card are the same. This is a real keyboard and screen-reader gap.

**Implementation notes.** A shared Modal or focus-trap hook covers all three. Existing tests may query these dialogs by role, so check App.test.jsx for compatibility. The pairing overlay in api.js is separate DOM and needs its own trap.

## FE-09 — Several mutations swallow failures or leave unhandled rejections

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `frontend/src/App.jsx` line 829 (line numbers refer to main@f79f4ce)

**Problem.** resolve() has no try/catch, so a failed PATCH on Resolve silently does nothing. Authorize/Block/Reset in the drawer (changeState, line 262) have no busy state or error. Double-clicks send duplicate requests and failures are unhandled rejections. "Create backup" (line 722) is an inline async with no busy state and no error. SetupWizard.finish (line 439) uses try/finally with no catch, so a failed POST /setup leaves the wizard stuck with no message. Bad input such as a bogus DNS upstream gives no feedback, which can strand a new user at first run. Many drawer GET failures are .catch(() => {}). Where errors are shown they are raw: `Scan failed: ${err.message}`, `Error: ${err.message}`, pairError and regenMessage show things like "Failed to fetch" or "Request failed (500)".

**Suggested fix.** Add one useAction(fn) hook that returns {run, busy, error} and shows a toast/inline error using friendlyError(). Wrap every mutation with it. In SetupWizard show field errors from err.fields and keep the form editable. Map network TypeErrors to "Can't reach Home Radar" in api.js.

**Verifier.** resolve() at App.jsx 829 has no try/catch, so a failed PATCH is an unhandled rejection with no feedback. SetupWizard.finish uses try/finally with no catch. Drawer GET failures are swallowed with .catch(() => {}). Raw err.message is shown in the scan failure path. Duplicate-click protection is missing on several mutations. actOnAlertDevice does have try/finally but no catch.

**Implementation notes.** Prioritise SetupWizard.finish (can block first-run) and resolve(). Map TypeError 'Failed to fetch' to a friendly message centrally in api.js.

## FE-10 — New alerts are not announced to assistive tech; live regions are mounted with their content

- **Kind:** accessibility · **Severity:** low · **Verification:** plausible · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 339 (line numbers refer to main@f79f4ce)

**Problem.** Fresh alerts are indicated only by a CSS class (colour/animation). The alert list and the Home attention list have no aria-live region. The only live region is the topbar scan result. In LiveView, the Investigation, BlockedRequest, WifiAttack and NightActivity panels each carry aria-live="polite" but are mounted together with their content. Live regions inserted already populated are often not announced, so the stepwise reveal is silent. Charts have role=img with a generic aria-label and no data (ActivityChart, HabitProfile), and trust, severity and state are conveyed by colour plus short text only. The nav badge has aria-label on a <b> without a role, which is not reliably announced.

**Suggested fix.** Keep one persistent visually-hidden <div role="status" aria-live="polite"> in the shell and write "New alert: {title}" into it for freshAlertIds. Move the Live view panels' aria-live to a persistent wrapper. Give charts a text summary ("Peak hour 3 PM: 120 lookups, 14 blocked") or a hidden table.

**Verifier.** Fresh alerts are indicated only by a CSS class and there is no persistent live region for them. That much is visible in the code. Whether live regions mounted with content are announced is screen-reader dependent, so I could not demonstrate silence. The chart aria-labels are generic.

**Implementation notes.** A persistent visually-hidden role=status region in the shell is cheap. Reduce to low severity since it is an enhancement without a demonstrable regression.

## FE-11 — deviceName falls back to the vendor string, so phones show as "Private / randomized MAC" and mobile truncates it

- **Kind:** ux · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `frontend/src/insights.js` line 89 (line numbers refer to main@f79f4ce)

**Problem.** deviceName() returns hostname || model || vendor. The backend sets vendor = "Private / randomized MAC" for randomized addresses (backend/discovery/oui_lookup.py:78), so unnamed phones and laptops are labelled with that string everywhere: list, drawer title, map, report, bedtime. On mobile, .device-main strong is white-space:nowrap with an ellipsis (styles.css:255), giving "Private / randomiz…" with no way to read the rest. Two such devices are indistinguishable. The mobile row also hides the trust score and last-seen (styles.css:539), so the row carries almost nothing beyond the name.

**Suggested fix.** Name by type plus a short MAC tail when there is no hostname (e.g. "Phone (…9C:41)" or "Private-address phone"), and treat "Private / randomized MAC" as no vendor. On phones allow the name to wrap to 2 lines (-webkit-line-clamp) and show the trust score inline in the subtitle.

## FE-12 — Home page shows grade A / "Your home is protected" before data loads or when the backend is unreachable

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 155 (line numbers refer to main@f79f4ce)

**Problem.** score defaults to `status.security_score ?? 100`, letterGrade treats non-finite as 100, and alerts default to []. The initial state is status: {}. Until the first /dashboard response, or permanently if it fails (load() only sets connected false), Home renders a green A grade, "0 devices protected" and "Nothing needs you". For a security product, an unreachable appliance should never look perfect. The same default is used in ReportCard.

**Suggested fix.** Track `loaded`/`error`. Render a skeleton while loading and a clear "Can't reach Home Radar" banner with Retry on failure. Pass score=null to GradeMark and show "—".

**Verifier.** The initial state is status: {} and alerts: undefined. Home defaults score with ?? 100 and letterGrade treats non-finite as 100, so before the first response, or if /dashboard fails (load() only sets connected false), a green A grade and 'Nothing needs you' render. Unreachable or loading states should not look perfect for a security product.

**Implementation notes.** data.alerts === undefined is already used as a not-yet-loaded sentinel at the alerts effect, so a loaded flag can reuse it. Update tests that assume the default A grade.

## FE-13 — timeAgo accepts invalid and future dates: "NaNd ago", and clock skew shows "just now"

- **Kind:** bug · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `frontend/src/LiveView.jsx` line 36 (line numbers refer to main@f79f4ce)

**Problem.** There is no isNaN guard, so an unparseable value renders "NaNd ago" (for example the naive SQLite format on browsers that cannot parse it). Negative differences are clamped to 0, so a future timestamp (clock drift between appliance and phone) shows "just now" indefinitely. It never re-renders on its own, and relative times only refresh when a snapshot arrives. Beyond a day it jumps to days with no absolute date, and is hard-coded en-US wording.

**Suggested fix.** Return "unknown" for NaN. Use Intl.RelativeTimeFormat and a shared tick to refresh. For differences over 7 days show the absolute date. Add unit tests (only api/insights have any, and timeAgo has none).

**Verifier.** LiveView.jsx 36-43: new Date(value).getTime() on an unparseable string gives NaN. Math.max(0, NaN) is NaN, every comparison is false, and the function reaches the last line and returns 'NaNd ago'. Future dates are clamped to 0 and show 'just now'. No unit tests exist for timeAgo. API timestamps are ISO with offset today, so impact is latent.

**Implementation notes.** Add an isNaN guard returning 'unknown'. Other timeAgo-like helpers may exist in App.jsx and insights.js, so grep for duplicates.

## FE-14 — App.jsx is a 910-line monolith with 13 components, inline data fetching and no linting in CI

- **Kind:** quality · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** large
- **Where:** `frontend/src/App.jsx` line 1 (line numbers refer to main@f79f4ce)

**Problem.** One file holds the shell, routing, WebSocket lifecycle, nine pages and modals, and a 190-line Settings component with 25 useState calls. Fetch/state logic is duplicated and untyped. Only vitest runs in CI, since the workflows have no ESLint or type check, so missing hook deps and unused vars (setStoredToken is imported but only used in Settings) can slip through. The App.test.jsx mocks ./api entirely, so api.js token and WebSocket behaviour is covered only by api.test.js. SW and manifest are untested.

**Suggested fix.** Split into src/pages/{Overview,Devices,Alerts,Traffic,Settings}.jsx, src/components/{DeviceDrawer,DeviceRow,ReportCard,SetupWizard,Modal,Notice,charts}.jsx, src/hooks/{useDashboard,useDashboardSocket,useAction}.js, src/lib/{format,time}.js. Break Settings into sections (HouseholdForm, ProtectionCard, PairingCard, SystemCard, DemoCard). Add ESLint (react-hooks, jsx-a11y) and optionally JSDoc/TS checking to CI. Consider code-splitting Settings/ReportCard/demo.js with React.lazy.

## FE-15 — demo.js is statically imported into every production bundle; main bundle is a single chunk

- **Kind:** performance · **Severity:** low · **Verification:** refuted · **Effort:** small
- **Where:** `frontend/src/api.js` line 1 (line numbers refer to main@f79f4ce)

**Problem.** api.js imports handleDemoApi and demoDashboardSocket unconditionally, so mock devices, alerts and the demo router ship to every real appliance even though VITE_DEMO_MODE is a build-time constant. The whole app is one 287 KB chunk (88 KB gzip) with no lazy loading. This is acceptable on a LAN, but it matters for the Android/iOS webview and the Pi/kiosk hardware.

**Suggested fix.** Use `if (import.meta.env.VITE_DEMO_MODE === 'true') { const m = await import('./demo.js') ... }` so it tree-shakes out. Lazy-load ReportCard, Settings and LiveView.

**Verifier.** The production dist bundle contains no demo data: grep finds 0 occurrences of 'demo@example.com' and 'Demo Home' in dist/assets/index-*.js. VITE_DEMO_MODE is constant-folded at build time and the demo module is tree-shaken out. The only remaining claim is the 287 KB single chunk, which is an acceptable LAN size. api.js:1 is a static import, but it does not ship demo content in non-demo builds.

**Implementation notes.** Drop the demo-bundling claim. Code-splitting is optional polish only.

## FE-16 — Service worker and HTTP caching: no Cache-Control on index.html/sw.js/assets, cached shell served for any navigation failure

- **Kind:** reliability · **Severity:** low · **Verification:** refuted · **Effort:** small
- **Where:** `frontend/public/sw.js` line 283 (line numbers refer to main@f79f4ce)

**Problem.** The SW is correct on the main point: it never touches API calls, and it is network-first. Gaps: (1) backend static serving (backend/main.py:230) sends no Cache-Control, so browsers may heuristically cache index.html (Last-Modified based). After an update the stale HTML can reference deleted hashed assets until the SW refreshes. Hashed assets are also not marked immutable. (2) install does skipWaiting and activate does clients.claim, so an open tab keeps old JS but drops to new cache, with no "update available" prompt. (3) The catch branch serves the cached shell for any fetch failure, including a reachable-but-erroring server. (4) cache.put is not awaited or waitUntil'd, and quota errors are unhandled. (5) CORE_ASSETS uses addAll (all-or-nothing), so one 404 icon breaks install silently. (6) /backups/* downloads are not matched, which is fine.

**Suggested fix.** Serve index.html and sw.js with `Cache-Control: no-cache` and /assets/* with `public, max-age=31536000, immutable`. Add a small "New version available, reload" toast via registration.onupdatefound and a controllerchange listener. Wrap cache.put in event.waitUntil with a catch.

**Verifier.** The headline premise is wrong. backend/security.py:138 sets Cache-Control: no-store on responses, and curl on localhost:8000/ returns cache-control: no-store, so there is no heuristic caching of index.html. Hashed assets are also served no-store (never cached by the browser), which is the opposite issue. The SW sub-points (addAll all-or-nothing at sw.js:23, un-awaited cache.put at sw.js:64, no update prompt) are real but minor hardening.

**Implementation notes.** If anything, assets/* could be given long-lived immutable caching to speed up Pi and kiosk loads. Make the middleware skip /assets/. Wrap cache.put in event.waitUntil with a catch. Treat the rest as optional.

## FE-17 — Browser notifications ignore the user's notifications_enabled setting and can flood

- **Kind:** bug · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 794 (line numbers refer to main@f79f4ce)

**Problem.** The code fires `new Notification` for every new alert whenever the browser permission is granted. It never reads the notifications_enabled setting that the Settings page and wizard offer, so the toggle does nothing once permission is granted. There is no batching, so 25 alerts arriving after a reconnect creates 25 notifications. There is no tag for dedupe and no onclick to focus the app. Notifications only fire while the page is open, which Settings says ("while this page is open") but the wizard text does not make clear.

**Suggested fix.** Load notifications_enabled once and gate on it. Cap to one summary notification when more than 2 alerts are new. Set `tag: alert.id` and focus the window on click.

**Verifier.** The Notification block in the alerts effect (App.jsx ~795) checks only Notification.permission. The notifications_enabled setting is read only to request permission (line 566) and is otherwise never consulted, so turning it off after granting has no effect. There is no batching and no tag, so a reconnect with many new alerts fires one notification per alert. The first load is guarded by alertsInitialized.

**Implementation notes.** Fetch /settings once, or share the value from Settings via state, and gate on it. Add a cap and a tag to the Notification options.

## FE-18 — Hard-coded investigation text can be wrong; NightActivity highlights the browser's local hour

- **Kind:** ux · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `frontend/src/LiveView.jsx` line 165 (line numbers refer to main@f79f4ce)

**Problem.** Investigation's step "First seen" always says "It hasn't been on this network before.", even for a long-known device selected from the map. NightActivity computes `hour` with new Date(alert.created_at).getHours() in the viewer's time zone. The habit profile hours come from the appliance, so a phone in another time zone, or a server using UTC, highlights the wrong bar. Settings.jsx/bedtime clock strings are likewise naive server-local "HH:MM" displayed as-is, with no time-zone indication.

**Suggested fix.** Make the First seen detail conditional on how recent first_seen is. Have the backend return the current habit hour (or its UTC offset) and use that to highlight. Show the appliance time zone next to bedtime fields.

## FE-19 — Device search matches JSON keys and unrelated fields; Overview checks never refresh

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 225 (line numbers refer to main@f79f4ce)

**Problem.** The filter is JSON.stringify(device).toLowerCase().includes(query), so searching "ip", "trust", "mac", "demo" or "true" matches every device through key names. The hint says name, IP, MAC, vendor or type. The result count and empty state echo that. useHouseholdChecks refetches bedtime and vulnerabilities only when devices.length changes, so Bedtime and Security checks go stale (e.g. a bedtime just saved in the drawer does not appear on Home until the count changes), and errors are masked as null ("Checking…" forever). Privacy keeps the old period's report while loading a new period. Overview shows alerts.length (capped to 25 by the snapshot) in "Review N alerts" while the headline uses open_alert_count.

**Suggested fix.** Filter on a pre-built haystack of name/hostname, vendor, model, ip, mac and type only. Refetch checks on page focus and after policy saves. Show a retry state on error. Use status.open_alert_count in the CTA.

## FE-20 — Backup download is a plain link with no auth header, and backup creation has no feedback

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 722 (line numbers refer to main@f79f4ce)

**Problem.** The "Download latest" anchor points at /backups/<name> and relies entirely on the cookie from FE-03. With a header-only session (restored from localStorage, mobile webview, VITE_API_ROOT on a different origin) the link returns 401 and shows raw JSON. It also ignores API_ROOT. "Create backup" gives no confirmation or error.

**Suggested fix.** Fetch the file via api() as a blob and trigger the download with an object URL. Show success/failure text and disable the button while creating.

## FE-21 — Tests mock api and dashboardSocket completely, so the highest-risk logic is untested

- **Kind:** test-gap · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `frontend/src/App.test.jsx` line 10 (line numbers refer to main@f79f4ce)

**Problem.** No test covers WebSocket lifecycle and reconnect, the fresh-alert timer (FE-01), 401 re-pairing and cookie restore (FE-03), focus and keyboard behaviour (FE-08), the service worker, inject-sw-precache.mjs, timeAgo or the mobile layout. The two confirmed bugs above pass the existing 94 tests. There is also no jsx-a11y or axe check.

**Suggested fix.** Add tests for the cases above (a ready probe exists at (scratch reproduction script)). Add vitest-axe, and a Playwright smoke test for drawer focus and the SW update flow.

