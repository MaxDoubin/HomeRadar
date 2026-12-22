# DNS fuzz harness

Fuzzes `backend/dns/` (proxy, cache, policy, blocklists). **Everything stays on 127.0.0.0/8**: the appliance's
upstream is a local fake server, never a public resolver.

| file | what |
|---|---|
| `fake_upstream.py` | dnslib UDP+TCP fake upstream; behaviour chosen by the first query label (`slow500.`, `garbage.`, `drop.`, `wrongid.`, `wrongq.`, `tc.`, `big.`, `cname.`, `ttlN.`, `srcport.`, `nxdomain.`) |
| `common.py` | packet builders, structure-aware mutator (header lies, compression loops, odd label bytes, EDNS), reference oracle |
| `fuzz_inprocess.py` | one worker per core; targets `wire process cache policy blocklist tcpframe`; oracles for blocked/allowed decisions |
| `fuzz_wire.py` | starts the real appliance (`python -m backend.main`) on a high port, then runs phases: `baseline garbage blocked amplify slowloris connflood slowupstream failover cachepoison reflect alertflood udpflood`; each phase gets a fresh appliance and reports RSS/fds/threads, probe qps/latency/success, recovery time |
| `test_dns_fuzz_regressions.py` | one test per bug (IDs `DNS-FZ-nn`): a plain regression test once fixed, `xfail(strict=True)` while still open; part of the normal suite |
| `findings/` | JSON output + hex reproducers (git-ignored) |

## Run
```bash
.venv/bin/python -m tests.fuzz.fuzz_inprocess --seconds 300 --procs 4          # all targets
.venv/bin/python -m tests.fuzz.fuzz_wire --phases blocked,cachepoison,reflect  # quick correctness phases
.venv/bin/python -m tests.fuzz.fuzz_wire --phases all --seconds 20             # includes floods (can eat GBs of RAM on today's code)
.venv/bin/pytest tests/fuzz -q                                                 # regressions (~10 s)
```
Pointing at new code: `FUZZ_BACKEND_ROOT=/path/to/checkout` (in-process) and `FUZZ_PYTHON=/path/to/venv/python` +
run from that checkout (wire). When a bug is fixed its test XPASSes (strict => red): delete the `xfail` marker.
Loopback aliases 127.0.0.2/3/4 are used as source addresses for the paused / quarantined / rule-bearing devices.

## Notes
* Only 4 cores are available in the cloud box; attackers and appliance share them, so qps numbers are pessimistic.
* `atheris` installs on this Python; `atheris_dns.py` is a coverage-guided entry for the parse/cache path.
* Status: DNS-FZ-01..24 are all fixed and are plain regression tests; nothing is `xfail` right now.
* The in-process `process` oracle only judges block/allow for a single standard QUERY (responses are dropped,
  other opcodes get NOTIMP, QDCOUNT != 1 gets FORMERR). Its stub upstream CNAME-cloaks every name starting with
  `c` onto a blocked host, so the CNAME screening and the 0x20 question echo are fuzzed too.
