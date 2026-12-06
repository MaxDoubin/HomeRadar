# Overhaul branches still to merge

`claude/program-overhaul-post-election-iuk0e4` holds the merged overhaul. It contains the
code splits, groups C/D/E/G/H, partial B, the API fuzz harness, and dashboard tracks
U1-U8 and I1-I5. The branches below were still being built when the session ended. Merge
each one, then run the full backend and frontend suites.

## Helper sessions (larger work)
| Branch | What it holds |
|---|---|
| claude/overhaul-group-a | DONE at 0d8dccb (1164 backend tests pass). Honest trust scores (one computation, explicit base), fair grade with "how to raise it", threats vs trackers stats, blocklist status, device renaming |
| claude/overhaul-group-b | DONE at 6450b22 (959 tests pass). Before release: check the category list URLs on a real network (never fetched), and confirm that downloading the GPL-3.0 HaGeZi lists at runtime is acceptable. DNS: decision pipeline, allowlists, SafeSearch, bypass detection (already merged in part), plus hardening for slow TCP clients, async logging, upstream reply validation, blocklist reload, failover |
| claude/overhaul-group-f | DONE at 87c2fc6. It conflicts with the merged branch in backend/security.py, main.py, alerts/email_digest.py and api/alert_routes.py, so merge it carefully. Host/Origin allow-list (DNS rebinding), WebSocket Origin check, CSRF on /pair/start, shared snapshot off the event loop, sargable queries and covering index, size limits. Once merged, remove the strict xfail markers in tests/fuzz_api/test_regressions.py |
| claude/overhaul-fuzz-dns | DONE at ef3a2e7: 28 strict-xfail regressions (DNS-FZ-01..21). Group B should fix them. DNS fuzz harness (tests/fuzz/) and strict-xfail regression tests |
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

Branch names are `claude/overhaul-burst-NN`. Some may be missing if an agent did not
finish. Several touch the same files (Overview, App.jsx, ReportCard, styles/index.css,
i18n dictionaries), so merge them one at a time and re-run the tests after each.

## Known gaps found during the overhaul (fix before release)
- **Threat category has no feed** (fixed on claude/overhaul-group-b: B2 adds category lists, including Malware & phishing). The DNS proxy passes only the community blocklist, and its
  hits are labelled `ads_trackers`. No malware or phishing list feeds the `threat` category,
  so "threats stopped" stays at 0. Add a malware/phishing source labelled `threat` (group B's
  category work was not finished) or split the community lists by category.
- `backend/discovery/oui_data/mac-vendors.txt` is unused; the lookup reads
  `backend/discovery/data/oui_vendors.json`. Delete it.
- The Settings SafeSearch text says "and other search engines", but only Google, Bing and
  DuckDuckGo are rewritten.
- Group A changed alert dedupe so that all "Blocked DNS request" alerts for one device share
  one key. The proxy should pass `alert_key=f"blocked-dns:{category}"`, or stop alerting on
  non-threat categories.
- After group F merges, update SECURITY.md's status table (from burst-37) and remove the
  fixed fuzz xfail markers.
