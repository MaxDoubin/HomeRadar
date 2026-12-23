# Overhaul branches and how they are merged

`claude/program-overhaul-post-election-iuk0e4` holds the merged overhaul. All the helper
sessions below (groups A, B and F, the DNS fuzz harness, the load harness and the
mutation-testing work) are merged into it. The burst branches are being merged as themed
sets, described further down. What was verified and what was not is in
[RESULTS.md](RESULTS.md).

## Helper sessions (larger work)
| Branch | What it holds |
|---|---|
| claude/overhaul-group-a | MERGED (0d8dccb). Honest trust scores (one computation, explicit base), fair grade with "how to raise it", threats vs trackers stats, blocklist status, device renaming |
| claude/overhaul-group-b | MERGED (6450b22). The category list URLs were checked on 2026-12-08 and six of seven were dead; they now point at HaGeZi `wildcard/*-onlydomains.txt` (medium threat and gambling variants) and the URLhaus source is removed because abuse.ch needs an Auth-Key. Before release: confirm that downloading the GPL-3.0 HaGeZi lists at runtime is acceptable. DNS: decision pipeline, allowlists, SafeSearch, bypass detection (already merged in part), plus hardening for slow TCP clients, async logging, upstream reply validation, blocklist reload, failover |
| claude/overhaul-group-f | MERGED (87c2fc6). Host/Origin allow-list (DNS rebinding), WebSocket Origin check, CSRF on /pair/start, shared snapshot off the event loop, sargable queries and covering index, size limits. All API fuzz regressions (FZ-01..08) now run as ordinary tests; FZ-06 (`path` in GET /blocklists) was fixed during the merge |
| claude/overhaul-fuzz-dns | MERGED (ef3a2e7). DNS fuzz harness (tests/fuzz/) with one regression test per finding (DNS-FZ-01..21). Most were fixed by group B, the last four by the `dnsfix` set |
| claude/overhaul-soak | Load and endurance harness (scripts/loadtest/) and docs/perf/ |
| claude/overhaul-mutation | Mutation-testing config, new tests, docs/quality/MUTATION_TESTING.md |

## Burst branches (small, independent, about 10 minutes each)
burst-01 Spanish Protection pages · 02 Spanish Internet health · 03 Spanish Privacy/Your data ·
04 Spanish Traffic/protection controls · 05 fix the last failing frontend test (Live view Spanish) ·
06 honest sidebar blocklist status · 07 calm trust score display · 08 threats vs trackers tiles ·
09 demo.js responses for new endpoints · 10 Family page · 11 approve-before-access controls ·
12 email/digest schedule settings · 13 friendly device names · 14 README for 2.0 · 15 README.es.md ·
16 i18n dictionary consistency test · 17 E2E specs for new pages · 18 axe accessibility sweep ·
19 language choice in setup · 20 bilingual kiosk · 21 family guide (EN/ES) · 22 report card impact ·
23 backend integration tests · 24 CHANGELOG 2.0 · 25 grade actions card · 26 device filters/sort ·
27 keyboard shortcuts · 28 printable DNS setup sheet · 29 ARCHITECTURE for 2.0 · 30 OpenAPI tags + docs/API.md ·
31 what's-new dialog · 32 alert approve/block actions · 33 household timezone · 34 DNS decision matrix tests ·
35 lazy-loaded pages · 36 rich demo household · 37 SECURITY.md for 2.0 · 38 Spanish for backend text ·
39 mobile protection card · 40 dark-mode polish for new pages

Branch names are `claude/overhaul-burst-NN`. They were written from an older base, before
the core groups were merged, so they are not merged one by one. They are brought onto the
current code as themed sets, each on a local branch `overhaul/set-<name>` that starts at
the integration head, is finished and tested there, and is then merged in turn:

| Set | Holds |
|---|---|
| `home` | Home and report card: threats vs trackers tiles, grade actions, report card impact |
| `devices` | Devices page and drawer: calm trust display, friendly names, filters, Spanish for backend text |
| `shell` | App shell: honest sidebar list status, Family page, language choice in setup, keyboard shortcuts, What's new dialog |
| `protection` | Protection and Settings: Spanish Protection and Traffic pages, new-device approval controls, email settings, printable setup sheet, alert Approve/Block, household time zone |
| `spanish` | Remaining Spanish pages (Internet health, Privacy) and the dictionary consistency test |
| `backend` | Demo household and demo responses, integration tests, DNS decision matrix tests |
| `docs` | README (English and Spanish), family guide, changelog, architecture, security policy, [RESULTS.md](RESULTS.md) |
| `mobile` | Mobile protection card, bilingual kiosk, end-to-end specs |
| `dnsfix` | MERGED. The last four DNS fuzz findings (DNS-FZ-03, -13, -15, -20) and three found while fixing them (DNS-FZ-22, -23, -24). Nothing in the DNS regression file is marked as an expected failure any more |

Several sets touch the same files (`App.jsx`, Overview, the device drawer, settings
sections, the Spanish dictionaries, the README), so they are merged one at a time with the
full backend and frontend suites run after each.

## Last step: the documentation

The `overhaul/fin-*` branches describe and change the same pages, so what the documentation
says is only true once they are all in. Their order does not matter to git. Before the
result is pushed or released, this does:

1. **`fin-categories` must be in.** Steps 4 and 5 of the
   [five-minute quick start](../EVALUATOR_QUICKSTART.md) use its "Check it for" and "What to
   block". Until then `tests/test_docs.py` lets exactly these two names pass; once
   `frontend/src/components/WhatToBlock.jsx` exists it demands them like every other name.
2. **Family guides, "Blocking kinds of websites":** keep one version. It has the picture, the
   table of starting points and "Which choice counts?". The README no longer says that the
   category switches have no screen or that DNS findings are open; do not bring either back.
3. **Privacy page, block lists:** `fin-security` rewrites these entries and adds
   `HOMERADAR_LIST_DOWNLOADS`. Keep its version of `backend/privacy.py` and its Spanish.
4. **Walk through the quick start.** `cd e2e && npx playwright test quickstart` does the eight
   steps against the real demo. Then do them once by hand.
5. **Take the pictures again, last of all**, after every branch that changes a page
   (`fin-look` above all): `cd e2e && node scripts/screenshots.mjs`. Look at each one and read
   its alt text next to it, in `README.md`, `README.es.md`, the quick start and both family
   guides, in English and Spanish.
6. **Read [SECURITY.md](../../SECURITY.md) and [RESULTS.md](RESULTS.md) once more** after
   `fin-security`, `fin-backend`, `fin-release` and `fin-drills`: they list what is open and
   which drills were not run, and these branches change both.

## Known gaps found during the overhaul

Status of the gaps recorded while the groups were being built:

- **Threat category had no feed.** Fixed: group B added the category lists, including
  malware & phishing.
- **Unpaired LAN clients could read `/protection`, `/internet-health`, `/scores`,
  `/timeline`, `/impact` and `/people`.** Fixed in the security review (`84f9cfb`); every
  route is now enumerated by `tests/test_trust_boundary_review.py`.
- **SECURITY.md status table.** Updated by the `docs` set to match the merged code.
- **Blocked-DNS alert dedupe.** Fixed: the proxy passes an explicit
  `blocked-dns:<category>:<domain>` key and only threat blocks raise alerts.
- **`backend/discovery/oui_data/mac-vendors.txt` is unused.** Removed by the `backend` set.
- **Settings SafeSearch text said "and other search engines".** Reworded by the
  `protection` set; only Google, Bing and DuckDuckGo are rewritten.
- **Runtime download of the GPL-3.0 HaGeZi lists.** The position is stated in
  [NOTICE.md](../../NOTICE.md): the lists are fetched by each appliance and are not
  shipped. Still worth the owner's confirmation before a release.
- **DNS fuzz findings.** Fixed by the `dnsfix` set; the list is in
  [SECURITY.md](../../SECURITY.md#fixed).
- **Category switches had no dashboard screen.** Added after these sets as the "What to
  block" panel (Protection page, each device, each person).
- **Still open:** the load drills that never ran ([RESULTS.md](RESULTS.md)).
