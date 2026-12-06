# Evaluator quick start (5 minutes)

For judges and reviewers who want to see Home Radar working without setting up a network.

## 1. Open a demo (pick one)

**A. Hosted demo.** [`render.yaml`](../render.yaml) deploys the real appliance in demo mode on
Render's free tier (service name `homeradar-demo`). Live URL: <!-- LEAD: insert the live Render demo URL --> (Render assigns it
when you deploy the blueprint; it is not recorded in this repository). The free plan sleeps when idle, so the **first load can take about
a minute**; wait for the page rather than refreshing repeatedly. Demo data resets when the
instance restarts.

**B. Docker, one command** (any OS with Docker; the image is `ghcr.io/maxdoubin/homeradar`,
published by `.github/workflows/desktop.yml`):

```bash
docker run --rm -p 8000:8000 \
  -e HOMERADAR_DEMO_MODE=true \
  -e HOMERADAR_DNS_ENABLED=false \
  -e TZ=America/Los_Angeles \
  ghcr.io/maxdoubin/homeradar:latest
```

Set `TZ` to your own timezone. Then open <http://127.0.0.1:8000>. In demo mode a browser needs no
pairing code.

**C. Desktop app.** Download your platform's installer from the
[latest release](https://github.com/MaxDoubin/HomeRadar/releases/tag/latest) (Windows `.exe`,
macOS `.dmg`, Linux AppImage or `.deb`). Builds are unsigned, so see "First launch notes" in
the [README](../README.md) for the SmartScreen/Gatekeeper steps. The desktop app scans your
real network without elevated privileges, so it finds fewer devices than the appliance.
Verify downloads against `SHA256SUMS.txt`.

## 2. What to click

1. **Home**: the household report card (letter grade), open alerts and protected devices.
2. **Settings, Presentation mode, Demo scenarios**: click **Play demo story** (opens Live
   view: a new device joins, contacts a malware server, then a Wi-Fi attack starts). Click
   **Load sample household activity** to give a smart TV and a kid's tablet a day of DNS
   lookups, a bedtime and tracker traffic. Or fire **Simulate Wi-Fi deauth attack** /
   **Simulate malicious connection** individually.
3. **Alerts**: the simulated alert appears, labelled *Simulated*, with a plain-English
   explanation.
4. **Devices**: open a device and read **Why this trust score**. The math is in
   [TRUST_SCORE.md](TRUST_SCORE.md).
5. **Privacy**: which tracking companies each device talked to, from its DNS lookups.
6. **Live view** and **Traffic**: activity as it arrives.

## 3. What is real and what is simulated

| Real (same code as a home install) | Simulated (demo mode only, always labelled) |
|---|---|
| Dashboard, alerts, trust scoring, grade, pairing, backups | The household's devices and DNS traffic seeded by the demo button |
| Alert creation, deduplication and explanations | The attack events (they go through the real `create_alert` and logging paths, but nobody is attacking) |
| Device fingerprinting, DNS proxy, blocklists, Isolation Forest habit model (on a real network) | Anything the hosted demo "sees" on its network: a cloud container has no home LAN, so discovery and DNS find nothing |
| Tracker and CISA-KEV matching logic | The bundled CISA excerpt, used only if the real catalog was never downloaded |

Demo mode also lets remote visitors in without pairing and disables backups, settings
changes, pairing changes and outbound fetches for them. A real appliance must never enable
it.

## 4. Tests and where to find them

- Backend: `tests/` (pytest). Run with:
  ```bash
  python3 -m venv .venv
  .venv/bin/pip install -r backend/requirements-dev.txt
  .venv/bin/python -m pytest tests/
  ```
- Frontend: `frontend/` (`npm ci && npm test`, Vitest).
- CI results: the badges at the top of the [README](../README.md), and the workflows in
  `.github/workflows/` (tests, security/quality audit, desktop packaging).
- Version consistency: `python3 scripts/check_version.py`.

## 5. More

[Architecture](ARCHITECTURE.md) · [Security pipeline](SECURITY_PIPELINE.md) ·
[Trust score](TRUST_SCORE.md) · [Configuration](CONFIGURATION.md) ·
[Troubleshooting](TROUBLESHOOTING.md)
