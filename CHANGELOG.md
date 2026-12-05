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

- **Protection you can see and control.** New Protection page: check whether a website is
  blocked and why, keep an allow list, turn on SafeSearch and YouTube Restricted Mode, and
  see when a device tries to get around the filter.
- **Built for families.** People profiles (kid, teen, adult, guest) that own devices,
  "pause the internet" timers, and separate school-night and weekend bedtimes.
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

### Added

**DNS protection**

- One ordered decision pipeline (`backend/dns/decision.py`): every lookup returns an
  action, category, reason, source and matched rule.
- `block_category` recorded for every blocked lookup (additive migration for existing
  databases), with the category list in `backend/dns/categories.py`.
- Household and per-device allow lists that actually unblock sites.
- SafeSearch and YouTube Restricted Mode, household-wide or per device.
- Bypass resistance and detection of encrypted-DNS use.
- Protection status, step-by-step DNS setup guidance and a DNS self-test.
- Dashboard controls for all of the above: website check, allow list, safe search and
  bypass settings, also embedded per device in the device drawer.

**Family and access**

- People profiles (kid/teen/adult/guest) that own devices, `/people` endpoints and a
  per-person summary.
- Timed pauses per person or per device that expire on their own.
- Weekly school-night (Sun–Thu) and weekend (Fri–Sat) bedtimes; the original single
  bedtime still works unchanged.
- Approve-before-access quarantine (`off`, `block` or `guest_limited`; off by default) and
  guest passes that expire back to quarantine.

**Activity and reporting**

- Activity timeline (`GET /timeline`, cursor-paginated), weekly summary
  (`/timeline/weekly-summary`) and impact numbers (`/impact`), with Timeline, weekly
  summary and lifetime impact cards in the dashboard.
- New devices, approvals and blocks, alerts raised and resolved, and protection and
  device-policy changes are now written to the activity log.
- Weekly digest email: SMTP settings API, test send and a scheduler.

**Network health and privacy**

- Internet health monitoring with outage history, and an Internet health page.
- Read-only router checkup (admin page exposure, UPnP port mappings).
- Privacy transparency, retention settings, history deletion and data export, with a
  "Your data" screen.

**Device discovery**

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
  `<html lang>` and the page title.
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
- API fuzzing harness (`tests/fuzz_api/`) with regression tests for eight findings. These
  are marked expected-to-fail: they document open issues and are not yet fixed.
- Real Ruff, Mypy, Bandit and ESLint configuration, and `npm run lint` (`SHIP-15`).
- Backend coverage floor of 88%, lint as a pull-request gate, a deeper Docker smoke test
  (dashboard, `/status` and a DNS query) and XCTest on an iOS simulator (`TST-05`).
- Dependabot for all ecosystems; Python 3.13 added to the test matrix.
- Root `VERSION` file and `scripts/check_version.py`, which fails when the desktop,
  frontend, backend, Android or iOS version identifiers disagree with it.

### Changed

- Only threat blocks raise alerts (deduplicated and in plain English) and set a warning
  threat level. Tracker and policy blocks are silent.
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
  settings, pre-fetches blocklists and restarts the previous service if an upgrade fails
  (`SHIP-07`, `SHIP-08`).

### Fixed

- The "new alert" highlight now clears on its own (`FE-01`).
- The live connection reconnects with backoff, stops when the page closes and sends you
  back to pairing when the phone is signed out (`FE-02`).
- A restored sign-in token is set again as the cookie the live connection needs (`FE-03`).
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
  answers NXDOMAIN.
- The desktop app stops its backend when it quits, including on Windows, and the backend
  exits if its parent disappears (`SHIP-02`).
- Desktop startup failures show one error page with retry and open-log actions instead of
  hanging (`SHIP-04`); the app keeps a stable port between launches (`SHIP-05`).
- The Linux desktop launcher works with or without the Chromium sandbox (`SHIP-21`).
- Packaged builds resolve device vendors again and the smoke test checks for it
  (`SHIP-06`, `SHIP-19`).
- The systemd unit no longer hides `/proc/net`, which the network scanner reads.
- Android: host parsing matches the HTTP client, guarded token reads, and a stalled live
  connection is detected and restarted.
- iOS: no stray socket reconnect after the token check.
- Removed stale "now requires pairing" wording and the contradictory instruction to open
  `http://<appliance-ip>:8000` from the appliance itself (it is `http://127.0.0.1:8000`).
- Corrected the clone URL case in `docs/CONTRIBUTING.md`.

### Security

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
- Known open items: the eight API fuzzing findings (for example `FZ-01`, Host header
  validation) have regression tests but are not fixed in this release.

### Docs

- The pre-overhaul audit record, including the reliability and test-quality audit, under
  `docs/overhaul/`.
- `docs/CONFIGURATION.md`, a reference for every `HOMERADAR_*` environment variable,
  generated from `backend/config.py` by `scripts/gen_config_docs.py`.
- `docs/TRUST_SCORE.md`, explaining exactly how device trust scores, the household score
  and the letter grade are calculated.
- `docs/TROUBLESHOOTING.md`: port 53 and systemd-resolved, Docker Desktop bridge mode, port
  8000 conflicts, lost pairing codes, desktop startup failures, DNS rollback, empty
  blocklists.
- `docs/EVALUATOR_QUICKSTART.md`, a five-minute path for judges and reviewers.
- README "Try it in 60 seconds (demo mode)" section; feature list, security wording,
  install commands and the CI description corrected; `docker run` examples set `TZ`; the
  Android download is noted as a debug build.
- Old-laptop guide rewritten around Debian netinst plus `setup.sh` or Docker, with the
  limits of the USB image documented (`SHIP-24`).
- `docs/SECURITY_PIPELINE.md` now describes the Isolation Forest habit model honestly,
  alongside the statistical baselines.
- `docs/ARCHITECTURE.md` directory tree matches the real `backend/` layout.
- `docs/CONTRIBUTING.md` documents lint and test commands that work.
