# Architecture (2.0)

## Overview

Home Radar is one Python process (FastAPI + Uvicorn) running on a spare machine on the
family's LAN. The same process serves the REST API, the live WebSocket, the built React
dashboard, the kiosk page, and (in a background thread) the DNS proxy. State lives in a
single SQLite file.

It never sits inline between devices and the router: no web page, video or file passes
through it. It discovers devices passively and actively, and it answers DNS for the LAN.
That is a real dependency: setup leaves the second DNS box empty (a second server lets
devices skip Home Radar), so when Home Radar is off, connections that are already open carry
on, but devices that use it cannot open websites by name. Recovery is to start it again or
put the router's old DNS setting back; see
[TROUBLESHOOTING.md](TROUBLESHOOTING.md#the-appliance-died-and-the-household-has-no-dns-rollback).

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
├── security.py          ApplianceSecurityMiddleware: Host allow-list (421), loopback trust
│                        (Origin must match Host, no proxy headers), token check, security
│                        headers, demo-mode allow-list, token redaction in logs
├── pairing.py           Management token, six-digit pairing codes, per-IP and global
│                        lockout, require_token
├── features/            One file per feature: its tables, addresses and roles, hooks and
│                        jobs (docs/ADDING_A_FEATURE.md); core.py describes the older parts
├── jobs.py              Repeating background work that feature files ask for
├── services.py          Process-wide objects: BlocklistManager, CategoryManager, running DNSProxy
├── maintenance.py       Retention pruning, atomic verified backups and restore, health report
├── runtime_helpers.py   Packaged-desktop helpers (parent watchdog, missing-frontend warning)
├── tls.py               Shared TLS context for outbound HTTPS
├── activity.py          record_event(): the one writer for the household activity log
├── person_state.py      internet_state(): is somebody's internet on right now, and why not
├── mdns_advert.py       The name on the network under which phones find the appliance
├── family.py            People, device assignment, timed pauses, weekly bedtimes
├── quarantine.py        Approve-before-access quarantine and guest passes
├── timeline.py          Merged activity feed, weekly summary, impact numbers
├── privacy.py           Outside-connection inventory, history deletion, data export
├── protection.py        Protection coverage, setup guidance, DNS self-test
├── api/                 One APIRouter per domain (below) + websocket.py, hardening.py, deps.py
├── dns/                 Proxy and the decision pipeline (below)
├── discovery/           LAN discovery, fingerprinting, OUI vendor table (below)
├── monitor/             address_guard, lan_access, internet_health, router_checkup, traffic_analyzer, trust_scoring,
│                        household_grade, blocklist_status, exposure_audit,
│                        anomaly_detection, habits, threat_intel, cisa_kev
├── insights/            trackers, bedtime, vulnerabilities, naming, demo_household, demo_activity, kev_sample
├── alerts/              email_digest, digest_spanish, smtp_settings, digest_scheduler
└── db/                  schema.sql, models.py (data access), migrations.py (PRAGMA
                         user_version), blockstats.py (threat/tracker/other),
                         lifetime.py (totals that outlive the history), timeutil.py
```

### API routers (`backend/api/`)

`routes.py` contains no endpoints. It only combines the domain routers into the single
`router` that `main.py` mounts. FastAPI matches in registration order, so the include
order in `routes.py` is part of the API's behaviour; new routers go at the end.
`deps.py` holds shared dependencies. Write endpoints depend on `pairing.require_token`,
so they need the token even from the appliance's own screen. Who may use an address is a
role (`public`, `home`, `viewer`, `parent`) that a file in `backend/features/` declares;
`security.py` builds its table from those and from the app's own routes, and an address
without a role needs the token. `tests/test_trust_boundary_review.py` enumerates every
route and fails if one is outside that boundary. `hardening.py` adds the
256 KB body limit (413), the `error: {code, message}` envelope and the
`X-HomeRadar-API-Version` header. The OpenAPI and docs endpoints are switched off.

| Module | Paths |
| --- | --- |
| `system_routes` | `/status`, `/health`, `/dashboard` |
| `device_routes` | `/devices`, `/devices/{id}` (authorization, name, traffic, habits, trust, policy, findings, audit), `/habits/summary`, `/inventory/summary` |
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
| `scores_routes` | `/scores/household` |
| `protection_status_routes` | `/protection/status`, `/protection/setup`, `/protection/self-test`, `/protection/address/confirm`, `/protection/address/reserved` |
| `health_routes` | `/internet-health/status`, `/history`, `/outages`, `/check` |
| `router_checkup_routes` | `/router-checkup` |
| `privacy_routes` | `/privacy/connections`, `/privacy/retention`, `/privacy/delete-history/request`, `/privacy/delete-history`, `/privacy/export` (the whole router requires the token) |
| `safesearch_routes` | `/dns/safesearch`, `/devices/{id}/dns/safesearch` |
| `bypass_routes` | `/dns/bypass` |
| `essential_routes` | `/dns/always-reachable` (read-only) |
| `protection_routes` | `/dns/check`, `/dns/allow` |
| `category_routes` | `/dns/categories`, `/dns/categories/update`, `/devices/{id}/dns/categories` |
| `email_routes` | `/settings/email`, `/settings/email/test`, `/settings/digest-schedule` |
| `timeline_routes` | `/timeline`, `/timeline/weekly-summary`, `/impact` |
| `quarantine_routes` | `/settings/quarantine`, `/quarantine/devices`, `/devices/{id}/guest-pass` |
| `family_routes` | `/people` (CRUD, devices, pause, summary, schedule, categories), `/devices/{id}/pause` |

Two routers are mounted directly by `main.py`: `insights_routes` (`/bedtime`,
`/privacy/report`, `/devices/{id}/privacy`, `/vulnerabilities`,
`/devices/{id}/vulnerabilities`, `/demo/household-activity`) and `websocket` (`/ws`,
dashboard snapshots built once and shared by all clients; close codes: 4403 Host or Origin
not allowed, 4401 token missing, wrong or revoked, 1013 more than 50 connections).

### DNS (`backend/dns/`)

| Module | Role |
| --- | --- |
| `proxy.py` | `DNSProxy`: supervised UDP and TCP listeners; three bounded worker pools (fast answers, upstream lookups, TCP); per-client rate limit and TCP caps; validated upstream forwarding with failover; custom local records; a background log writer |
| `snapshot.py` | The household's rules, read in one go with a fixed number of queries and kept in memory for up to two seconds |
| `context.py` | `lookup_context()` puts together what one lookup is about; `decide_or_allow()` asks for the answer. `GET /dns/check` uses the same two |
| `decision.py` | `decide(QueryContext) -> Decision`: the single ordered answer for every lookup, and on request the list of its steps |
| `hooks.py` | Where feature files take part in an answer: `before_pause`, `quiet_time`, `before_lists`, `skip_match`, `observe` |
| `home_names.py` | Home Radar's own names under `homeradar.home.arpa`, answered before any rule and never stored |
| `essential.py` | Help that is always reachable: the hand-checked names (with source and date), whole-label matching, and the addresses the traffic monitor must skip |
| `categories.py` | The `block_category` vocabulary |
| `category_lists.py` | `CategoryManager`: built-in and downloaded list per category, household and per-device switches, the source and licence table |
| `blocklist_schedule.py` | Decides which downloads are due and the retry backoff |
| `policy.py` | Per-device policy: custom domains, quiet hours, weekly schedules, timed pauses, household timezone |
| `connection_test.py` | The two names phones use to test the Wi-Fi, left alone by a pause and a bedtime so that the phone does not switch to mobile data |
| `allowlist.py` | Household and per-device "always allow" entries (in memory, expiry checked per lookup) |
| `bypass.py` | Encrypted-DNS / Private Relay canaries, public resolver names, bypass detection |
| `blocklists.py` | `BlocklistManager`: parse, match (exact and parent domain), persist, safe HTTPS updates |
| `safesearch.py` | SafeSearch and YouTube Restricted Mode via CNAME rewrite |
| `cache.py` | Thread-safe TTL-aware response cache, keyed on the question and the EDNS/DO/CD/RD bits, with negative caching |

**Decision order** (first stage with an opinion wins):

0. Wi-Fi calling names (`essential.py`), for every device -> allow, unless a `threat` list has them.
1. Device blocked by the household (`is_authorized == 2`) -> block, `policy`.
   1b. New device waiting for approval (from `backend/quarantine.py`) -> block, `quarantine`.
   1c. Help that is always reachable (`essential.py`) -> allow, unless a `threat` list has it.
2. Internet paused for the device (hard switch or timed pause) -> block, `policy`. Only 0, 1c and
   a phone's own test of the Wi-Fi (`connection_test.py`) get past this.
3. Device's own allowed domains -> override.
4. Household allowlist -> override.
5. Device's own blocked domains -> block, `policy`.
6. Scheduled quiet hours / bedtime -> block, `policy`, except for that test.
7. Bypass canaries and public encrypted-DNS resolvers -> block, `bypass`.
8. Block lists -> block with the list's category.
9. SafeSearch / YouTube Restricted Mode -> rewrite.
10. Otherwise -> allow.

Stages 0 and 1c end the decision, so no later stage can change the answer, and
`_record` drops those lookups, so nothing is stored about them (see
[SECURITY.md](../SECURITY.md)). Matching costs one dictionary probe per label.

An override (3-4) cancels stages 5-8, bedtime included, except that a `threat` list hit is only allowed
when the allowlist entry is `threat_confirmed`. The bypass and safesearch stages and the
household allowlist are imported lazily, so a missing optional module never breaks DNS.
The proxy passes the block sources in order, most dangerous first: each enabled category
list (`threat`, then the content categories), then the community list (StevenBlack and
OISD), which counts as `ads_trackers` and obeys that category's switch. The first source
that lists the name gives the block its category. `threat` is always on and has no built-in
list: it is empty until the first download. The lists are downloaded at runtime and are
not part of the repository ([NOTICE.md](../NOTICE.md)).

**Categories** (`categories.py`): `threat`, `ads_trackers`, `adult`, `gambling`,
`social`, `gaming`, `streaming`, `policy`, `quarantine`, `bypass`. Only `threat` means
something dangerous was stopped; everything else is a household choice and is never
counted or described as a threat. Allowed lookups store `NULL`.

### Request flow: one DNS query

```mermaid
flowchart TD
    C[Device on the LAN] -->|UDP or TCP query| P[DNSProxy: rate limit, bounded queue]
    P --> L{Client on a local network?}
    L -- no --> R1[Dropped, no answer]
    L -- yes --> Q[Parse: one question, a query, opcode QUERY]
    Q -- malformed --> R2[FORMERR or NOTIMP]
    Q --> CTX[Policy snapshot: device by IP, device policy,<br/>settings, quarantine.dns_decision]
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
    CA -- yes --> AL{Does the answer point at another name<br/>that is blocked for this device?}
    CA -- no --> UP[Forward to upstream resolvers, validate the reply,<br/>cache the answer and the names it points at]
    UP -- all upstreams failed --> R4[SERVFAIL]
    UP --> AL
    AL -- yes --> NX
    AL -- no --> RESP[Response: question copied as asked,<br/>over UDP at most 1232 bytes]
    CR --> RESP
    SS --> RESP
    NX --> REC
    RESP --> REC[_record: queued for the log writer: traffic_logs row with<br/>block_category, bypass.detect, alert only for threat blocks]
    REC --> C
```

Blocks answer `NXDOMAIN` rather than `REFUSED`, because `REFUSED` makes many clients
retry the router's secondary DNS and skip bedtime and pauses. Recording is queued for a
writer thread after the response is chosen; a failed or dropped write never changes or
delays the answer. A change made through the API invalidates the policy snapshot, so it
applies to the next lookup.

**Names inside an answer.** `cache.alias_targets` collects the CNAME and DNAME (and
alias-mode SVCB/HTTPS) targets of an answer, and `DNSProxy._alias_decision` runs up to 16 of
them through the same `decide()` for the device that asked. The targets are stored next to the
cached answer, so a cache hit costs no extra parsing and one device's rules never leak into
another's answer. For a site the family allowed, only a dangerous (`threat`) target still
blocks. The blocked reply and the log entry are the usual ones, with the reason ending in
`(alias of <name>)`.

**Size of an answer.** Over UDP at most 1232 bytes, or 512 without EDNS; anything longer
becomes an empty truncated reply, so the client retries over TCP. `ANY` over UDP is answered
locally with one small HINFO record (RFC 8482).

Record counts are checked before a packet is parsed, because parsing a hostile one can take
half a second. When several devices are stored with one address, it belongs to the one seen
there last; a lookup from an unknown address triggers one background read of the neighbour
table (`_learn_address`). Names that only exist in a home (`is_home_name`) are not forwarded
unless every upstream is a private address, and `upstream_query` forwards only the question
and the EDNS size and DNSSEC flag.

Upstream forwarding is plain DNS on port 53. The bugs the DNS fuzzer found, all fixed, are in
[SECURITY.md](../SECURITY.md#fixed), and each has a regression test in
`tests/fuzz/test_dns_fuzz_regressions.py`.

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
   Everything that shows a device uses its `compute_display_name`, and everything that shows
   a maker its `friendly_vendor`; the classifier and the vulnerability matching read the raw
   registry text.
7. `oui_lookup.py` resolves MAC vendors fully offline from the bundled table
   `backend/discovery/data/oui_vendors.json` (6-hex-digit OUI -> vendor), loaded lazily
   once under a lock, with a small built-in table of consumer brands taking priority.
   It also detects randomized (locally administered) MACs.
   `python -m backend.main --lookup-oui <mac>` is the packaged-build self check.

### Family, quarantine, timeline, activity

- **`category_choices.py`**: what to block for a person and who decided it. The DNS proxy
  only reads `device_category_overrides`, which it keeps in its policy snapshot, so a
  person's choice is written there for each of their devices and lookups cost nothing
  extra. `device_category_person` marks the rows a profile wrote and keeps the device's
  own earlier choice, which comes back when the device leaves the person. The later choice
  wins: changing a category for the person replaces a device's own choice, and a choice
  made on the device afterwards stays until the person's is changed again. Age presets
  live here too.
- **`family.py`**: a person owns devices (`devices.person_id`). Everything a person
  does to their devices goes through `apply_person_settings_to_devices`, which writes the
  existing `device_policies` rows. Timed pauses store a UTC `paused_until` that the DNS
  policy compares at decision time, so expiry needs no background job.
- **`quarantine.py`**: household setting `quarantine_mode` = `off` | `block` |
  `guest_limited`, default `off`. It only affects devices first seen after it is turned
  on; known devices, the appliance and the gateway (by its address in the routing table, not
  by its device type) are never quarantined, and switching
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

`email_digest.py` builds the message in English, `digest_spanish.py` puts it into Spanish
when the family chose that (`digest_language`), `smtp_settings.py` stores mail settings, and
`digest_scheduler.py` decides when to send. Delivery is at-most-once per scheduled
moment: the moment is claimed in `settings` before sending. A failed send releases the
claim, records `digest_last_error`, and retries no sooner than one hour later.

## Background work (`backend/main.py`)

The lifespan handler runs `init_db()`, prints a first-run pairing code if setup is not
complete, then starts these asyncio tasks. Each catches and logs its own exceptions,
records `last_run` and `last_error` in `loop_status`, and does its database work in a
worker thread so the event loop stays free.

| Loop | Does | Interval |
| --- | --- | --- |
| `_discovery_loop` | `run_discovery_scan`, then `lan_access.look` (does this Mac let Home Radar talk to the home; one empty datagram to the router, only on macOS 15 and newer). While it does not, it looks every 15 s and scans as soon as it may | `HOMERADAR_ARP_SCAN_INTERVAL`, default 60 s |
| `_trust_loop` | `exposure_audit.audit_all`, `trust_scoring.recalculate_all` | `HOMERADAR_TRUST_SCORE_INTERVAL`, default 300 s |
| `_blocklist_loop` | Downloads any missing list shortly after start (even with auto-update off), refreshes the community and wanted category lists when `HOMERADAR_BLOCKLIST_AUTO_UPDATE` is on, retries failures with backoff (30 s up to 1 h), starts within seconds when a choice needs a list that is missing (`services.list_downloads`, `wake.py`), and reloads a list file another process rewrote | `HOMERADAR_BLOCKLIST_UPDATE_HOURS`, default 24 h |
| `_kev_loop` | `cisa_kev.refresh_catalog_if_stale` | every 6 h, first run 2 min after start |
| `_maintenance_loop` | `cleanup_database`, `quarantine.expire_guest_passes`, `backup_if_due` | `HOMERADAR_MAINTENANCE_INTERVAL`, default 3600 s, minimum 300 s |
| `_digest_loop` | `digest_scheduler.tick` | 300 s |
| `_health_loop` | `address_guard.check` (is this computer still at the address the router uses; contacts nobody), then `run_health_check` when `HOMERADAR_HEALTH_CHECK_ENABLED`; sleeps first | `HOMERADAR_HEALTH_CHECK_INTERVAL`, default 60 s, minimum 10 s |

Also started there:

- `homeradar-dns` thread: `DNSProxy.serve_forever` (when DNS is enabled).
- `homeradar-traffic` thread: `PassiveTrafficMonitor.run` (when the traffic monitor is enabled).
- An mDNS `_http._tcp` advertisement, "HomeRadar on <host>", so the phone apps can find the appliance. It is announced again when the address changes.

Shutdown cancels the tasks, stops both threads and removes the advertisement.

With `HOMERADAR_DEMO_MODE` and `HOMERADAR_DEMO_SEED` both on, the lifespan handler first fills
the database with the simulated household (`insights/demo_household.py`) and marks setup as
done. `config.simulated_home()` is then true, and discovery, the router probe and checkup, the
traffic monitor and the mDNS advertisement stay off, so a demo leaves the network it runs on
alone. `_demo_loop` lets the simulated devices look up a website now and then
(`insights/demo_activity.py`, decided by the same `decide()` as real lookups) and fills a fresh
day every 24 hours. `scripts/demo.py` starts the appliance that way in a throwaway folder.

Static mounts: `/kiosk` if the directory exists, and `/` for `frontend/dist`. CORS is
off unless `HOMERADAR_CORS_ORIGINS` is set.

## Data model

One SQLite file. `backend/db/schema.sql` creates the tables; `models.init_db()` then
applies the additive column upgrades (guarded `ALTER TABLE ... ADD COLUMN`), so older
databases upgrade in place without losing inventory or authorization state. That state is
schema version 1. Later changes go in `db/migrations.py` as numbered steps tracked with
`PRAGMA user_version` and recorded in `schema_version`: each step runs in one transaction
with its version bump, a copy of the database is saved as `<db>.pre-v<N>.bak` before the
first step that could lose anything, and a database from a newer release is refused.
Step 2 fills `block_category` on lookups blocked before it was recorded. It only leaves a
bookmark; the rows are labelled newest first in short transactions, for one second at
start and then in the maintenance loop, so millions of old rows never hold up a start.

Carried over: `devices`, `events`, `alerts`, `traffic_logs`, `trust_scores`, `settings`,
`threat_cache`, `blocklist_metadata`, `cisa_kev`, `behavior_baselines`,
`device_policies`, `exposure_findings`, `device_habits`, `seen_domains`,
`habit_flagged_hours`.

2.0 additions:

| Addition | Where | Purpose |
| --- | --- | --- |
| `people` | `models.py` | Family profiles: name, emoji, color, role (`kid`/`teen`/`adult`/`guest`), school-night and weekend bedtime windows, `paused_until` |
| `devices.person_id` | `models.py` | Assigns a device to a person |
| `device_policies` columns | `models.py` | `school_start/end`, `weekend_start/end`, `paused_until`, `pause_source`, `schedule_source` |
| `lifetime_totals` | `schema.sql`, `lifetime.py` | Running counts behind `/impact`: threats, trackers, other blocks and lookups up to `counted_through_id`, plus the first day. Cleanup counts rows in the same transaction that prunes them; what is newer is counted live |
| `device_quarantine` | `schema.sql` | `quarantined`, `quarantined_at`, `guest_pass_until` per device |
| `health_samples` | `schema.sql` | One row per health pass: gateway, DNS and HTTPS reachability and latency |
| `health_outages` | `schema.sql` | `kind` (`outage`/`slowdown`), `cause`, start, end, linked `alert_id` |
| `traffic_logs.block_category` | both | Why a lookup was blocked; `NULL` when allowed |
| `events.meta` | `models.py` | Optional JSON for structured activity fields |
| `device_safesearch_overrides` | `schema.sql` | Per-device SafeSearch / YouTube override; `NULL` follows the household |
| `dns_allowlist` | `schema.sql` | Household or device allow entries with `expires_at` and `threat_confirmed` |
| `device_category_overrides` | `schema.sql` | Per-device `on`/`off` for a block category, chosen for the device or written by its owner's profile; no row follows the household |
| `person_category_choices` | `models.py` | `on`/`off` per person and block category; no row follows the household |
| `device_category_person` | `models.py` | Marks the overrides a person's profile wrote, with the device's own choice that was set aside (`own_mode`) |
| `schema_version` | `schema.sql` | Applied migration versions |
| Trust columns on `devices` | `models.py` | `trust_factors` (the stored breakdown), `trust_computed_at`, `trust_status` |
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
api.js              fetch wrapper, token storage (never a cookie), pairing, dashboard socket
insights.js         Grade and clock helpers        icons.jsx   Icon set
pages/              One file per screen: Overview, LiveView, Devices, DeviceDrawer, Alerts,
                    Family, Timeline, Protection, Privacy, Traffic, InternetHealth,
                    ReportCard, SetupWizard. DevicesPage, ProtectionPage and WhatHappened
                    put two of them under one menu entry, as tabs
pages/family/       PersonCard, PersonForm and PeopleEmpty, the parts of the Family page
pages/settings/     Settings.jsx plus its sections (Household, HouseholdClock, Phones,
                    Presentation, Protection, ProtectionControls, DnsSettings,
                    CustomDnsEditor, ThisComputer, WeeklyEmail), SettingsGroup, SaveStatus,
                    useSettingsForm.js, customDns.js
components/         Shared pieces: Modal, Toast, Notice, InfoTip, MoreMenu, ThemeToggle,
                    LanguagePicker, DeviceRow, GradeMark, GradeActions, AlertGuide, charts,
                    the device, bedtime, privacy, protection and summary cards, WebsiteCheck,
                    ShortcutsHelp, WhatsNew, QuarantineControls and EmailSettings
hooks/              useDashboardSocket (one socket, jittered backoff, re-pair on 4401),
                    useAlertTracking (fresh-alert highlight, aria-live text, notifications),
                    useHouseholdChecks (bedtime and vulnerability data for Home),
                    useProtectionStatus (coverage for the banner on Home),
                    useShortcuts (keyboard shortcuts; can be switched off)
slots/              What features add to the pages: one file per card, button or line,
                    loaded as its own chunk (slots/README.md, lib/slots.js)
lib/                i18n, backendText (Spanish for every sentence the backend
                    writes), nav, format, time, status, theme, grade, blockStats, glossary,
                    and API wrappers dnsApi, protectionApi, timelineApi
styles/             CSS partials
i18n/es/            Spanish dictionaries
```

**Navigation.** `lib/nav.js` defines `NAV`, the eight entries used by the desktop sidebar and
the phone bottom bar. Items marked `more` (Protection, What happened, Internet health,
Settings) move into the phone "More" sheet (`components/MoreMenu.jsx`). `TABS` lists the tabs
of a page, and `resolvePlace()` turns the names of the longer menu before 2.0 (Live, Privacy,
Traffic) into the tab that has them now, so an old link still works.

**Data flow.** The shell loads `/dashboard` once, then merges `/ws` snapshots over it.
Pages that own their data (Protection, Privacy, Timeline, Internet health, Settings)
call the API themselves through `api.js` or the `lib/*Api.js` wrappers.

**Styles.** `styles/index.css` only `@import`s partials: `tokens`, `base`, `controls`,
`layout`, `components`, then one per screen or feature. The import order is load-bearing:
later partials win at equal specificity, and each partial keeps its narrow-screen rules at
its end. Light and dark themes are token sets in `tokens.css`.

**i18n.** `lib/i18n.js` is gettext-style: strings are keyed by their English text, so
`t("Devices")` returns the Spanish entry or falls back to the English itself, with
`{name}` placeholders, and `tc(context, text)` for words that translate differently by
context. English has no dictionary. Spanish lives in one file per area under
`src/i18n/es/`, all loaded eagerly with `import.meta.glob` and merged in file-name order
(the last file wins on a duplicate key, so a key is never redefined with another meaning).
The language comes from `localStorage` (`homeradar-language`), then the browser language;
`useLanguage()` in the shell re-renders the app when it changes.

Text written by the backend goes through one more function, `translateBackend(text)` in
`lib/backendText.js` (or `tServer(text, vars)` when the caller knows the values inside it).
It recognises the backend's sentences from the `backend-*.js` dictionaries, where a
`{placeholder}` stands for a number, an address or a device name. Text it does not know
comes back unchanged, and names the family chose are never translated.
`i18n/backend-sentences.json` lists a sample of every sentence, for the tests.

**Content Security Policy.** The backend sends `script-src 'self'`, so the dashboard and
the kiosk page use no inline scripts.

## Why passive + DNS proxy, not inline

Bridge or router mode would give deeper visibility, but any Home Radar crash would then
take the family's internet down. Passive discovery plus being the LAN's DNS server gives
most of the same visibility (the devices, and the lookups they send it) with a failure that
a family can undo without touching the appliance: if the proxy dies, connections and the
local network stay up but names stop resolving, until it restarts or the router gets its old
DNS setting back ([TROUBLESHOOTING.md](TROUBLESHOOTING.md) has the two-minute way back).
There is no automatic fallback, because a second DNS server would let devices skip bedtimes
and blocking whenever they liked. The listeners are supervised and restarted for the same
reason, and a bug in a decision stage fails open to plain resolution and is logged.
