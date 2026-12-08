# Home Radar Security Policy

## Supported versions

Home Radar is still under active development. Security fixes are applied to the latest `main` branch and the newest release generated from it. This document describes the 2.0 overhaul branch; the section "Known issues in 2.0" lists what the overhaul audit found and what is still open.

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

If GitHub private vulnerability reporting is unavailable, create a minimal public issue stating only that you need a private security contact. Do not include the vulnerability details in that issue.

## Threat model

Home Radar 2.0 is designed around two attackers.

**1. Someone on the home Wi-Fi.** A guest, a compromised smart device, or anyone who has the Wi-Fi password can reach the appliance's API port and its DNS port. This attacker must not be able to read the device inventory, traffic history, alerts or settings, change any setting, or obtain the management token without the pairing code shown on the appliance.

**2. A malicious website open in a browser on the appliance itself.** Home Radar trusts connections that arrive from loopback (the appliance's own screen, kiosk or desktop app) so first-time setup needs no password. A web page loaded in that same browser also connects from loopback, so it must not be able to use that trust to read data or the token (DNS rebinding, cross-site WebSocket, cross-site form posts).

Out of scope: an attacker with a shell or physical access on the appliance, a compromised router, an appliance deliberately exposed to the public internet, and instances started with `HOMERADAR_DEMO_MODE=true` (demo mode gives every visitor the same access as the appliance's own screen and must never be enabled on a real household appliance).

## Deployment boundary

Home Radar is intended for a trusted home LAN or a properly secured private VPN. It is not designed to be exposed directly to the public internet.

- Keep TCP port 8000 behind the home router or private VPN.
- Do not forward the dashboard port from the public internet.
- Generate pairing codes only when adding a device.
- Rotate the management token if a paired device is lost, sold, or compromised.
- Keep the operating system, Docker Engine, and Home Radar image updated.
- Verify release downloads with `SHA256SUMS.txt`.
- Use a unique SMTP application password when email digests are enabled.
- Treat exported SQLite backups as sensitive household data.

## Authentication model

- The appliance's own loopback browser can bootstrap the initial management token.
- Remote browsers and mobile applications exchange a six-digit, ten-minute, single-use code for the management token.
- Repeated incorrect code attempts trigger a temporary lockout.
- Sensitive inventory, traffic, alert, settings, backup, digest, DNS, and threat-intelligence endpoints require authentication for remote clients.
- Modifying endpoints also enforce token checks at the route level.
- Remote WebSocket sessions require the same token.
- Cross-origin browser access is disabled unless trusted origins are explicitly configured.
- A wrong token is rejected even from loopback, and an open WebSocket is closed (code 4401) once its token is regenerated.
- Responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, a same-origin `Content-Security-Policy` and `Cache-Control: no-store`.
- The application code decides whether a client is local from the socket peer address only. Note that uvicorn's default `proxy_headers` setting still rewrites the client address from `X-Forwarded-For` for connections that come from 127.0.0.1 (informational finding in `tests/fuzz_api/README.md`); this can only make a loopback peer look less local.
- The API listens on `127.0.0.1` unless `HOMERADAR_API_HOST` is set.
- Loopback trust does not yet validate `Host` or `Origin`; see "Known issues in 2.0".

## Known issues in 2.0 (overhaul audit and penetration test)

The overhaul audit is in `docs/overhaul/audit/*.md`. The API fuzzing and attack harness and its findings table (FZ-01 to FZ-08) are in `tests/fuzz_api/README.md`; `tests/fuzz_api/test_regressions.py` holds one `xfail(strict=True)` test per finding, so a fix turns the suite red until the marker is removed. The harness starts its own instances on 127.0.0.1 and talks to nothing else.

### What held up against attacker 1 (home Wi-Fi)

The harness found no vulnerability in remote-peer authentication (no token or a wrong token gets 401/403 on every non-public operation), path and encoding bypasses of the protected-prefix list, `/backups/{name}` path traversal, token comparison (`hmac.compare_digest`), stored XSS through hostnames, vendors, alerts or the household name, or WebSocket bad-token, oversized-frame and token-revocation handling.

### Open in this branch

These are **not fixed in this branch**. Until the fixes below are merged, do not browse untrusted websites in a browser running on the appliance.

| Finding | Attacker | Status |
|---|---|---|
| DNS rebinding: the `Host` header is not validated, so a web page that rebinds its name to 127.0.0.1 gets loopback trust and can read `/pair/local-token` and everything else (API-01, FZ-01) | Website on the appliance | Host/Origin checks are being added on branch `claude/overhaul-group-f` |
| Cross-site WebSocket: `/ws` does not check `Origin`, so a page in the appliance's browser can receive the live device and alert snapshots (API-02, FZ-02) | Website on the appliance | WebSocket Origin checks are being added on branch `claude/overhaul-group-f` |
| Cross-site `POST /pair/start` from loopback issues a pairing code without a token (FZ-03) | Website on the appliance | Open; covered by the same Host/Origin work |
| Upstream DNS replies over UDP are accepted without checking source, transaction ID or question, which allows cache poisoning (DNS-03) | Home Wi-Fi / on-path | Upstream reply validation is being added on branch `claude/overhaul-group-b` |
| Slow DNS-over-TCP clients can occupy the shared worker pool and stop all DNS answers for the household (DNS-01) | Home Wi-Fi | Slow-TCP-client protection is being added on branch `claude/overhaul-group-b` |
| Pairing lockout race: parallel requests get roughly 20 guesses per window instead of 5 (FZ-04) | Home Wi-Fi | Open |
| HTTP 500 for integer ids and byte counters at or above 2**63 (FZ-05) | Paired client | Open |
| `GET /blocklists` returns the absolute server path of the blocklist file (FZ-06) | Paired client | Open |
| CR/LF accepted in `household_name`; the digest email then fails with a 500. No header injection (FZ-07) | Paired client | Open |
| No size limit on `custom_dns_records` or request bodies (API-12, FZ-08) | Paired client | Open |
| `/status` and `/health` are public and show device count, open-alert count, security score, DNS upstream and disk usage to any LAN host (API-18) | Home Wi-Fi | Open |
| The management token is a single shared long-lived token, and may be passed in the WebSocket query string where uvicorn's access log records it (API-19) | Home Wi-Fi | Open; rotate with `POST /pair/regenerate` |
| Upstream DNS is plaintext on port 53; no DoT/DoH or DNSSEC validation (DNS-16) | ISP / on-path | Open |

`docs/overhaul/audit/reliability-tests.md` reproduced availability failures rather than data exposure: API freezes when database work runs on the event loop with a large history (REL-01, REL-02), blocked and cached DNS answers stalling behind a dead upstream or a locked database (REL-03, REL-04), `/health` reporting healthy while the database cannot be written (REL-06), and backups written directly to their final name (REL-10). See that file for the full list and measurements.

## Data handled by Home Radar

Home Radar may store device names, MAC addresses, local IP addresses, DNS query metadata, alerts, trust history, settings, and backups in local SQLite files. This information can reveal household behavior and must be protected accordingly.

Home Radar does not upload this database to a Home Radar cloud service. Optional third-party integrations may transmit limited data:

- AbuseIPDB receives public destination IP addresses when enabled.
- The configured SMTP provider receives security digest email content.
- Community blocklists and the CISA catalog are downloaded from their publishers.

## Privacy controls (new in 2.0)

All of these require the management token (or the appliance's own screen) and are on the dashboard's Privacy page.

- **Outside-connections list** (`GET /privacy/connections`): every kind of connection Home Radar can make to the internet (blocklist downloads, the CISA catalog, AbuseIPDB, the email digest, the internet connection test, upstream DNS servers), with its destination, purpose, whether it is switched on, when it was last used, what data is sent and how to turn it off.
- **Retention** (`GET`/`PUT`/`PATCH /privacy/retention`): how long history is kept. Traffic 1 to 365 days, alerts 7 to 730 days, health samples 1 to 90 days.
- **Delete history** (`POST /privacy/delete-history/request`, then `POST /privacy/delete-history`): two steps. The first returns a confirmation code and the row counts that would be deleted; the code is stored only as a SHA-256 hash, expires after 5 minutes, works once, and is valid only for the scope it was issued for (`traffic`, `alerts`, `events`, `health`). Devices, settings and pairing tokens are never deleted by this.
- **Export** (`GET /privacy/export?format=json|csv`): a JSON file or a zip of CSV files with devices, alerts, events, traffic, exposure findings and health history (up to 200,000 rows per table) plus settings. Secret settings (pairing token and code, anything named like a password, key, token or credential) are left out, and CSV cells that start with a formula character are neutralised. Treat an export as sensitive household data.
- **Backups** have the pairing token, pairing code and lockout state removed before they are written.

## Security limitations

Home Radar is a visibility and DNS-policy appliance, not a replacement for router firmware, endpoint protection, or a professionally managed firewall.

- DNS controls do not stop direct-IP connections or encrypted DNS that bypasses the configured resolver.
- Passive observation may be incomplete on switched or isolated networks.
- Device classification is evidence-based and may remain unknown.
- Service-exposure checks use a limited set of common ports and do not attempt passwords or exploits.
- Experimental anomaly detection can produce false positives and must remain explainable to the user.
