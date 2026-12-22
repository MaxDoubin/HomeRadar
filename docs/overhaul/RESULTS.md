# Home Radar 2.0 overhaul: what changed and how it was checked

A one-page summary for judges, reviewers and future contributors. Every number here is
copied from the file named next to it; nothing was measured for this page. Where a check
was planned and did not run, it says so.

## Where it started

Home Radar placed third in the 2026 Congressional App Challenge (Nevada District 3). Before
any 2.0 code was written, ten areas of the project were audited and each claim was handed
to a second reviewer who tried to refute it. The record is in [audit/](README.md): ten
files, 208 numbered findings (for example `DNS-01`, `API-01`, `FE-12`, `SHIP-06`).

The audit's headline problems, in its own words:

- A fresh install blocked nothing, because no list was ever downloaded
  ([audit/backend-dns.md](audit/backend-dns.md), [audit/platform.md](audit/platform.md)).
- Every blocked ad or tracker became a warning alert and counted as a "threat blocked"
  ([audit/backend-dns.md](audit/backend-dns.md)).
- Every device showed a trust score of 50 until the first scoring pass, and the explanation
  was computed from different data than the number
  ([audit/backend-intelligence.md](audit/backend-intelligence.md)).
- A wrongly blocked website could not be unblocked ([audit/product.md](audit/product.md)).
- Loopback trust had no Host or Origin check, which allowed DNS rebinding and cross-site
  WebSocket access ([audit/backend-api-platform.md](audit/backend-api-platform.md)).
- A slow TCP client, a dead upstream or a large history could stop DNS or freeze the API
  ([audit/reliability-tests.md](audit/reliability-tests.md)).

## What 2.0 changed

| Area | Change |
|---|---|
| Honest numbers | Only `threat` blocks are threats and raise alerts. Blocks are counted as threats, trackers or other. Device scores start at 100 and deduct only for evidence; the household grade is six explained components with ranked actions ([../TRUST_SCORE.md](../TRUST_SCORE.md)) |
| DNS | One ordered decision for every lookup; category lists (malware & phishing, ads & trackers, adult, gambling, social media, gaming, streaming); allow lists that work; SafeSearch for Google, Bing and DuckDuckGo and YouTube Restricted Mode; bypass detection; lists downloaded on first start with retry ([../ARCHITECTURE.md](../ARCHITECTURE.md)) |
| DNS robustness | Separate bounded worker pools, per-client rate limit and TCP caps, validated upstream replies, logging off the answer path |
| Family | People with devices, timed pauses, school-night and weekend bedtimes, new-device approval and guest passes ([../FAMILY_GUIDE.md](../FAMILY_GUIDE.md)) |
| Visibility | Protection page with self-test and setup guide, activity timeline, weekly summary and email, internet health with outage history, router checkup |
| Privacy | Outside-connections list, retention settings, export, confirmed deletion |
| Security of the appliance | Host allow-list, Origin checks, strict pairing lockout, token required for every household read from another device, body limit, versioned migrations, atomic backups and a restore script ([../../SECURITY.md](../../SECURITY.md)) |
| Dashboard | Spanish with a language picker, dark mode, phone layout, accessible dialogs, keyboard shortcuts |
| Shipping | Hardened desktop shell, Docker image, systemd unit and CI; releases gated on tests |

The full list is in the [changelog](../../CHANGELOG.md).

## How it was verified

### Tests in the normal suite

- Backend: pytest under `tests/`, run in CI on Python 3.11, 3.12 and 3.13 with a coverage
  floor of 88% (`.github/workflows/tests.yml`).
- Dashboard: Vitest under `frontend/src/`, plus a production build and ESLint with zero
  warnings allowed.
- Browser end to end: Playwright under `e2e/` (`.github/workflows/e2e.yml`).
- Static analysis: Ruff, Mypy and Bandit in the main workflow; dependency audits, CodeQL,
  shell, Dockerfile and secret scanning in `.github/workflows/deep-audit.yml`.
- `tests/test_trust_boundary_review.py` builds its route list from the routers themselves
  and asserts that an unpaired device on the LAN is refused on every route, that a wrong
  token is refused, and that every change needs the token even from the appliance's own
  screen. A new route outside the boundary fails the suite.

The pass counts for the final merged branch belong with that branch's pull request, not
here: this page is written before the last merges.

### API fuzzing and attack harness: [tests/fuzz_api/](../../tests/fuzz_api/README.md)

Schema-driven fuzzing of every operation in five trust modes, plus hand-written attacks:
path and encoding tricks, DNS-rebinding Hosts, hostile Origins, forwarded headers,
cross-site WebSocket, pairing brute force, oversized bodies and frames, connection floods,
and stored XSS and CR/LF payloads. It runs only against instances it starts on loopback.

Result: eight findings, FZ-01 to FZ-08 (two rated High: DNS rebinding and cross-site
WebSocket). **All eight are fixed**, each with a passing regression test in
`tests/fuzz_api/test_regressions.py`. The harness found no flaw in remote-peer
authentication, path handling, backup-name traversal, token comparison or stored XSS.

### DNS fuzzing harness: [tests/fuzz/](../../tests/fuzz/README.md)

In-process fuzzing of the wire parser, cache, policy and block-list code with a
structure-aware mutator and reference oracles, and a wire-level harness that starts the
real appliance against a local fake upstream and runs phases such as garbage, slowloris,
connection flood, slow upstream, failover, cache poisoning, reflection and UDP flood.

Result: 24 findings, DNS-FZ-01 to DNS-FZ-24. **All are fixed**, each with a passing
regression test in `tests/fuzz/test_dns_fuzz_regressions.py`. The last seven to land:

| ID | What was wrong | Now |
|---|---|---|
| DNS-FZ-03 | A stored per-device rule in wildcard or leading-dot form never matched | Read as "this site and everything under it" |
| DNS-FZ-13 | CNAME cloaking: names inside a reply were not checked | Every name a reply points at is checked for the asking device; a family's own allow is respected, except for dangerous names |
| DNS-FZ-15 | Cached replies did not echo the query's letter case (0x20) | Every reply copies the question as asked |
| DNS-FZ-20 | A small EDNS query could get a UDP reply about 88 times larger | UDP replies are at most 1232 bytes (512 without EDNS); longer ones move to TCP; `ANY` gets one small local record |
| DNS-FZ-22 | The packet handler answered a stray response packet from outside the home (not reachable over the network) | Response packets are never answered |
| DNS-FZ-23 | List lines like `999.999.999.999` were stored as domains | Not stored |
| DNS-FZ-24 | A damaged stored rule list made every check for that device fail | Unreadable entries are ignored |

[SECURITY.md](../../SECURITY.md) explains who each one mattered to.

### Mutation testing: [../quality/MUTATION_TESTING.md](../quality/MUTATION_TESTING.md)

mutmut on the security-critical backend modules, with new tests written for the surviving
mutants. Killed mutants, before and after the new tests:

| Module | Before | After |
|---|---|---|
| `backend/security.py` | 129/223 (58%) | 199/223 (89%); the 24 survivors were judged equivalent |
| `backend/pairing.py` | 156/198 (79%) | 191/198 (96%) |
| `backend/dns/policy.py` | 137/169 (81%) | 163/169 (96%) |
| `backend/dns/blocklists.py` | 238/287 (83%) | not re-measured; 14 new tests target the listed survivors |

What did not run: `backend/dns/cache.py` was not measured (tests were written); bedtime,
trackers, maintenance, models, the DNS proxy, trust scoring and the whole frontend (a
StrykerJS config exists) were not run. The scores were measured before the security and
DNS hardening merged; the tests were then updated to the hardened code and the scores were
**not** measured again. The work also found one real bug (a bedtime written with a time
zone offset raised an error on every lookup for that device), which is fixed.

### Load and endurance: [../perf/SUMMARY.md](../perf/SUMMARY.md)

That file is headed "INCOMPLETE", and this is what it supports.

Measured, on the code **before** the performance fixes, on a 4-core VM with a 4.95
million-row database:

- DNS capacity: no loss up to 200 queries per second, 0.03% loss at 250, 28% loss at 300.
  Sustainable load was about 200 to 250 queries per second.
- After an overload the proxy answered nothing for about 165 seconds.
- With one dashboard open on that database, `/dashboard` took 10 to 30 seconds and the
  live socket delivered no snapshots.

Not done: the 2 to 3 hour endurance run (stopped after about 15 minutes), the 10x burst
drill, the upstream-outage drill and the restart-under-load drill. No conclusion about
memory growth or leaks can be drawn.

The fixes those measurements called for were then made (bounded DNS queues, work moved off
the event loop, indexed time filters, one shared snapshot). Their effect was measured
separately on a synthetic 1,000,000-row database in
[group-f-perf.md](group-f-perf.md): for example the 24-hour traffic summary went from
1473 ms to 46 ms. **The load harness has not been re-run against the fixed code**, so the
capacity figures above describe the old code and there is no after-fix capacity number.

## What is still open

- Upstream DNS is plain port 53; there is no DNS-over-TLS, DNS-over-HTTPS or DNSSEC
  validation. The dashboard is plain HTTP on the LAN.

- The endurance and failure drills listed above, and a re-run of the load harness.
- Mutation testing beyond the four modules in the table.
- The iOS companion changes were written without a Swift toolchain and have not been run
  on a device.
- Real-network validation on several old machines, a physical ISO boot test and a
  week-long household run.
