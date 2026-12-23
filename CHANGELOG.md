# Changelog

All notable changes to Home Radar are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.0] — unreleased

Home Radar 2.0 is a ground-up overhaul. Before any code changed, the whole project was
audited area by area and every finding was independently verified; the record is in
[docs/overhaul/](docs/overhaul/README.md). IDs such as `SHIP-03` or `FE-12` below point to
the finding in that record that the change addresses.

### Highlights

- **Honest numbers.** Only real threats are called threats. Device scores start at 100 and
  lose points only for specific, fixable problems; the household grade is built from six
  parts that add up and lists what would raise it. A device has one name on every page, and
  the totals since the start never shrink when old history is cleaned up.
- **Protection you can see and control.** A Protection page shows which devices really use
  Home Radar, with a self-test and setup guide. Check whether a website is blocked and
  why, keep an always-allowed list, block by category (adult, gambling, social, gaming,
  streaming), turn on SafeSearch and YouTube Restricted Mode, and see when a device tries
  to get around the filter. "Show how this was decided" lists, step by step, how Home Radar
  came to its answer about a website.
- **Never lose the internet because of Home Radar.** It notices when its own address
  changes, says once and plainly what to change in the router, and helps you keep the
  address. A one-page rescue card for the fridge explains how to undo everything.
- **A Mac that keeps Home Radar from seeing the home says so.** Since macOS 15 a Mac may refuse
  to let an app talk to devices at home without telling anyone. Home Radar notices, shows the
  way to the switch, and finds your devices as soon as you turned it on.
- **A shorter menu for everyone.** Eight entries instead of eleven, a calmer Home with what
  needs you first, and one card on Home that says where everything went.
- **Built for families.** A Family page with people (kid, teen, adult, guest) who own
  devices, "pause the internet" timers, and separate school-night and weekend bedtimes.
- **New devices can wait for approval.** Optional quarantine mode holds unknown devices
  until a parent approves them, with guest passes that expire on their own.
- **Honest alerts.** Only real threats raise alerts. Blocked ads, trackers and bedtime
  rules are logged quietly as household choices, not as dangers.
- **See what happened.** An activity timeline, a weekly summary, lifetime impact numbers,
  and a weekly email digest that really sends.
- **Is it the Wi-Fi or the internet?** Internet health monitoring with outage history, and
  a read-only router checkup.
- **Your data, your rules.** A "Your data" screen showing what is stored, how long it is
  kept, with history deletion and export.
- **English and Spanish.** The whole dashboard switches language, following the browser or
  your choice.
- **Works on phones and for everyone.** Every page is reachable on a phone, light and dark
  themes, keyboard and screen-reader friendly dialogs, and severity shown by shape as well
  as colour.
- **Better companion apps.** Android and iOS can check for alerts in the background and
  show clear "connecting" and "unreachable" states.
- **Safer to install and ship.** Hardened desktop app, installer, Docker image and USB
  appliance, and releases are only published after tests pass.
- **Home Radar itself was attacked and hardened.** Two fuzzing harnesses (API and DNS) and
  a route-by-route review of who can read what. Every finding of both is fixed; what is
  open by design is listed in [SECURITY.md](SECURITY.md).
- **Guides that match the app.** Every guide was checked against the finished code, in
  English and Spanish, and `python3 scripts/demo.py` shows the whole product with a
  simulated home on your own computer.

### Added

**DNS protection**

- One ordered decision pipeline (`backend/dns/decision.py`): every lookup returns an
  action, category, reason, source and matched rule.
- "Show how this was decided" under Check a website: every question Home Radar asked, in
  the real order, and what it would answer the next time it is another hour.
- `block_category` recorded for every blocked lookup (additive migration for existing
  databases), with the category list in `backend/dns/categories.py`.
- Category block lists (`backend/dns/category_lists.py`): malware & phishing (always on),
  ads & trackers (on by default), and adult, gambling, social media, gaming and streaming
  (off by default), each set for the household, a person or one device
  (`/dns/categories`, `/people/{id}/categories`, `/devices/{id}/dns/categories`). Adult,
  gambling and social media have a small built-in list plus a downloaded one; gaming and
  streaming have only the built-in list; malware & phishing and ads & trackers are downloaded.
- "What to block", the screen for those categories: for the home on the Protection page,
  for one device in its panel under Rules, and for a person's devices on the Family page.
  The website check names the category and whose choice it was.
- Household and per-device allow lists that actually unblock sites. A site on the malware
  list needs an explicit confirmation, and a confirmed household entry applies even when a
  device also lists the site.
- SafeSearch for Google (google.com and 65 country domains), Bing and DuckDuckGo, and
  YouTube Restricted Mode (moderate or strict), household-wide or per device.
- Bypass resistance and detection of encrypted-DNS use.
- Protection status, step-by-step DNS setup guidance and a DNS self-test.
- Dashboard controls for all of the above: website check, allow list, safe search and
  bypass settings, also embedded per device in the device drawer.

**Family and access**

- Help is always reachable: crisis, abuse, runaway, poison control and similar US services,
  plus Wi-Fi calling, work on a paused, sleeping or filtered device and are never written
  down. The full list is in Settings and cannot be shortened. Lookups of these sites that an
  earlier version recorded are removed.
- A pause or bedtime no longer stops the tiny test a phone uses to find out whether the Wi-Fi
  works. Without it an iPhone could take your Wi-Fi for broken and use mobile data instead.
- People profiles (kid/teen/adult/guest) that own devices, `/people` endpoints, a
  per-person summary, and a Family page in the dashboard.
- What to block per person, applied to all their devices, with age starting points (kid,
  teen, adult) and an undo. A later choice for one device wins on that device.
- Timed pauses per person or per device that expire on their own.
- Weekly school-night (Sun–Thu) and weekend (Fri–Sat) bedtimes, also ones that begin after
  midnight; the original single bedtime still works unchanged.
- Approve-before-access quarantine (`off`, `block` or `guest_limited`; off by default) and
  guest passes that expire back to quarantine, with controls in Settings and Approve and
  Block buttons on the new-device alert.
- Household clock in Settings: time zone and wake-up time for bedtimes, pauses and the
  weekly email.

**Activity and reporting**

- Activity timeline (`GET /timeline`, cursor-paginated), weekly summary
  (`/timeline/weekly-summary`) and impact numbers (`/impact`), with Timeline, weekly
  summary and lifetime impact cards in the dashboard.
- New devices, approvals and blocks, alerts raised and resolved, and protection and
  device-policy changes are now written to the activity log.
- Weekly digest email: mail-server settings, test send and a weekly schedule, in Settings
  and through the API. A send is attempted at most once per scheduled moment.
  The email can be written in English or Spanish, and it leaves out internet addresses and
  website names, which stay in the dashboard.

**Network health and privacy**

- Internet health monitoring with outage history, and an Internet health page.
- Read-only router checkup (admin page exposure, UPnP port mappings).
- Privacy transparency, retention settings, history deletion and data export, with a
  "Your data" screen.

**Scores and statistics**

- Household grade from six explained components (devices reviewed, threat alerts, exposure
  findings, vulnerabilities, DNS filtering, block lists) with ranked actions and the exact
  points each would gain (`GET /scores/household`).
- Blocked lookups are counted as threats, trackers or other, and the dashboard and report
  card show them separately.
- Block-list status (loaded, updating, failed, last success) reported honestly in the
  sidebar and API.

**Device discovery**

- `backend/monitor/lan_access.py` tells after every scan whether this Mac lets Home Radar talk
  to the devices at home (`lan_access` in `GET /protection/status`,
  `POST /protection/lan-access/check` to look again). `POST /scan` says it too, so a scan on
  such a Mac is not passed off as the whole home. The Mac's own question gives the reason in
  English and Spanish, and the setup wizard says to choose Allow.
- Richer mDNS/SSDP identity, concurrent name resolution and more robust ARP scanning.
- Source-priority merging of discovery results, subnet filtering, better device naming,
  gentler scanning and a first-scan summary.
- Reworked device classifier: token matching, signal classes, brand and family.
- Offline, thread-safe vendor lookup from a bundled IEEE OUI table, with randomized-MAC
  detection (`SHIP-06`).
- Switch for the ARP presence sweep and a threshold for the first-scan summary.

**Dashboard**

- English/Spanish interface switching (`lib/i18n.js`), with every screen translated:
  Home, report card, setup wizard, Devices, device drawer, Alerts, Live view, Settings,
  glossary and app shell. The language follows the browser, is remembered, and sets
  `<html lang>` and the page title. Text written by the appliance itself (alerts and
  their notifications, the timeline, the weekly summary, score reasons, check results and
  error messages) is translated too, and a test fails when a new sentence has no Spanish.
- Auto/Light/Dark theme, applied before first paint and available in Settings.
- Shared accessible Modal: moves focus in, traps Tab, closes on Escape, restores focus and
  makes the rest of the page inert.
- Toast notifications for the result of every action (`UX-08`, `FE-09`).
- Skip link, navigation and main landmarks, and focus moved on page change (`UX-11`).
- Alert filter chips, grouping of repeated alerts and a confirmed bulk resolve.
- Phone "More" tab and sheet so every page is reachable from the bottom bar; hidden
  devices on the Live view are listed, and map icons are 44px tap targets.
- Settings reorganised into plain-English groups with a section index, glossary help and
  a name/IP editor replacing raw JSON for local DNS entries.
- Report card groups repeated alerts with counts and has a clean print layout.
- Keyboard shortcuts with a `?` help dialog and an off switch, a What's new dialog after
  an update, a language choice in the setup wizard, and a printable one-page DNS setup
  sheet.
- Bilingual kiosk status screen.
- Every page has its own title, plain names for every kind of device, one way of writing the
  time in each language, and a layout that still works at 320 pixels wide, at 200% zoom and in
  high-contrast mode. Home puts what needs attention before the numbers.
- A note when Home Radar stops answering, so an old page is never mistaken for a current one. It
  stays in view while you scroll. Where only the live connection is blocked, the page keeps
  itself up to date without it.
- Internet health only speaks for the time it has really checked, and a router that ignores the
  check is no longer reported as a problem while the internet works.

**Companion apps**

- Android: opt-in background alert checks with catch-up on launch, notifications grouped
  by severity, connecting/unreachable states, friendly errors, and new Overview, Alerts,
  Devices and Settings screens.
- iOS: background alert polling, per-phone preferences, lenient decoding and new Alerts,
  Devices and Overview screens (`MOB-01`, `MOB-02`, `MOB-03`, `MOB-05`–`MOB-08`,
  `MOB-10`–`MOB-17`, `MOB-22`). The iOS changes were written without a Swift toolchain
  and have not yet been compiled or run on a device.
- Companion-app contract notes for the API the phones rely on.

**Testing and tooling**

- Playwright browser end-to-end smoke suite with a CI job (`TST-04`).
- API fuzzing and attack harness (`tests/fuzz_api/`) with one regression test per finding
  (FZ-01 to FZ-08). All eight are fixed and run as ordinary tests.
- DNS fuzz harness (`tests/fuzz/`) with one regression test per finding (DNS-FZ-01 to
  DNS-FZ-24). All are fixed and run as ordinary tests.
- `tests/test_trust_boundary_review.py` enumerates every API route and fails if one is not
  behind the pairing boundary.
- Mutation testing of the security, pairing and DNS policy modules with new tests for the
  survivors (`docs/quality/MUTATION_TESTING.md`), and a load and endurance harness
  (`scripts/loadtest/`, partial results in `docs/perf/SUMMARY.md`).
- Real Ruff, Mypy, Bandit and ESLint configuration, and `npm run lint` (`SHIP-15`).
- Backend coverage floor of 88%, lint as a pull-request gate, a deeper Docker smoke test
  (dashboard, `/status` and a DNS query) and XCTest on an iOS simulator (`TST-05`).
- Dependabot for all ecosystems; Python 3.13 added to the test matrix.
- Root `VERSION` file and `scripts/check_version.py`, which fails when the desktop,
  frontend, backend, Android or iOS version identifiers disagree with it.
- Browser tests run an accessibility checker on every page, the main dialogs and every setup step in both
  themes, and on the wall display.

**For developers**

- New parts are added as files of their own in `backend/features/`: tables, addresses with
  the role that may use them, DNS rules, background jobs and dashboard facts.
  [docs/ADDING_A_FEATURE.md](docs/ADDING_A_FEATURE.md) has an example that a test runs.

### Changed

- A device that looked for its own encrypted DNS and was stopped is now reported as "tried
  to use", no longer as "may be using".
- SafeSearch choices are kept in memory with the other rules, so a search no longer opens
  the database.
- Only threat blocks raise alerts (one per device and dangerous site per day, in plain
  English) and set a warning threat level. Tracker and policy blocks are silent.
- Device trust scores start at 100 and only deduct for evidence (they used to start at 50
  and add points for being identified or trusted). Trust status and identification are
  reported separately. The household grade no longer averages device scores.
- Blocked lookups are answered `NXDOMAIN` instead of `REFUSED`, so clients do not retry
  through another DNS server and skip a bedtime.
- Category lists come from HaGeZi's `wildcard/*-onlydomains.txt` files (the medium threat
  and gambling variants) and StevenBlack/hosts extensions. The abuse.ch URLhaus source was
  removed because it now needs a personal Auth-Key.
- `/status` and `/health` return only liveness to unpaired remote callers.
- The interactive API docs and `/openapi.json` are no longer served.
- Error responses keep `detail` and add `error: {code, message}`; every response carries
  `X-HomeRadar-API-Version`.
- All version identifiers are now 2.0.0 (they were 0.2.0, 0.3.0, 1.0.0 and 1.0). Android
  `versionCode` is 20000.
- The API routes are split into one module per area (`backend/api/*_routes.py`); the route
  table and OpenAPI schema are unchanged.
- The dashboard is split into page, component, hook and style modules, with `App.jsx`
  keeping only the shell.
- Device search matches only fields you can see.
- The device drawer is grouped into Overview, Activity, Rules, Security and Privacy, with
  per-section loading and error states, and follows live updates.
- The setup wizard links to the step-by-step DNS guide; the protection banner sits at the
  top of Home.
- CI restructured: duplicate jobs removed, read-only default permissions, cancellation
  only for pull requests, and the rolling release updated in place (`SHIP-12`, `SHIP-13`,
  `SHIP-14`).
- Desktop `build.sh` uses its own virtualenv, falls back across `python3`/`python`/`py -3`
  and bundles the OUI list (`SHIP-25`, `SHIP-06`).
- The USB appliance image builds from tracked files only with `npm ci`, drops i386, and
  the kiosk waits for the backend, restarts on failure and shows the grade, alerts and LAN
  address (`SHIP-09`, `SHIP-10`, `SHIP-11`, `SHIP-27`).
- Docker, systemd and Render: time zone settings, `PORT` support and a data-directory
  writability check (`SHIP-16`, `SHIP-17`, `SHIP-18`, `SHIP-26`).
- `setup.sh` runs from the repository root, backs up first, merges existing environment
  settings and pre-fetches blocklists (`SHIP-07`, `SHIP-08`). It builds the new version
  beside the running one, so filtering stops only for the switch, and puts the previous
  version and its database back if anything goes wrong. A long history is converted as a step
  of its own, however slow the disk, and too little free space is noticed before anything stops.
- Upgrading from 1.x keeps devices, rules, history, settings and paired phones, files old
  "Blocked DNS request" notices as resolved, and can be undone. See
  [Upgrading from 1.x](docs/INSTALL.md#upgrading-from-1x).
- systemd, Docker and `python -m backend.main` all read the same settings, and Compose passes
  every documented setting on.
- The desktop app starts Home Radar again if it stops, and its loading and error pages name
  the cause, give the steps that fit it, and follow the computer's language, English or Spanish.
- `HOMERADAR_TRUST_PROXY` is on only for `1`, `true` or `yes`, like every other setting; any
  other word used to switch it on.
- One script, `scripts/package_backend.py`, packages the desktop backend for local and
  published builds. It adds the wall display and the time zone database, which bedtimes on
  Windows need.

### Removed

- The unused no-backend dashboard demo (`frontend/src/demo.js`). Demo mode is the real
  appliance with `HOMERADAR_DEMO_MODE=true`.
- `backend/discovery/oui_data/`, a second copy of the vendor table the lookup never read.

### Fixed

- A demo household leaves the network it runs on alone: no scan, no router check, no
  announcement. It stays current when it runs for hours, and a line above every page says
  that the data is simulated.
- Visitors of a demo appliance no longer get stuck in the first-run setup, which demo mode
  does not let them finish.
- `HOMERADAR_API_PORT` works for the native Debian service and in `.env` for Docker Compose,
  and the phone apps' automatic search, the weekly email's link and the installer's last
  message use it too (they always said 8000).
- The Docker image contains the restore script, so a backup can be restored there too.
- Printing the setup sheet from inside the first-run wizard gave a blank page.
- A fresh install blocked nothing because no list was downloaded; lists are now fetched
  shortly after first start, retried with backoff, and reloaded when updated by the
  systemd timer (`SHIP-01`).
- The API no longer freezes on a large history: scoring, maintenance and the live snapshot
  run off the event loop, time filters use indexes, and one snapshot is shared by all
  dashboard connections (`REL-01`, `REL-02`).
- DNS keeps answering blocked and cached names when the upstream is dead, clients are slow
  or a flood arrives: separate bounded worker pools, per-client limits, and logging moved
  off the answer path (`DNS-01`, `REL-03`, `REL-04`).
- `/health` reports `degraded` when the database cannot be written (`REL-06`).

- The "new alert" highlight now clears on its own (`FE-01`).
- The live connection reconnects with backoff, stops when the page closes and sends you
  back to pairing when the phone is signed out (`FE-02`).
- The live connection works again after the browser restores a saved sign-in (`FE-03`).
- Failed actions no longer disappear silently (`FE-09`).
- New alerts are announced to screen readers (`FE-10`).
- Home no longer shows grade A or "Your home is protected" before data loads or when Home
  Radar is unreachable (`FE-12`); the report card stays closed until there is real data.
- Browser notifications respect the notifications setting and no longer flood (`FE-17`).
- Unsaved Settings edits are kept when another form is saved; the blocklist notice no
  longer shows all the time.
- Internet health: a restart after a power cut no longer turns one bad sample into a long
  false outage, and a crashing probe records "unknown" instead of a failure.
- Protection self-test no longer reports a false positive when the upstream resolver
  answers NXDOMAIN, and recognises Home Radar's own blocked answer by its signature.
- The desktop app stops its backend when it quits, including on Windows, and the backend
  exits if its parent disappears (`SHIP-02`).
- Desktop startup failures show one error page with retry and open-log actions instead of
  hanging (`SHIP-04`); the app keeps a stable port between launches (`SHIP-05`).
- The Linux desktop launcher works with or without the Chromium sandbox (`SHIP-21`).
- The dashboard no longer freezes for ten seconds at a time when the router's name service is
  down, and "Check now" on the internet page answers in about 8 seconds instead of 18. A router
  checkup says within about 3 seconds that the router doesn't answer; it took 10.
- A new home without internet is told what is really wrong, instead of blaming Home Radar's
  own filter or speaking of an outage, and its first connection is not reported as the end of
  one. The internet page claims a share of the day only when the checks cover the day.
- The daily list download never ran on native installations; it does now.
- Restoring a backup works when the current database is damaged, keeps the restored files
  private, and prints a new pairing code on the next start. The script always checks that Home
  Radar is stopped, and with `sudo` it works as the owner of the data folder, not as root.
- Packaged builds resolve device vendors again and the smoke test checks for it
  (`SHIP-06`, `SHIP-19`).
- The systemd unit no longer hides `/proc/net`, which the network scanner reads.
- Android: host parsing matches the HTTP client, guarded token reads, and a stalled live
  connection is detected and restarted.
- iOS: no stray socket reconnect after the token check.
- Removed stale "now requires pairing" wording and the contradictory instruction to open
  `http://<appliance-ip>:8000` from the appliance itself (it is `http://127.0.0.1:8000`).
- One name per device: every page, alert and API answer uses the same device name, and
  makers appear under the name on the box ("Samsung", not "Samsung Electronics Co.,Ltd").
- Alerts about a new device settle themselves, and lose their Approve and Block buttons,
  once the device was approved or blocked anywhere else.
- "Since you started" no longer shrinks when old history is cleaned up: running totals are
  kept in `lifetime_totals`. Lookups blocked before categories were recorded get theirs.
- Turning on website protection leads to the Protection page, where it is explained.
- A stored `*.example.com` rule is logged as the rule, not as the site that was looked up.
- The weekly numbers count devices, not events, and the email says the same as the
  dashboard; bedtime blocks are no longer called threats there.
- The "What Home Radar connects to" list knows about email set up in Settings.
- The demo home has a consistent past: one device is new this week, not all of them.
- Turning quarantine off lets every waiting device out for good, also when it is turned on
  again later, and closes the alerts that asked about them.
- "What happened" names the device that is waiting for approval or has a guest pass, and
  marks everything made up for a demonstration as simulated.
- Corrected the clone URL case in `docs/CONTRIBUTING.md`.

**Promises kept**

- What the dashboard, the phone apps and the guides promise was checked against the code;
  where the two differed, the code or the sentence was corrected, in both languages.
- "Test my protection" can pass: it took Home Radar's own "blocked" answer for a foreign one
  and reported a problem in every home. Now a real block counts in every blocking style, and
  a site that is gone or blocked by another DNS service proves nothing. The test no longer
  raises an alert or adds to the statistics.
- "Check a website" and the DNS filter decide with the same code, so they always agree. It can
  be asked for one device ("Check for"), names the devices the answer for the home does not
  hold for, says when protection is off, and names the address a site forwards to.
- When an address moves to another device, the old device gives it up, and when two devices
  claim one address in a scan, the one that really answered keeps it. Rules, alerts and
  history can no longer land on the wrong device.
- Blocking a device while protection is off says that the block waits for protection.
- "Outside connections" lists each kind of list once with all its addresses, and tells a
  downloaded list that is no longer updated from one that is off. It says what the weekly
  email contains and what is never sent.
- Deleting or ageing out website history also clears the names and habits learned from it,
  without keeping other changes waiting, and the export holds family rules.
- Sentences that promised too much now say what happens: websites stop opening if the Home
  Radar computer is off (and what to do), always-allowed sites open at bedtime but not during
  a pause, and a blocked device stays on the Wi-Fi.

### Security

- Every address of the API has a declared role, and one that nobody declared needs the
  token. So does every WebSocket beside the dashboard's own. Names of websites no longer reach
  the program's log, also not in the address of a request or when a request fails.
- Desktop shell: origin-exact allow lists for navigation, redirects and opened windows,
  all permission requests denied, a Content Security Policy, URLs carrying credentials
  refused, and only allow-listed environment variables passed on (`SHIP-03`, `SHIP-05`).
- Publishing is gated on tests and happens only from `main` and `v*` tags; every GitHub
  Action is pinned to a full commit SHA; images carry `sha-` tags and provenance
  attestations (`SHIP-12`, `SHIP-13`).
- systemd unit hardening (`SHIP-26`).
- Data export neutralises spreadsheet formulas in CSV files and filters secret settings.
- Router checkup only talks to a gateway on the local network and parses responses
  defensively; SSDP discovery is hardened against redirects and hostile XML.
- Android allows unencrypted connections only to private home-network addresses and
  guards secure storage.
- No secure connection Home Radar opens accepts encryption older than TLS 1.2, even where the
  computer it runs on still allows it.
- Host allow-list against DNS rebinding: requests for a name the appliance does not own get
  HTTP 421 (`HOMERADAR_ALLOWED_HOSTS`, `HOMERADAR_PUBLIC_URL`) (`API-01`, `FZ-01`).
- Loopback trust requires `Origin` to match `Host` and no proxy headers;
  `/pair/local-token` also requires the `X-HomeRadar-Local` header. Forwarded headers are
  honoured only with `HOMERADAR_TRUST_PROXY`.
- WebSocket `Origin` check and a cap of 50 connections (`API-02`, `FZ-02`).
- Household reads under `/scores`, `/protection`, `/internet-health`, `/router-checkup`,
  `/timeline`, `/impact`, `/people` and `/demo` require the pairing token for remote
  clients. Host syntax is strict.
- Pairing lockout is counted under a lock per client address (5 guesses) with a global cap
  (20) (`FZ-04`).
- Demo mode uses an allow-list: remote visitors can read and fire the two simulated-event
  endpoints, nothing else.
- 256 KB request body limit, bounded ids, field size limits, control characters refused in
  names and addresses (`FZ-05`, `FZ-07`, `FZ-08`); `GET /blocklists` no longer returns a
  server path (`FZ-06`).
- `/pair/local-token` never hands the token to a remote visitor of a public demo.
- DNAME answers are screened for blocked names the way CNAME answers are.
- Pairing tokens passed as `?token=` are redacted from the logs.
- Schema migrations tracked with `PRAGMA user_version`, with a copy of the database saved
  before a migration that could lose anything. Backups are written atomically, verified,
  readable by their owner only, and free of pairing secrets and the email password down to
  the bytes (older backups are rewritten once, and the copy `setup.sh` makes before an
  upgrade after a day); a restored home asks for that password again.
  `scripts/restore_backup.py` validates and restores one (`REL-10`).
- Upstream DNS replies are validated (source, transaction ID, question) before being
  relayed or cached (`DNS-03`).
- Names hidden behind other names (CNAME cloaking) are checked: if a site's answer points
  at a name that is blocked for that device, the site is blocked too. A site the family
  allowed keeps working, unless it points at a dangerous name (`DNS-FZ-13`).
- UDP answers are at most 1232 bytes (512 without EDNS), longer ones move to TCP, and `ANY`
  gets one small local record, so the DNS port cannot be used to flood another host
  (`DNS-FZ-20`).
- Replies copy the question exactly as asked (`DNS-FZ-15`); older per-device rules written
  as `*.site.com` work again (`DNS-FZ-03`); stray response packets are never answered
  (`DNS-FZ-22`); list lines that look like broken IP addresses are not stored
  (`DNS-FZ-23`); a damaged rule list no longer lets a device's lookups through unchecked
  (`DNS-FZ-24`).
- A second review of the finished code: hostile DNS packets, devices that stall or flood
  discovery, reused addresses, names that skip approval or rename a device, the disk
  filling up, leftovers of deleted history and of the access token in files, the mail
  password, and the upgrade script. [SECURITY.md](SECURITY.md) has each fix and its test.
- The access token is no longer kept in a cookie, which other web services on the same
  machine could read. Scripts that sent the cookie must send `X-HomeRadar-Token`.
- The weekly email no longer contains websites or addresses, and the Privacy page lists
  every download. `HOMERADAR_LIST_DOWNLOADS=false` stops them all.
- "Delete history" also cleans the disk and, if you want, replaces older backups. A device
  can be forgotten from its details.
- Upstream DNS is still plaintext, the dashboard is plain HTTP on the home network, and the
  phone apps cannot yet tell the appliance from another machine at its address. See
  [SECURITY.md](SECURITY.md).

### Docs

- The pre-overhaul audit record, including the reliability and test-quality audit, under
  `docs/overhaul/`.
- `docs/CONFIGURATION.md`, a reference for every `HOMERADAR_*` environment variable,
  generated from `backend/config.py` by `scripts/gen_config_docs.py`.
- `docs/TRUST_SCORE.md`, explaining exactly how device health scores and the six-part
  household grade are calculated.
- README rewritten for 2.0 and translated (`README.es.md`); a family guide for parents in
  English and Spanish (`docs/FAMILY_GUIDE.md`, `docs/es/GUIA_FAMILIAR.md`).
- `SECURITY.md` rewritten: threat model, access rules, fixed findings and tracked ones.
- `NOTICE.md`: block lists are downloaded at runtime under their publishers' licences
  (HaGeZi and OISD GPL-3.0, StevenBlack MIT) and are not shipped with Home Radar.
- `docs/overhaul/RESULTS.md`: what the overhaul changed and how it was verified.
- `docs/TROUBLESHOOTING.md`: port 53 and systemd-resolved, Docker Desktop bridge mode, port
  8000 conflicts, lost pairing codes, desktop startup failures, DNS rollback, empty
  blocklists.
- `docs/EVALUATOR_QUICKSTART.md`, a five-minute path for judges, teachers and reviewers, and
  `scripts/demo.py`, the one command it starts with: the real appliance with a simulated
  household, on this computer only, gone when it stops. `HOMERADAR_DEMO_SEED` does the same
  for a hosted demo.
- `docs/CODE_TOUR.md`, ten stops through the code for students, each with a small exercise.
- Pictures of Home, a device, What to block, Family, Privacy and Live view, taken from the
  demo household by `e2e/scripts/screenshots.mjs`, in English and Spanish, light and dark.
- `scripts/check_docs.py`, part of the test suite: broken links, missing files, unknown
  settings and unused pictures in the documentation.
- README "Try it" section; feature list, security wording, install commands and the CI
  description corrected; `docker run` examples set `TZ`; the Android download is noted as a
  debug build.
- Install, upgrade and restore steps followed literally on Debian 13 and with Docker, and
  corrected where they did not work.
- Old-laptop guide rewritten around Debian netinst plus `setup.sh` or Docker, with the
  limits of the USB image documented (`SHIP-24`).
- `docs/SECURITY_PIPELINE.md` now describes the Isolation Forest habit model honestly,
  alongside the statistical baselines.
- `docs/ARCHITECTURE.md` rewritten for 2.0 from the code.
- `docs/CONTRIBUTING.md` documents lint and test commands that work.
