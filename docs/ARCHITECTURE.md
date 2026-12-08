# Architecture (2.0)

## Overview

Home Radar is one Python process (FastAPI + Uvicorn) running on a spare machine on the
family's LAN. The same process serves the REST API, the live WebSocket, the built React
dashboard, the kiosk page, and (in a background thread) the DNS proxy. State lives in a
single SQLite file.

It never sits inline between devices and the router. It discovers devices passively and
actively, and it answers DNS for the LAN, but the internet keeps working if Home Radar
is unplugged.

```
backend/      FastAPI app, DNS proxy, discovery, monitors, SQLite data layer
frontend/     React 19 + Vite dashboard (built into frontend/dist and served by the backend)
kiosk/        Static status page, mounted at /kiosk when present
mobile/       Native iOS and Android companion apps (see mobile/CONTRACT.md)
desktop/      Electron packaging of the appliance
tests/        Backend pytest suite          e2e/   Playwright tests
docker/ deploy/ iso/ scripts/               Packaging and install paths
```

## Backend module map

```
backend/
├── main.py              App object, lifespan, background loops, DNS/traffic threads, mDNS advert
├── config.py            Environment-driven settings (docs/CONFIGURATION.md)
├── security.py          ApplianceSecurityMiddleware: local-vs-remote trust, token check,
│                        security headers, demo-mode limits
├── pairing.py           Management token, six-digit pairing codes, lockout, require_token
├── services.py          Process-wide objects: the BlocklistManager and the running DNSProxy
├── maintenance.py       Retention pruning, verified SQLite backups, health report
├── runtime_helpers.py   Packaged-desktop helpers (parent watchdog, missing-frontend warning)
├── tls.py               Shared TLS context for outbound HTTPS
├── activity.py          record_event(): the one writer for the household activity log
├── family.py            People, device assignment, timed pauses, weekly bedtimes
├── quarantine.py        Approve-before-access quarantine and guest passes
├── timeline.py          Merged activity feed, weekly summary, impact numbers
├── privacy.py           Outside-connection inventory, history deletion, data export
├── protection.py        Protection coverage, setup guidance, DNS self-test
├── api/                 One APIRouter per domain (below) + websocket.py + deps.py
├── dns/                 Proxy and the decision pipeline (below)
├── discovery/           LAN discovery, fingerprinting, OUI vendor table (below)
├── monitor/             internet_health, router_checkup, traffic_analyzer, trust_scoring,
│                        exposure_audit, anomaly_detection, habits, threat_intel, cisa_kev
├── insights/            trackers, bedtime, vulnerabilities, demo_household, kev_sample
├── alerts/              email_digest, smtp_settings, digest_scheduler
└── db/                  schema.sql + models.py (data access and additive migration)
```

### API routers (`backend/api/`)

`routes.py` contains no endpoints. It only combines the domain routers into the single
`router` that `main.py` mounts. FastAPI matches in registration order, so the include
order in `routes.py` is part of the API's behaviour; new routers go at the end.
`deps.py` holds shared dependencies. Write endpoints depend on `pairing.require_token`.

| Module | Paths |
| --- | --- |
| `system_routes` | `/status`, `/health`, `/dashboard` |
| `device_routes` | `/devices`, `/devices/{id}` (authorization, traffic, habits, trust, policy, findings), `/habits/summary`, `/inventory/summary` |
| `alert_routes` | `/alerts` |
| `traffic_routes` | `/traffic`, `/traffic/summary`, `/traffic/observe` |
| `trust_routes` | `/trust/recalculate`, `/findings`, `/audit` |
| `dns_routes` | `/blocklists`, `/blocklists/update`, `/dns/stats`, `/dns/cache/clear` |
| `threat_intel_routes` | `/threat-intel/cisa-kev` |
| `settings_routes` | `/settings`, `/setup` |
| `backup_routes` | `/backups` |
| `digest_routes` | `/digest/preview`, `/digest/send` |
| `scan_routes` | `/scan` |
| `pairing_routes` | `/pair/start`, `/pair/status`, `/pair/claim`, `/pair/local-token`, `/pair/regenerate` |
| `demo_routes` | `/demo/simulate-attack` |
| `protection_status_routes` | `/protection/status`, `/protection/setup`, `/protection/self-test` |
| `health_routes` | `/internet-health/status`, `/history`, `/outages`, `/check` |
| `router_checkup_routes` | `/router-checkup` |
| `privacy_routes` | `/privacy/connections`, `/privacy/retention`, `/privacy/delete-history/request`, `/privacy/delete-history`, `/privacy/export` (the whole router requires the token) |
| `safesearch_routes` | `/dns/safesearch`, `/devices/{id}/dns/safesearch` |
| `bypass_routes` | `/dns/bypass` |
| `protection_routes` | `/dns/check`, `/dns/allow` |
| `email_routes` | `/settings/email`, `/settings/email/test`, `/settings/digest-schedule` |
| `timeline_routes` | `/timeline`, `/timeline/weekly-summary`, `/impact` |
| `quarantine_routes` | `/settings/quarantine`, `/quarantine/devices`, `/devices/{id}/guest-pass` |
| `family_routes` | `/people` (CRUD, devices, pause, summary, schedule), `/devices/{id}/pause` |

Two routers are mounted directly by `main.py`: `insights_routes` (`/bedtime`,
`/privacy/report`, `/devices/{id}/privacy`, `/vulnerabilities`,
`/devices/{id}/vulnerabilities`, `/demo/household-activity`) and `websocket` (`/ws`,
authenticated dashboard snapshots; a rejected token closes with code 4401).

### DNS (`backend/dns/`)

| Module | Role |
| --- | --- |
| `proxy.py` | `DNSProxy`: UDP and TCP listeners, a 32-worker thread pool, upstream forwarding, custom local records, logging |
| `decision.py` | `decide(QueryContext) -> Decision`: the single ordered answer for every lookup |
| `categories.py` | The `block_category` vocabulary |
| `policy.py` | Per-device policy: custom domains, quiet hours, weekly schedules, timed pauses, household timezone |
| `allowlist.py` | Household and per-device "always allow" entries (in memory, expiry checked per lookup) |
| `bypass.py` | Encrypted-DNS / Private Relay canaries, public resolver names, bypass detection |
| `blocklists.py` | `BlocklistManager`: parse, match (exact and parent domain), persist, safe HTTPS updates |
| `safesearch.py` | SafeSearch and YouTube Restricted Mode via CNAME rewrite |
| `cache.py` | Thread-safe TTL-aware response cache |

**Decision order** (first stage with an opinion wins):

1. Device blocked by the household (`is_authorized == 2`) -> block, `policy`.
   1b. New device waiting for approval (from `backend/quarantine.py`) -> block, `quarantine`.
2. Internet paused for the device (hard switch or timed pause) -> block, `policy`. Nothing overrides this.
3. Device's own allowed domains -> override.
4. Household allowlist -> override.
5. Device's own blocked domains -> block, `policy`.
6. Scheduled quiet hours / bedtime -> block, `policy`.
7. Bypass canaries and public encrypted-DNS resolvers -> block, `bypass`.
8. Block lists -> block with the list's category.
9. SafeSearch / YouTube Restricted Mode -> rewrite.
10. Otherwise -> allow.

An override (3-4) cancels stages 5-8, except that a `threat` list hit is only allowed
when the allowlist entry is `threat_confirmed`. The bypass and safesearch stages and the
household allowlist are imported lazily, so a missing optional module never breaks DNS.
The proxy currently passes one block source, the community blocklist, whose hits are
categorised `ads_trackers`.

**Categories** (`categories.py`): `threat`, `ads_trackers`, `adult`, `gambling`,
`social`, `gaming`, `streaming`, `policy`, `quarantine`, `bypass`. Only `threat` means
something dangerous was stopped; everything else is a household choice and is never
counted or described as a threat. Allowed lookups store `NULL`.

### Request flow: one DNS query

```mermaid
flowchart TD
    C[Device on the LAN] -->|UDP or TCP query| P[DNSProxy._process]
    P --> L{Client on a local network?}
    L -- no --> R1[REFUSED]
    L -- yes --> Q[inspect_query: parse name and type]
    Q -- malformed --> R2[FORMERR]
    Q --> CTX[Load from SQLite: device by IP, device policy,<br/>settings, quarantine.dns_decision]
    CTX -- database error --> R3[SERVFAIL]
    CTX --> D[decision.decide QueryContext]
    D -- stage raised --> FO[Fail open: plain allow, logged]
    D -- block --> NX[NXDOMAIN]
    D -- rewrite --> SS[safesearch.answer: CNAME to the safe host]
    D -- allow --> CU{Custom local DNS record?}
    FO --> CU
    SS -- cannot answer --> CU
    CU -- yes --> CR[Answer from custom_dns_records]
    CU -- no --> CA{Cache hit?}
    CA -- yes --> RESP[Response]
    CA -- no --> UP[Forward to upstream resolvers, cache the answer]
    UP -- all upstreams failed --> R4[SERVFAIL]
    UP --> RESP
    CR --> RESP
    SS --> RESP
    NX --> REC
    RESP --> REC[_record: traffic_logs row with block_category,<br/>bypass.detect, alert only for threat blocks]
    REC --> C
```

Blocks answer `NXDOMAIN` rather than `REFUSED`, because `REFUSED` makes many clients
retry the router's secondary DNS and skip bedtime and pauses. Recording runs after the
response is chosen; a failed write never changes the answer.

### Discovery (`backend/discovery/`)

1. `arp_scanner.py` actively finds LAN hosts and MAC addresses.
2. `neighbor_scanner.py` reads the OS ARP/neighbor cache (no-root fallback).
3. `mdns_scanner.py` browses DNS-SD services; `ssdp_scanner.py` sends a UPnP search.
4. `scan_runner.py` merges all sources by IP and MAC, fingerprints hosts, persists
   them and creates first-seen alerts (worded by `quarantine.new_device_alert_text`).
   Inserting a new device in `db/models.py` calls `quarantine.on_new_device`.
5. `device_fingerprint.py` with `classifier_data.py` scores vendor, name/model, port,
   mDNS and SSDP evidence and stores the winning type, confidence and evidence.
   `port_scanner.py` supplies open ports.
6. `naming.py` picks a friendly name (Cast/SSDP/AirPlay, then mDNS, then a validated hostname).
7. `oui_lookup.py` resolves MAC vendors fully offline from the bundled table
   `backend/discovery/data/oui_vendors.json` (6-hex-digit OUI -> vendor), loaded lazily
   once under a lock, with a small built-in table of consumer brands taking priority.
   It also detects randomized (locally administered) MACs.
   `backend/discovery/oui_data/mac-vendors.txt` is the text-format source table kept
   alongside it; the lookup code reads only the JSON file.
   `python -m backend.main --lookup-oui <mac>` is the packaged-build self check.

### Family, quarantine, timeline, activity

- **`family.py`**: a person owns devices (`devices.person_id`). Everything a person
  does to their devices goes through `apply_person_settings_to_devices`, which writes the
  existing `device_policies` rows. Timed pauses store a UTC `paused_until` that the DNS
  policy compares at decision time, so expiry needs no background job.
- **`quarantine.py`**: household setting `quarantine_mode` = `off` | `block` |
  `guest_limited`, default `off`. It only affects devices first seen after it is turned
  on; known devices, the appliance and the gateway are never quarantined, and switching
  back to `off` releases everything. An unexpired guest pass lifts quarantine temporarily.
- **`activity.py`**: `record_event()` inserts into `events` with a plain-English
  `detail` and optional JSON `meta`. Family, quarantine and other features log through it.
- **`timeline.py`**: merges `events`, `alerts`, `traffic_logs` rows with
  `block_category = 'threat'` (one item per device per hour) and notable `trust_scores`
  changes into one cursor-paginated feed, plus the weekly summary and impact numbers.

### Internet health (`monitor/internet_health.py`)

Each pass probes the default gateway, the upstream DNS servers and (optionally) a small
HTTPS URL, and stores one `health_samples` row. An outage opens after two bad samples in
a row and produces one info alert when it ends. A slowdown needs three slow samples and
alerts only if it lasted long enough. Causes are classified as `gateway`, `isp`, `dns`
or `slow`.

### Privacy (`privacy.py`, `api/privacy_routes.py`)

Lists every outside connection the appliance can make, exposes retention settings
(traffic, alert and health days), deletes history through a two-step request/confirm
token, and exports data as JSON or a CSV zip with secret settings removed. Every
endpoint requires the token.

### Weekly digest (`alerts/`)

`email_digest.py` builds the message, `smtp_settings.py` stores mail settings, and
`digest_scheduler.py` decides when to send. Delivery is at-most-once per scheduled
moment: the moment is claimed in `settings` before sending. A failed send releases the
claim, records `digest_last_error`, and retries no sooner than one hour later.

## Background work (`backend/main.py`)

The lifespan handler runs `init_db()`, prints a first-run pairing code if setup is not
complete, then starts these asyncio tasks. Each catches and logs its own exceptions.

| Loop | Does | Interval |
| --- | --- | --- |
| `_discovery_loop` | `run_discovery_scan` | `HOMERADAR_ARP_SCAN_INTERVAL`, default 60 s |
| `_trust_loop` | `exposure_audit.audit_all`, `trust_scoring.recalculate_all` | `HOMERADAR_TRUST_SCORE_INTERVAL`, default 300 s |
| `_blocklist_loop` | `blocklists.update` when auto-update and URLs are configured | `HOMERADAR_BLOCKLIST_UPDATE_HOURS`, default 24 h |
| `_maintenance_loop` | `cleanup_database`, `quarantine.expire_guest_passes`, `backup_if_due` | `HOMERADAR_MAINTENANCE_INTERVAL`, default 3600 s, minimum 300 s |
| `_digest_loop` | `digest_scheduler.tick` | 300 s |
| `_health_loop` | `run_health_check`; sleeps first; only when `HOMERADAR_HEALTH_CHECK_ENABLED` | `HOMERADAR_HEALTH_CHECK_INTERVAL`, default 60 s, minimum 10 s |

Also started there:

- `homeradar-dns` thread: `DNSProxy.serve_forever` (when DNS is enabled).
- `homeradar-traffic` thread: `PassiveTrafficMonitor.run` (when the traffic monitor is enabled).
- An mDNS `_http._tcp` advertisement, "HomeRadar on <host>", so the phone apps can find the appliance.

Shutdown cancels the tasks, stops both threads and removes the advertisement.

Static mounts: `/kiosk` if the directory exists, and `/` for `frontend/dist`. CORS is
off unless `HOMERADAR_CORS_ORIGINS` is set.

## Data model

One SQLite file. `backend/db/schema.sql` creates the tables; `models.init_db()` then
applies additive migrations (guarded `ALTER TABLE ... ADD COLUMN`), so older databases
upgrade in place without losing inventory or authorization state.

Carried over: `devices`, `events`, `alerts`, `traffic_logs`, `trust_scores`, `settings`,
`threat_cache`, `blocklist_metadata`, `cisa_kev`, `behavior_baselines`,
`device_policies`, `exposure_findings`, `device_habits`.

2.0 additions:

| Addition | Where | Purpose |
| --- | --- | --- |
| `people` | `models.py` | Family profiles: name, emoji, color, role (`kid`/`teen`/`adult`/`guest`), school-night and weekend bedtime windows, `paused_until` |
| `devices.person_id` | `models.py` | Assigns a device to a person |
| `device_policies` columns | `models.py` | `school_start/end`, `weekend_start/end`, `paused_until`, `pause_source`, `schedule_source` |
| `device_quarantine` | `schema.sql` | `quarantined`, `quarantined_at`, `guest_pass_until` per device |
| `health_samples` | `schema.sql` | One row per health pass: gateway, DNS and HTTPS reachability and latency |
| `health_outages` | `schema.sql` | `kind` (`outage`/`slowdown`), `cause`, start, end, linked `alert_id` |
| `traffic_logs.block_category` | both | Why a lookup was blocked; `NULL` when allowed |
| `events.meta` | `models.py` | Optional JSON for structured activity fields |
| `device_safesearch_overrides` | `schema.sql` | Per-device SafeSearch / YouTube override; `NULL` follows the household |
| `dns_allowlist` | `schema.sql` | Household or device allow entries with `expires_at` and `threat_confirmed` |
| Discovery columns on `devices` | `models.py` | `friendly_name`, `name_source`, `mac_randomized`, `brand`, `product_family`, `last_fingerprinted_at` |

New indexes cover `events(created_at)`, `events(event_type, created_at)`,
`alerts(created_at)`, `trust_scores(created_at)`,
`traffic_logs(block_category, created_at)` and `devices(person_id)`.

## Frontend (`frontend/src/`)

React 19 built with Vite, tested with Vitest. There is no router library: `App.jsx`
keeps the current page in state.

```
main.jsx            Mounts <App>, imports styles/index.css and accessibility.css,
                    initialises the theme, registers the service worker (public/sw.js)
App.jsx             App shell: /dashboard load + live socket, page switching, demo story,
                    alert notifications, sidebar/top bar, device drawer, report, setup
api.js              fetch wrapper, token storage and cookie, pairing, dashboard socket
demo.js             Demo-mode API and socket stand-ins
insights.js         Grade and clock helpers        icons.jsx   Icon set
pages/              One file per screen: Overview, LiveView, Devices, DeviceDrawer, Alerts,
                    Timeline, Protection, Privacy, Traffic, InternetHealth, ReportCard,
                    SetupWizard
pages/settings/     Settings.jsx plus its sections (Household, Phones, Presentation,
                    Protection, ProtectionControls, DnsSettings, CustomDnsEditor,
                    ThisComputer, WeeklyEmail), SettingsGroup, SaveStatus,
                    useSettingsForm.js, customDns.js
components/         Shared pieces: Modal, Toast, Notice, InfoTip, MoreMenu, ThemeToggle,
                    LanguagePicker, DeviceRow, GradeMark, charts, and the device, bedtime,
                    privacy, protection and summary cards
hooks/              useDashboardSocket (one socket, jittered backoff, re-pair on 4401),
                    useAlertTracking (fresh-alert highlight, aria-live text, notifications),
                    useHouseholdChecks (bedtime and vulnerability data for Home)
lib/                i18n, nav, format, time, status, theme, glossary, and API wrappers
                    dnsApi, protectionApi, timelineApi
styles/             CSS partials
i18n/es/            Spanish dictionaries
```

**Navigation.** `lib/nav.js` defines `NAV`, used by the desktop sidebar and the phone
bottom bar. Items marked `more` (What happened, Protection, Privacy, Traffic, Internet
health, Settings) move into the phone "More" sheet (`components/MoreMenu.jsx`).

**Data flow.** The shell loads `/dashboard` once, then merges `/ws` snapshots over it.
Pages that own their data (Protection, Privacy, Timeline, Internet health, Settings)
call the API themselves through `api.js` or the `lib/*Api.js` wrappers.

**Styles.** `styles/index.css` only `@import`s partials: `tokens`, `base`, `controls`,
`layout`, `components`, then one per screen or feature (`overview`, `devices`, `drawer`,
`alerts`, `traffic`, `household`, `privacy`, `settings`, `setup`, `live`, `report`,
`toast`, `modal`, `protection`, `health`, `timeline`, `protection-controls`). The import
order is load-bearing: later partials win at equal specificity, and each partial keeps
its narrow-screen rules at its end.

**i18n.** `lib/i18n.js` is gettext-style: strings are keyed by their English text, so
`t("Devices")` returns the Spanish entry or falls back to the English itself, with
`{name}` placeholders. English has no dictionary. Spanish lives in one file per area
under `src/i18n/es/` (`alerts`, `common`, `devices`, `glossary`, `insights`, `live`,
`overview`, `protection-controls`, `report`, `settings`, `setup`, `shell`, `timeline`),
all loaded eagerly with `import.meta.glob` and merged. The language comes from
`localStorage` (`homeradar-language`), then the browser language; `useLanguage()` in the
shell re-renders the app when it changes.

## Why passive + DNS proxy, not inline

Bridge or router mode would give deeper visibility, but any Home Radar crash would then
take the family's internet down. Passive discovery plus being the LAN's DNS server gives
most of the same visibility (every device, every lookup) with a mild failure mode: if
the proxy dies, clients fall back to another DNS server after a timeout and nothing else
breaks. The same principle applies inside the proxy: a bug in a decision stage fails
open to plain resolution and is logged.
