# Home Radar Security Policy

## Supported versions

Home Radar is still under active development. Security fixes are applied to the latest `main` branch and the newest release generated from it. This document describes Home Radar 2.0. The section "Security status in 2.0" lists what the overhaul audit and the fuzzing found, what was fixed, and what is still open.

| Version | Security updates |
|---|---|
| Latest release / `main` | Yes |
| Older development snapshots | No |

## Report a vulnerability privately

Please do not publish exploit details in a normal issue, discussion, pull request, or social-media post.

1. Open the repository's **Security** tab.
2. Choose **Advisories** and then **Report a vulnerability** or **New draft security advisory**.
3. Include the affected version or commit, impact, reproduction steps, logs, and a suggested fix when available.
4. Remove household IP addresses, MAC addresses, DNS history, tokens, API keys, and other personal network data from screenshots or logs.

## Threat model

Home Radar 2.0 is designed around two attackers.

**1. Someone on the home Wi-Fi.** A guest, a compromised smart device, or anyone who has the Wi-Fi password can reach the appliance's API port and its DNS port. This attacker must not be able to read the device inventory, the people in the household, traffic history, the activity timeline, alerts or settings, change anything, or obtain the management token without the pairing code shown on the appliance.

**2. A malicious website open in a browser on the appliance itself.** Home Radar trusts connections that arrive from loopback (the appliance's own screen, kiosk or desktop app) so first-time setup needs no password. A web page loaded in that same browser also connects from loopback, so it must not be able to use that trust to read data or the token (DNS rebinding, cross-site WebSocket, cross-site requests that ride on the dashboard's cookie).

Out of scope: an attacker with a shell or physical access on the appliance, a compromised router, an on-path attacker between the appliance and its upstream DNS servers (see "Security limitations"), an appliance deliberately exposed to the public internet, and instances started with `HOMERADAR_DEMO_MODE=true`. Demo mode lets every visitor read the dashboard without pairing and must never be enabled on a real household appliance.

## Deployment boundary

Home Radar is intended for a trusted home LAN or a properly secured private VPN. It is not designed to be exposed directly to the public internet.

- Keep TCP port 8000 behind the home router or private VPN.
- Do not forward the dashboard port from the public internet.
- Generate pairing codes only when adding a device.
- Rotate the management token (`POST /pair/regenerate`, or **Settings**) if a paired device is lost, sold, or compromised. Every paired device must then pair again.
- Keep the operating system, Docker Engine, and Home Radar image updated.
- Verify release downloads with `SHA256SUMS.txt`.
- Use a unique SMTP application password when email digests are enabled.
- Treat exported data and SQLite backups as sensitive household data.
- Behind a reverse proxy, clients must pair; see "Reverse proxies and host names" in [docs/INSTALL.md](docs/INSTALL.md).

## How access is decided

The rules live in `backend/security.py` (HTTP), `backend/api/websocket.py` (`/ws`) and `backend/pairing.py`. `tests/test_trust_boundary_review.py` enumerates every API route from the routers and fails if a new route is not behind them.

**Who counts as "the appliance itself".** A request is trusted as local only when all of these hold: the socket peer is a loopback address; the request carries no proxy header (`Forwarded`, `X-Forwarded-For`, `X-Forwarded-Host`, `X-Forwarded-Proto`, `X-Real-IP`, `Via`); and, if the browser sent an `Origin`, it is the same host and port as the `Host` it addressed (or an origin listed in `HOMERADAR_CORS_ORIGINS`). Uvicorn does not rewrite the client address from forwarded headers unless `HOMERADAR_TRUST_PROXY` is set.

**Host allow-list.** Every HTTP request and WebSocket handshake must address the appliance by a name it owns: `localhost`, loopback, `homeradar.local`, the machine's hostname (also with `.local`), its own interface addresses, the host in `HOMERADAR_PUBLIC_URL`, anything listed in `HOMERADAR_ALLOWED_HOSTS`, or a literal private, loopback or link-local IP address. The value must be a plain name or address with an optional numeric port. Anything else is answered with HTTP 421 (WebSocket: close code 4403). This is the defence against DNS rebinding. The check is skipped in demo mode, where the public hostname is not known in advance.

**What needs the management token.**

| Request | The appliance's own screen | Any other device |
|---|---|---|
| `GET /status`, `GET /health` | Full answer | Liveness only: `/status` returns `status` and `dns_enabled`; `/health` returns `status`, the database check result and whether DNS is enabled and listening |
| `POST /pair/claim` (redeem a pairing code) | Allowed | Allowed, rate limited |
| `GET /pair/local-token` | Allowed, and only with the `X-HomeRadar-Local: 1` header, which a cross-site page cannot send without a CORS preflight that is refused | Refused (403) |
| `POST /pair/start`, `GET`/`POST /setup` | Allowed without a token (the kiosk shows a pairing code; first-run setup) | Token required (403 without). `POST /setup` needs the token once setup is complete, even locally |
| Every other read: devices, alerts, traffic, timeline, people, scores, protection status, internet health, settings, DNS settings, the backup list | Allowed | Token required (401 without) |
| Reads that hand out bulk or sensitive data: `/privacy/connections`, `/privacy/retention`, `/privacy/export`, `GET /backups/{name}` (download), `GET /router-checkup` | Token required | Token required |
| Every other change (`POST`, `PUT`, `PATCH`, `DELETE`) | Token required | Token required |
| `/ws` live snapshots | Allowed | Token required (close code 4401) |

A token is accepted from the `X-HomeRadar-Token` header, an `Authorization: Bearer` header, or the dashboard's `homeradar_token` cookie (`SameSite=Strict`). The cookie is ignored on any request whose `Origin` is not the appliance's own page, because `SameSite` does not separate two ports on the same host; a header token still works there. A wrong token is rejected even from loopback, and tokens are compared in constant time.

**Pairing.** One long random management token per appliance. A new browser or phone gets it by entering a six-digit, single-use code that expires after ten minutes (30 minutes for the first-run code printed in the service log). Wrong guesses are counted in memory under a lock: five from one client address locks that address out for five minutes, and twenty in total locks pairing for everyone for five minutes. A guess made while no code is pending is refused without being counted.

**WebSocket.** `/ws` checks `Host` and `Origin` before accepting, then the token. At most 50 dashboard connections are open at once (close code 1013 beyond that), and a connection is closed with 4401 when its token is regenerated. The WebSocket may carry the token in the query string for clients that cannot send headers; `?token=` values are redacted from the access log.

**Other request hardening.**

- Request bodies are limited to 256 KB (`HOMERADAR_MAX_BODY_BYTES`; HTTP 413).
- The interactive API docs and the OpenAPI schema (`/docs`, `/redoc`, `/openapi.json`) are not served.
- Responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, a `Permissions-Policy` that denies camera, microphone and location, `Cache-Control: no-store`, and a `Content-Security-Policy` with `script-src 'self'` (no inline scripts).
- Cross-origin browser access is off unless origins are listed in `HOMERADAR_CORS_ORIGINS`.
- The API listens on `127.0.0.1` unless `HOMERADAR_API_HOST` is set. The Docker and systemd installs set it to `0.0.0.0` so the household can reach the dashboard.
- Integer ids and counters are bounded, control characters are refused in the household name and email addresses, and `custom_dns_records` has a size limit.

**Demo mode** (`HOMERADAR_DEMO_MODE=true`, used by the public Render demo). Visitors who are not on the appliance may read the dashboard without pairing and may call exactly two write endpoints, `POST /demo/simulate-attack` and `POST /demo/household-activity`, which only create events labelled *Simulated*. Every other change and everything under `/backups` is refused with 403, with or without a token. The pairing token itself is never handed to them (`GET /pair/local-token` answers 403), because it would still be valid after demo mode is turned off. The Host allow-list is off in this mode.

**DNS port.** The DNS proxy answers only clients on private, loopback, link-local or carrier-grade NAT addresses (plus networks listed in `HOMERADAR_DNS_ALLOWED_NETWORKS`) unless `HOMERADAR_DNS_ALLOW_PUBLIC_CLIENTS` is set; packets from anyone else are dropped without an answer. Each client address has a query rate limit, TCP connections are capped per address and have idle and total time limits, the work queues are bounded, and upstream replies are checked for source, transaction ID and question before they are relayed or cached.

**Names hidden behind other names (CNAME cloaking).** A website can point one of its own names at an advertising, tracking or dangerous server, so that the name a device asks for looks harmless. Home Radar therefore also checks where an answer points: every CNAME and DNAME target, and every alias-mode `SVCB`/`HTTPS` target, up to 16 per answer, goes through the same ordered decision as the name itself, for the device that is asking. It does this for fresh and for cached answers, so a newly downloaded list or a changed rule also applies to answers already in memory. If one of those names is blocked for that device, the device gets the normal "blocked" answer and the log says which name it was (`... (alias of ads.example)`), under that name's own category.

What a family's own "allow" means here: a site on the household's always-allowed list, or on a device's allowed list, keeps working even when it is delivered through an advertising, tracking or otherwise blocked host. That is what the family asked for by allowing it. The one exception is danger: if the site points at a name on the malware and phishing list, it stays blocked until that name itself is allowed and the warning about it is confirmed.

**Size of DNS answers.** A UDP answer is never larger than 1232 bytes, whatever size the client says it can take, and never larger than 512 bytes for a client that does not use EDNS. A longer answer is replaced by an empty one with the "truncated" flag, and the device asks again over TCP, where the sender's address cannot simply be forged. An `ANY` question over UDP gets one tiny local record (RFC 8482) and is never forwarded. Together these stop a small forged question from turning into a large answer aimed at somebody else.

**Data at rest.**

- Schema changes are tracked with `PRAGMA user_version`. Before a migration step that could lose anything changes an existing database, a copy is saved as `<database>.pre-v<N>.bak` with owner-only permissions. A database written by a newer release is refused rather than downgraded.
- Backups are written under a temporary name, checked with `PRAGMA quick_check`, and renamed into place only if the check passes. The copy is built from what is in the tables, not from the file, so nothing deleted or replaced earlier comes along. The pairing token, pairing code, lockout state and mail-server password are then removed from it, down to the bytes, and it is readable by its owner only. Backups made by an older version are rewritten the same way once.
- Before an upgrade, `scripts/setup.sh` copies the whole database to `backups/pre-upgrade-<date>.db`, readable by its owner only. For its first day that is a complete undo copy, passwords included; after that Home Radar removes the same secrets from it. The dashboard and the API never list it or hand it out. Don't put a copy less than a day old anywhere others can read it.
- `scripts/restore_backup.py` validates a backup (integrity, expected tables, schema version), copies the current database to `pre-restore/`, and then swaps the backup in. Devices must pair again after a restore. If the backup came from a home with a mail password, the script, an alert and the email settings ask for it again, and weekly email waits until it is typed. The copies in `pre-restore/` and `<database>.pre-v<N>.bak` are complete undo copies, passwords included, readable by their owner only; delete them when you no longer need them.
- `/health` includes a write probe, so a read-only or full disk shows as `degraded` instead of healthy.
- A mail-server password saved through `/settings/email` is stored in the database as plain text, protected by the file's permissions (owner only, repaired at every start) like everything else in it. It is never returned by the API and is left out of exports and backups.

## Security status in 2.0

The 2.0 overhaul started with a written audit of every area ([docs/overhaul/README.md](docs/overhaul/README.md)), followed by two fuzzing and attack harnesses: [tests/fuzz_api/](tests/fuzz_api/README.md) for the HTTP API and WebSocket, and [tests/fuzz/](tests/fuzz/README.md) for the DNS proxy. Both harnesses start their own instances on loopback and talk to nothing else. Each finding has one regression test in the normal test suite.

### Fixed

| Finding | Attacker | Fix | Test |
|---|---|---|---|
| DNS rebinding: any `Host` reached loopback trust, so a web page could read the token (API-01, FZ-01) | Website on the appliance | Host allow-list (421); loopback trust also requires `Origin` to match `Host` and no proxy headers; `/pair/local-token` needs `X-HomeRadar-Local: 1` | `tests/fuzz_api/test_regressions.py` |
| Cross-site WebSocket: `/ws` streamed snapshots to any `Origin` (API-02, FZ-02) | Website on the appliance | Host and Origin checked before the handshake is accepted | same |
| Cross-site `POST /pair/start` issued a pairing code (FZ-03) | Website on the appliance | Same Origin rule; a cross-origin loopback request is no longer local | same |
| Pairing lockout race: parallel requests got about 20 guesses per window (FZ-04) | Home Wi-Fi | Failure counting under one lock, per client address plus a global cap | same |
| HTTP 500 for ids and byte counters at or above 2**63 (FZ-05) | Paired client | Bounded integers | same |
| `GET /blocklists` returned the server's file path (FZ-06) | Paired client | Field removed | same |
| CR/LF accepted in the household name broke the digest email (FZ-07) | Paired client | Control characters refused | same |
| No size limit on `custom_dns_records` or request bodies (API-12, FZ-08) | Paired client | Field limits and the 256 KB body limit | same |
| `/status` and `/health` showed device count, score, upstream and disk use to any LAN host (API-18) | Home Wi-Fi | Trimmed to liveness for unpaired remote callers | `tests/test_trust_boundary_review.py` |
| Household reads added during the overhaul (`/scores`, `/protection`, `/internet-health`, `/router-checkup`, `/timeline`, `/impact`, `/people`, `/demo`) were readable without pairing | Home Wi-Fi | Added to the token-protected prefixes; every route is now enumerated by a test | same |
| A `Host` such as `localhost:8000/x?` was accepted as `localhost` | Website on the appliance | Strict Host syntax; the routed path is authorised, not a URL rebuilt from `Host` | same |
| The dashboard cookie was honoured on requests from another port on the same host | Website on the appliance | Cookie dropped when `Origin` is not the appliance's own page | same |
| The token could appear in the access log when passed as `?token=` (part of API-19) | Local log reader | Redacted in `uvicorn.access` and `uvicorn.error` | `tests/test_group_f_security.py` |
| Proxy headers could change who looked local | Reverse-proxy setups | Ignored unless `HOMERADAR_TRUST_PROXY` is set; a loopback request carrying one is not trusted | `tests/test_group_f_security.py` |
| Upstream DNS replies accepted without checking source, transaction ID or question, allowing cache poisoning (DNS-03, DNS-FZ-10, DNS-FZ-11) | Home Wi-Fi / off-path | Replies validated before relay and caching | `tests/fuzz/test_dns_fuzz_regressions.py` |
| Slow or numerous DNS-over-TCP clients, floods, or a dead upstream stopped all DNS answers (DNS-01, DNS-FZ-16, -17, -18; REL-03, REL-04) | Home Wi-Fi | Separate bounded pools for fast answers, upstream work and TCP; per-address TCP cap and time limits; stale queries dropped | same |
| Odd characters in a query name bypassed a block; responses, non-query opcodes and multi-question packets were processed; unparseable upstream replies prevented failover; EDNS replies replayed to plain clients; blocklist parser blocked whole sites from cosmetic rules and comments; one alert per unique blocked subdomain (DNS-FZ-01, -02, -04 to -09, -12, -14, -19, -21) | Home Wi-Fi / list publisher | Fixed individually | same |
| A per-device rule stored as `*.example.com` or `.example.com` by an older version, or brought back by a restored backup, never matched, so a block a parent believed was set did nothing (DNS-FZ-03) | Households with older per-device rules | Such rules are read as "this site and everything under it", as blocks and as allows. The API still asks for the plain name when a new rule is added | same |
| CNAME cloaking: an allowed name whose answer pointed at a blocked name was passed on (DNS-FZ-13) | Trackers and sites that dodge lists | Every name an answer points at is checked for the asking device, as described above | same |
| A cached answer repeated the question in the letter case of whoever asked first, so clients that randomise case to resist spoofing could reject it (DNS-FZ-15) | Off-path spoofing; a correctness issue, not a leak | Every reply, fresh, cached or blocked, over UDP or TCP, copies the question exactly as it was asked | same |
| A small query could get a UDP reply of about 4 KB, roughly 88 times larger, usable to flood another host (DNS-FZ-20) | Other hosts on the home network; internet hosts only with `HOMERADAR_DNS_ALLOW_PUBLIC_CLIENTS` on | The UDP answer limits described above | same |
| The packet handler would have answered `REFUSED` to a stray response packet from outside the home (DNS-FZ-22). Found by the in-process fuzzer; the listener already drops such packets, so it could not be reached over the network | None known | Response packets are never answered, wherever they come from | same |
| Block-list lines that look like a broken IP address, such as `999.999.999.999`, were stored as domains that can never match (DNS-FZ-23) | List publisher | Not stored | same |
| A damaged rule list in the database (empty, or not a list) made the check fail on every lookup from that device, and a failed check lets the lookup through (DNS-FZ-24) | Damaged or hand-edited database | Unreadable entries are ignored and the rest still apply | same |
| API froze while database work ran on the event loop; `/health` reported healthy with an unwritable database; backups written straight to their final name (REL-01, REL-02, REL-06, REL-10) | Availability | Work moved to threads and indexed; write probe; atomic backups | `tests/test_group_f_hygiene.py` and the other `tests/test_group_f_*.py` files |

The API harness found no vulnerability in remote-peer authentication, path and encoding tricks against the protected-prefix list, `/backups/{name}` path traversal, token comparison, stored XSS through hostnames, vendors, alerts or the household name, or WebSocket bad-token, oversized-frame and token-revocation handling.

### Still open

Every finding of the two harnesses is fixed. These limits remain, by design or because they are not built yet:

- **One shared token.** There is a single long-lived management token for the household, not one per device or per person. Rotating it signs every device out (rest of API-19).
- **Plaintext upstream DNS.** Lookups are forwarded to the configured resolvers over UDP/TCP port 53. There is no DNS-over-TLS, DNS-over-HTTPS or DNSSEC validation (DNS-16), so the internet provider can see and an on-path attacker could alter lookups.
- **No TLS on the dashboard.** The dashboard is plain HTTP on the LAN. Someone who can capture traffic on the home network could read the token from a paired device's requests. Use a reverse proxy with TLS if that matters to you.

## Data handled by Home Radar

Home Radar may store device names, MAC addresses, local IP addresses, the names of people in the household and which devices are theirs, DNS query metadata (which device looked up which name, and when), alerts, trust history, internet health samples, settings, and backups in local SQLite files. This information can reveal household behavior and must be protected accordingly.

Home Radar does not upload this database to a Home Radar cloud service. The appliance contacts these outside services, all listed with their purpose and on/off state on the dashboard's Privacy page (`GET /privacy/connections`):

- Blocklist publishers (StevenBlack/hosts, OISD, HaGeZi) when lists are downloaded. Only the download request is sent. A list that is missing is downloaded once even with automatic updates off.
- CISA, for the Known Exploited Vulnerabilities catalog, checked about once a week.
- AbuseIPDB, only when an API key is configured: public destination IP addresses.
- The configured SMTP provider, only when the weekly email is set up: the digest content, which names new devices and lists the week's alerts, without website names or outside internet addresses.
- The internet health check: the router, the upstream DNS servers and one small HTTPS test URL (`HOMERADAR_HEALTH_PROBE_URL`).
- The upstream DNS servers: every lookup that is not blocked or answered from cache.

### Help that is never written down

A child in trouble must be able to reach help from a paused, sleeping or filtered phone, and nobody at home should find that visit in a list later. `backend/dns/essential.py` holds one short list of names, each checked by hand with its source and date: US crisis, abuse, runaway, LGBTQ youth, trafficking, poison and veterans' lines, 911.gov, Nevada services, and the names phones look up for Wi-Fi calling. The dashboard shows the whole list under Settings, "Always reachable" (`GET /dns/always-reachable`).

- **Why it can't be turned off.** The person who controls Home Radar may be the person someone needs help from. There is no setting, API or per-device rule that removes an entry, a new block rule or local DNS record for one is refused, and SafeSearch, categories and bedtime never see these names.
- **What still stops it.** A name on the malware and phishing list is blocked, unless the household confirmed that site despite the warning. The same check applies to the names it redirects to. Because no alert is raised, Settings shows which entries are on that list, including parts of a site such as the address of its chat. It cannot show a site that is stopped because it redirects to a dangerous address: Home Radar only learns that when somebody at home looks the site up, and showing it would reveal the visit.
- **Strangers.** A device the household blocked, or one fully held for approval, gets none of the help sites. It does get the Wi-Fi calling names, so a visitor's phone can still call 911: they lead only to a phone company's gateway, which serves nothing but a phone with a working SIM, so they give a stranger no way to browse.
- **Why it isn't logged.** These lookups, allowed or blocked, are dropped before the log writer, so they reach no table, statistic, habit, alert, timeline, export, email or backup, and log lines say "a name that is never logged". When a lookup fails, many devices ask again with the home network's own ending added (`988lifeline.org.lan`); those are not recorded either, but no rule makes an exception for them. A look-alike such as `988lifeline.org.example.com` is recorded when it opens or when the danger list stops it. The optional traffic monitor skips the addresses those lookups returned, kept in memory for a day. While it is on, Home Radar also looks up every help site on the list itself, at start and every six hours, so a restart, or a phone that uses another DNS service, does not put one in the history. A help site that answers from a different address than the one we were given can still appear there as a bare address. Lookups that an older version recorded are removed at the first maintenance pass, before the next backup is made, and again whenever a name joins the list. Backups made before that still contain them until they rotate out, and copies you saved elsewhere keep them.
- **What can still show a visit.** The browser's history, the device itself, the router, the internet provider and the upstream DNS server. Other companies' parts of a help page are looked up under their own names and recorded as usual. The website typed into "Check a website" is not stored and is removed from the web server's access log.

## Privacy controls

All of these require the management token, including from the appliance's own screen, and are on the dashboard's Privacy page.

- **Outside-connections list** (`GET /privacy/connections`): each connection above with its destination, purpose, whether it is switched on, when it was last used, what data is sent and how to turn it off.
- **Retention** (`GET`/`PUT`/`PATCH /privacy/retention`): how long history is kept. Traffic 1 to 365 days (default 30), alerts 7 to 730 days (default 180), health samples 1 to 90 days (default 14). The traffic setting also covers the list of website names the habit check keeps for each device. Only resolved alerts are removed by age. Backups made earlier keep what they held until newer ones replace them (`HOMERADAR_BACKUP_RETENTION_COUNT`, default 7).
- **Delete history** (`POST /privacy/delete-history/request`, then `POST /privacy/delete-history`): two steps. The first returns a confirmation code and the row counts that would be deleted; the code is stored only as a SHA-256 hash, expires after 5 minutes, works once, and is valid only for the scope it was issued for (`traffic`, `alerts`, `events`, `health`). `traffic` includes what the habit check learned from it. Devices, settings and pairing tokens are never deleted by this, and existing backup files are not changed.
- **Export** (`GET /privacy/export?format=json|csv`): a JSON file or a zip of CSV files with every table of household data: devices, people and their rules, alerts, events, traffic, scores, habits, exposure findings and health history (the newest 200,000 rows of each) plus settings. Public catalogs and caches are left out. Secret settings are left out, and CSV cells that start with a formula character are neutralised. Treat an export as sensitive household data.

## Security limitations

Home Radar is a visibility and DNS-policy appliance, not a replacement for router firmware, endpoint protection, or a professionally managed firewall.

- DNS controls do not stop connections to a hard-coded IP address, a device that uses a VPN, or a device using encrypted DNS that Home Radar does not recognise. Bypass detection covers a fixed list of well-known public resolvers and the Firefox and iCloud Private Relay canary names.
- A device only gets filtering, bedtimes, pauses and SafeSearch if it uses Home Radar as its DNS server. A phone on mobile data is outside the home network entirely.
- Category lists are community-maintained and are neither complete nor error-free.
- Passive observation may be incomplete on switched or isolated networks.
- Device classification is evidence-based and may remain unknown.
- Service-exposure checks use a limited set of common ports and do not attempt passwords or exploits.
- Anomaly detection can produce false positives; every alert carries its reason.
