# Mutation testing

Tool: mutmut 3.10 (backend), StrykerJS config provided for frontend (not run, see below).

## Scores (killed / total mutants)

| Module | Before | After | Notes |
|---|---|---|---|
| backend/security.py | 129/223 (58%) | 199/223 (89%) | all 24 survivors equivalent (header-name case, `call_next(None)`, `None` vs `False`) |
| backend/pairing.py | 156/198 (79%) | 191/198 (96%) | 7 survivors equivalent (default-arg mutations, `token_urlsafe(None)`) |
| backend/dns/policy.py | 137/169 (81%) | 163/169 (96%) | survivors are logging/`or True` noise |
| backend/dns/blocklists.py | 238/287 (83%) | not measured (run stopped); 14 new tests target every listed survivor | |
| backend/dns/cache.py | not measured | not measured | tests written (TTL, LRU, EDNS OPT, counters) |
| bedtime, trackers, maintenance, models, proxy, trust_scoring, frontend | not run | not run | out of time (session restart + usage limit) |

Raw survivor diffs: `docs/quality/raw/{before,after}/`.

## Key gaps found
- The suite only ever called the middleware as loopback `testclient`; the remote-client auth path (401/403, token via header/bearer/cookie, demo-mode denials, fail-closed on verify errors, security headers on denials) was unverified.
- Pairing lockout boundaries (5th failure, 300 s, expiry edges, counter reset) and TTL clamps were unverified.
- Quiet-hour boundaries (start inclusive, end exclusive, across midnight, seconds) and `next_schedule_change` were weak.

## Bug found
`backend/dns/policy.py:30-36` `_parse_time` accepts offset times like `21:00+02:00`; `is_valid_clock` returns True so policy validation passes, then `in_window` compares aware vs naive times and raises `TypeError` on every DNS query for that device. Reproducer: `evaluate_policy({"block_start":"21:00+02:00","block_end":"07:00"},"a.com",datetime(2026,1,1,22,0))`. **Fixed** when this work was merged into the 2.0 overhaul: `_parse_time` drops the offset, so a stored value keeps enforcing its quiet hours as household wall-clock time, and `is_valid_clock` refuses offset times on new input. The former `xfail(strict=True)` tests (`tests/test_dns_mutants.py::test_offset_clock_values_do_not_crash_policy_evaluation` and fuzz case DNS-FZ-06) are now ordinary regression tests.

## New tests
`tests/test_security_mutants.py`, `tests/test_pairing_mutants.py`, `tests/test_dns_mutants.py`.

## Changes made when merging into the 2.0 overhaul
The scores above and the raw files were measured on this branch's own base, before the security and DNS hardening landed. The tests were then brought in line with the hardened code, so the numbers have not been re-measured against it:
- Pairing: lockout state lives in process memory with a per-client-IP budget (5) and a global cap (20), and a redeem attempt while no code is pending is refused without being counted. The lockout tests assert those rules (plus per-IP isolation and the global cap) instead of the old settings-table counters.
- Security middleware: `/pair/local-token` also needs the `X-HomeRadar-Local: 1` header, and is always refused to remote demo visitors; remote test clients address the appliance by a LAN Host.
- Blocklists: downloads are faked at `backend.dns.blocklists._open_once`; reads are chunked and an oversize body is refused, not truncated; lines of several words that are not a hosts entry, and option-limited adblock rules, are ignored; IDN entries are stored as punycode.
- DNS cache: the key also carries the EDNS, DO, CD and RD bits.

## Rerun
```
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt mutmut pytest-timeout
scripts/mutation/run_backend.sh backend/security.py after   # or `before` (ignores *_mutants.py tests)
```
Output goes to `docs/quality/raw/<label>/`. `setup.cfg` holds the mutmut config; the script rewrites `paths_to_mutate` temporarily. Use `--timeout` (already set) because some DNS proxy tests hang when a mutant raises.

Frontend: `cd frontend && npm install --no-save @stryker-mutator/core @stryker-mutator/vitest-runner && npx stryker run` (config: `frontend/stryker.config.mjs`; targets insights.js, api.js). Not executed.
