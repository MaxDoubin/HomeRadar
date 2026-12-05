# tests/fuzz_api: API fuzzing & attack harness

Everything here runs only against instances it starts itself (127.0.0.1, temp data dir, high port,
mDNS off, ARP scan interval 86400). Nothing talks to an external host.

| File | What it does |
|---|---|
| `server.py` | starts an isolated real uvicorn instance (optionally `HOMERADAR_DEMO_MODE=true`), helpers for tokens/pairing/log tracebacks |
| `remote.py` | in-process app whose ASGI `client` is a LAN address (192.168.1.50): the only way to exercise the "other device on the Wi-Fi" code path, since a real socket on this box is always loopback |
| `test_schemathesis.py` | schemathesis over `/openapi.json`; `FUZZ_MODE=remote-none｜remote-wrong｜remote-valid｜local-valid｜demo-local`; records 5xx, unhandled exceptions, stack-trace/path leaks, schema violations and any non-public operation that succeeds without a valid token to `FUZZ_OUT` JSON |
| `attack_paths.py` | encoding / trailing-slash / dot-segment / method tricks against the auth prefix list (remote peer, no token) |
| `attack_local.py` | loopback-peer attacks: rebinding Host, hostile Origin, CSRF content-types, XFF/X-Real-IP/Forwarded, cross-site WebSocket |
| `attack_inputs.py` | `/backups/{name}` traversal, deep/huge JSON, 200k DNS records, 300 slow connections |
| `attack_pairing.py` | live brute-force burst against `/pair/claim` |
| `attack_ws.py` | `/ws` bad token, 200 MB frame, 900-connection flood, revocation |
| `attack_stored.py` | XSS/CRLF payloads in hostname / vendor / alert / household name; checks content types, kiosk, digest |
| `test_regressions.py` | one `xfail(strict=True)` test per finding below (runs in the normal suite) |
| `run_all.sh` | everything in parallel |

Setup: `python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt schemathesis websockets httpx`.

## Findings (all unfixed at time of writing; the xfail test flips to XPASS-failure once fixed)

| ID | Sev | Summary | Reproducer | Root cause | Fix |
|---|---|---|---|---|---|
| FZ-01 | High | DNS rebinding: any Host reaches loopback trust, so a web page can read the token and everything else | `curl -H 'Host: evil.example' http://127.0.0.1:8000/pair/local-token` -> 200 + token | `security.py:150` trusts the peer address only | reject requests whose Host is not localhost/127.0.0.1/[::1]/configured name (middleware + `/ws`) |
| FZ-02 | High | Cross-site WebSocket hijack: `/ws` streams device/alert snapshots to any Origin | `python -c "import asyncio,websockets;..."` see `attack_local.py` (Origin https://evil.example, no token -> snapshot) | `websocket.py:57-66` | validate Origin vs Host; or require the token even for loopback browsers |
| FZ-03 | Low/Med | CSRF: `POST /pair/start` from any Origin, no token, simple content-type, issues a pairing code | `curl -XPOST -H 'Origin: https://evil.example' -H 'Content-Type: text/plain' http://127.0.0.1:8000/pair/start` | `security.py:23` bootstrap path allowed for loopback | Origin/Host check; require custom header |
| FZ-04 | Low | Pairing lockout race: ~20 guesses evaluated per window instead of 5 with 32-64 parallel requests | `attack_pairing.py` / `test_fz04` | `pairing.py:116-125` check-then-increment not atomic | single `UPDATE ... RETURNING` or a process lock |
| FZ-05 | Low | HTTP 500 (OverflowError) for ids >= 2**63 on every `/devices/{id}*`, `GET /traffic?device_id=`, and `bytes_sent`/`bytes_received` > 2**63 | `curl -H 'X-HomeRadar-Token: T' http://127.0.0.1:8000/devices/9223372036854775808` | `models.py:166`, `:277`, `:308`; unbounded pydantic ints | `Path(ge=1, le=2**63-1)`, `Field(le=2**63-1)` |
| FZ-06 | Low | `GET /blocklists` discloses absolute server path | `curl -H 'X-HomeRadar-Token: T' .../blocklists` -> `"path":"/.../blocklist.txt"` | `dns_routes.py` | drop the field |
| FZ-07 | Low | CR/LF accepted in `household_name`; digest subject then contains a newline and `send_digest` raises ValueError (500 on `/digest/send`, breaks the weekly digest). No header injection (stdlib refuses) | `PATCH /settings {"household_name":"a\r\nBcc: x"}` then `POST /digest/send` with SMTP configured | `settings_routes.py` validators, `email_digest.py:27` | reject control chars; catch ValueError |
| FZ-08 | Low | No size limit: 5 MB `custom_dns_records` stored, echoed on every `/settings`, re-parsed per DNS query; 20 MB bodies accepted | `attack_inputs.py` | `settings_routes.py` `_records_json`, `proxy.py:370` | cap length/entries, body-size middleware |

Informational: uvicorn's default `proxy_headers` rewrites the client from `X-Forwarded-For` for peers in 127.0.0.1, contradicting the `security.py` docstring (spoofing can only make a peer look *less* local); `/openapi.json` is public; `/health` is public and exposes disk free/total.

No vulnerabilities found in: remote-peer auth (all operations 401/403 with no/wrong token in 4 modes), path/encoding bypasses, `/backups/{name}` traversal, token comparison (`hmac.compare_digest`), stored XSS (React text nodes + JSON content-types + `nosniff`; kiosk only writes numbers), WS bad-token/oversize/revocation.
