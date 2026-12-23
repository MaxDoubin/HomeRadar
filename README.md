<div align="center">

# Home Radar

### Turn an old computer into a private home-network security appliance.

**English** · [Español](README.es.md)

See the devices on your Wi-Fi, block dangerous and unwanted websites, set bedtimes and pauses for the kids, and get plain-language answers instead of jargon. In English and Spanish. No subscription. No cloud account. Open source.

[![Tests](https://github.com/MaxDoubin/HomeRadar/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MaxDoubin/HomeRadar/actions/workflows/tests.yml)
[![Downloads](https://github.com/MaxDoubin/HomeRadar/actions/workflows/desktop.yml/badge.svg?branch=main)](https://github.com/MaxDoubin/HomeRadar/actions/workflows/desktop.yml)
[![Latest release](https://img.shields.io/github/v/release/MaxDoubin/HomeRadar?include_prereleases&label=latest)](https://github.com/MaxDoubin/HomeRadar/releases/tag/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-39e6a2)](LICENSE)

**Third place, 2026 Congressional App Challenge, Nevada District 3.** Version 2.0 is the post-competition overhaul.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/home-en-dark.webp">
  <img src="docs/images/home-en-light.webp" alt="Home Radar's home page for a simulated household: security grade A, 4 of 5 devices protected, 3 threats stopped today, and the steps that would raise the grade." width="860">
</picture>

<sub>All pictures show the demo household. Its devices and activity are simulated.</sub>

</div>

---

## What it does for your family

Home Radar runs on a spare computer at home. Once your devices use it to look up website names (one setting on your router), it can:

- **Show you what is on your Wi-Fi.** Phones, TVs, cameras, game consoles and the things you forgot about, each with a plain-language trust score and the reasons behind it.
- **Stop known malware and phishing sites**, and block ads and trackers. You can also switch off whole kinds of sites for the home, one person or one device: adult content, gambling, social media, gaming, streaming.
- **Give kids a bedtime and a pause button.** Per device, or per person across all of their devices, with separate school-night and weekend times.
- **Turn on SafeSearch** for Google, Bing and DuckDuckGo, and Restricted Mode for YouTube, in every browser and app on a device that uses Home Radar, with nothing to install.
- **Hold new devices until you approve them** (optional), with guest passes for visitors.
- **Tell you what happened**, in order and in ordinary words, and answer "is it the Wi-Fi or the internet?" when things are slow.
- **Keep your family's data at home.** History stays in a file on your own computer. You choose how long it is kept, and you can download or delete it.

| On a phone | One person's devices | Who is tracking you |
|---|---|---|
| <img src="docs/images/home-phone-en-light.webp" alt="Home page on a phone: grade A, 4 of 5 devices protected and a button to finish the setup. Simulated data." width="250"> | <img src="docs/images/family-phone-en-dark.webp" alt="Family page on a phone in dark mode: cards for Mom and Leo with their devices, bedtimes and what is blocked, and buttons to pause the internet. Simulated data." width="250"> | <img src="docs/images/privacy-phone-en-light.webp" alt="Privacy page on a phone: 7 tracking companies seen in the last 24 hours, with how many requests each made and how many were blocked. Simulated data." width="250"> |

New to this? Start with the **[family guide for parents](docs/FAMILY_GUIDE.md)** ([en español](docs/es/GUIA_FAMILIAR.md)). It explains each feature without networking terms, and is honest about what Home Radar cannot do.

---

## Try it with a pretend household

One command starts the real Home Radar with five simulated devices, on your own computer only. It leaves your network alone (from the internet it only fetches public lists and checks that the connection works), needs no pairing, and deletes everything it made when you stop it with Ctrl+C. It needs Python 3.11 or newer and, the first time, Node.js 20 or newer to build the dashboard:

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
python3 scripts/demo.py
```

Your browser opens by itself. On Windows, type `python` instead of `python3`.

With Docker instead:

```bash
docker run --rm -p 127.0.0.1:8000:8000 \
  -e HOMERADAR_DEMO_MODE=true \
  -e HOMERADAR_DEMO_SEED=true \
  -e HOMERADAR_DNS_ENABLED=false \
  ghcr.io/maxdoubin/homeradar:latest
```

Then open <http://127.0.0.1:8000>. A visitor of this version can look at everything but not change settings. The published image has the pretend household from version 2.0 on; until 2.0 is released, build the image from this folder first (`docker build -t homeradar -f docker/Dockerfile .`) and put `homeradar` in place of the last line.

**Judging, teaching or reviewing?** The [five-minute quick start](docs/EVALUATOR_QUICKSTART.md) says what to click, what each click proves, and what is real versus simulated ([en español](docs/es/RECORRIDO_RAPIDO.md)). Learning to code? The [code tour](docs/CODE_TOUR.md) walks through the project in ten stops ([en español](docs/es/RECORRIDO_CODIGO.md)).

---

## What's new in 2.0

After the competition the whole project was audited area by area ([audit record](docs/overhaul/README.md)), and 2.0 was built from the findings. It has not been released yet; the full list is in the [changelog](CHANGELOG.md).

- **Honest numbers.** Only real threats are called threats. Blocked ads and trackers, bedtimes and pauses are counted separately as household choices. Device scores start at 100 and lose points only for specific, fixable problems, and the household grade shows what would raise it.
- **Protection you can check.** A Protection page shows which devices are really using Home Radar, runs a self-test, and walks through DNS setup step by step. **Check a website** tells you whether a site would be blocked and why, and lets you allow it.
- **Family controls.** People with their devices, timed pauses, school-night and weekend bedtimes, new-device approval and guest passes, SafeSearch and YouTube Restricted Mode, and **What to block**: kinds of websites switched on or off for the home, a person or a device.
- **Harder to get around.** Detects devices reaching for outside encrypted DNS, and can block it.
- **What happened, and is the internet OK?** An activity timeline, a weekly summary and email, internet health with outage history, and a read-only router checkup.
- **Your data.** See every outside service Home Radar talks to, set how long history is kept, export it, delete it.
- **Spanish, dark mode, phones, accessibility.** A language picker (English and Spanish), automatic/light/dark themes, a phone layout that reaches every page, keyboard focus and screen-reader support.
- **A security review of Home Radar itself.** The management interface was attacked with two fuzzing harnesses and hardened; [SECURITY.md](SECURITY.md) lists what was found and fixed.

---

## Download Home Radar

The links below always point to the newest successful build from `main`.

| Platform | Recommended download | Notes |
|---|---|---|
| **Windows 10/11, 64-bit** | **[Download Windows installer](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Windows-x64-Setup.exe)** | Guided installer with Start Menu and optional desktop shortcuts. |
| **Mac, Apple Silicon** | **[Download for M1, M2, M3, M4, or newer](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-macOS-Apple-Silicon.dmg)** | Native ARM64 build. |
| **Mac, Intel processor** | **[Download for Intel Mac](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-macOS-Intel.dmg)** | Native x86_64 build. |
| **Linux, portable** | **[Download AppImage](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Linux-x86_64.AppImage)** | Works across most modern 64-bit desktop distributions. |
| **Ubuntu or Debian** | **[Download DEB package](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Linux-amd64.deb)** | Installs through the system package manager. |
| **Android 8 or newer** | **[Download Android APK](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Android.apk)** | Companion application. This is a **debug build** (not a store release). Pair it with a running appliance. |
| **iPhone or iPad developers** | **[Download Xcode source](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-iOS-Xcode-Source.tar.gz)** | Apple requires signing for direct device installation. Open and sign in Xcode. |
| **Checksums** | **[Download SHA-256 checksums](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/SHA256SUMS.txt)** | Verify every application download. |

[View all releases and assets](https://github.com/MaxDoubin/HomeRadar/releases)

> **Desktop application or full appliance?** The Windows, macOS, and Linux desktop applications are the easiest way to explore Home Radar locally. For always-on household DNS protection, LAN-wide discovery, and an appliance other devices can connect to, use the Docker or dedicated-Linux installation below.

### Or skip the download entirely: install it from the browser

Every running appliance also serves itself as an installable **Progressive Web App** — no download, no certificate, no app store. Open the dashboard's own address (e.g. `http://<appliance-ip>:8000`) in Chrome, Edge, or Safari and use the browser's **Install app** / **Add to Home Screen** option. The app shell keeps working offline once installed, though live data still needs a network connection to the appliance. This is an additional way to run the dashboard, not a replacement for any of the downloads above.

Service worker registration (and therefore installability/offline support) requires a secure browsing context — HTTPS, or `http://localhost`. It silently does nothing on a plain `http://<lan-ip>:8000` address, which is how most households reach their appliance; the dashboard itself works identically either way, with or without the installable layer.

### A public link for a presentation

[`render.yaml`](render.yaml) puts the same demo on Render's free tier, for a link that others can open. The free plan sleeps when idle, so the first load can take about a minute. Demo mode lets visitors read the dashboard without pairing and adds buttons that make up alerts (always labelled *Simulated*), so it is off by default and must never be turned on for a real household.

### First launch notes

Home Radar builds are currently open-source community builds and are not yet signed with commercial Apple or Microsoft certificates.

- **macOS:** Open the DMG, drag Home Radar to Applications, then right-click the app and choose **Open**. If macOS blocks it, use **System Settings → Privacy & Security → Open Anyway**. When your Mac asks whether Home Radar may find devices on your network, choose **Allow**; without it Home Radar [can't see your home](docs/TROUBLESHOOTING.md#your-mac-is-holding-home-radar-back).
- **Windows:** Microsoft SmartScreen may show an unrecognized-app warning. Verify the checksum, choose **More info**, then **Run anyway**.
- **Linux AppImage:** Run `chmod +x HomeRadar-Linux-x86_64.AppImage`, then open it. On Ubuntu 23.10 and later the system does not let an AppImage use the browser sandbox, so the app starts without that extra layer. It only ever shows your own local dashboard. The `.deb` package sets up the permission it needs; prefer it on Ubuntu and Debian.
- **Android:** Enable installation from the browser or file manager you used to download the APK. The companion app must be paired with a Home Radar appliance.

---

## Fastest full-appliance installation

### Option 1: Docker Compose

Requirements: a Linux computer, Docker Engine, and the Docker Compose plugin.

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
cp .env.example .env
docker compose --env-file .env -f docker/docker-compose.yml up -d
```

Open `http://127.0.0.1:8000` in a browser on the appliance itself. Home Radar will guide you through setup. Other browsers and mobile devices must enter a one-time pairing code generated by the appliance or an already paired device.

### Option 2: Published Docker image

On a Linux appliance:

```bash
docker run -d \
  --name homeradar \
  --restart unless-stopped \
  --log-opt max-size=10m --log-opt max-file=3 \
  --init \
  --network host \
  --cap-drop ALL \
  --cap-add NET_BIND_SERVICE \
  --cap-add NET_RAW \
  --cap-add SETUID \
  --cap-add SETGID \
  --cap-add SETPCAP \
  --security-opt no-new-privileges:true \
  --read-only \
  --tmpfs /tmp:size=64m,mode=1777 \
  -e TZ=America/Los_Angeles \
  -v homeradar-data:/data \
  ghcr.io/maxdoubin/homeradar:latest
```

**Set your timezone.** Change `TZ` to your own [zone](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones); containers default to UTC, which shifts quiet hours and bedtimes. Docker Compose reads `TZ` from your shell or `.env` (default UTC). You can also choose the zone in the dashboard, under **Settings → Household clock**.

The container switches to an unprivileged user at startup and keeps only `NET_BIND_SERVICE` and `NET_RAW`; the other three capabilities are used for that switch and then dropped. Host networking is Linux-only. On Docker Desktop (Mac/Windows), replace `--network host` with `-p 8000:8000 -p 53:53/udp -p 53:53/tcp` (see [troubleshooting](docs/TROUBLESHOOTING.md) if port 53 is taken). The dashboard and DNS filtering work the same, but LAN discovery is limited to the container's network (see the [install guide](docs/INSTALL.md#published-docker-image)).

### Option 3: Native Debian service

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
sudo ./scripts/setup.sh
```

For Debian 12 and 13, Ubuntu 24.04 and newer. The installer brings what it needs, builds the dashboard, stores data in `/var/lib/homeradar`, installs systemd services, and creates `/etc/homeradar/homeradar.env` for optional settings. Run it again after `git pull` to upgrade. **Coming from 1.x?** [Upgrading from 1.x](docs/INSTALL.md#upgrading-from-1x) says what moves over, what you will notice, and how to go back.

See the complete [installation and rollback guide](docs/INSTALL.md) and the beginner-friendly [old laptop guide](docs/OLD_LAPTOP_GUIDE.md).

---

## How it works

Home Radar is one program with two jobs. It watches the local network to build a list of devices, and it acts as the DNS server for the home: the service every device asks to turn a name like `example.com` into an address. Answering, refusing or redirecting those lookups is how blocking, bedtimes, pauses and SafeSearch work. It does not sit between your devices and the router, so apart from those lookups nothing you send passes through it. The price: devices that use it for lookups depend on it. **If the Home Radar computer is switched off, websites stop opening on those devices.** Turn it back on, or put the router's old DNS setting back, and they open again. Write that old setting down before you change it; [the guide](docs/TROUBLESHOOTING.md#the-appliance-died-and-the-household-has-no-dns-rollback) has the steps.

### See every device

Home Radar combines ARP discovery, the operating system neighbor cache, mDNS/DNS-SD, SSDP/UPnP, an offline MAC-vendor table, hostnames, observed services, and confidence scoring. It identifies phones, computers, routers, access points, printers, cameras, doorbells, smart TVs, consoles, speakers, hubs, plugs, thermostats, wearables, NAS devices, servers, virtual machines, and unknown devices without inventing an identity when evidence is weak. Phones that use a private (randomized) hardware address are recognised as such.

### One decision for every lookup

The local DNS proxy answers over UDP and TCP, with upstream failover, caching and custom local records. Every lookup goes through one ordered decision (`backend/dns/decision.py`), so the log, the alerts, the statistics and the dashboard all agree on why something was blocked:

1. A device the household blocked, or a new device waiting for approval (only Wi-Fi calling gets past this, so a phone can still call 911)
2. Help that is always reachable: crisis lines and similar services, even on a paused device, and never logged
3. A paused device
4. The device's own allowed sites, then the household's always-allowed list. A site here opens even at bedtime, but one on the dangerous list only after you confirmed the warning
5. The device's own blocked sites
6. Bedtime
7. Attempts to switch to outside encrypted DNS
8. Block lists, by category
9. SafeSearch and YouTube Restricted Mode (a redirect to the provider's own "safe" address)
10. Otherwise, allow

An always-allowed entry cannot unblock a known-malware site unless you confirmed it despite the warning. Names that a website's answer points at (its aliases) go through the same decision, so a tracker hiding behind a harmless name is blocked too. Blocked lookups are answered "no such site" (`NXDOMAIN`). If a decision stage fails, the lookup is resolved normally and the error is logged, so a bug cannot take the household offline.

### Categories

| Category | Default | Where the list comes from |
|---|---|---|
| Malware & phishing | Always on | Downloaded list |
| Ads & trackers | On | Downloaded community lists, plus a built-in table of tracker companies |
| Adult content | Off | Small built-in list, plus downloaded lists when switched on |
| Gambling | Off | Small built-in list, plus downloaded lists when switched on |
| Social media | Off | Built-in list of major services, plus a downloaded list when switched on |
| Gaming | Off | Built-in list of major services only |
| Streaming | Off | Built-in list of major services only |

<img src="docs/images/what-to-block-en-light.webp" alt="The What to block panel on the Protection page: malware and phishing always on, ads and trackers blocked, and switches for adult content, gambling, social media, gaming and streaming. Simulated data." width="760">

You choose them in the **What to block** panel: for the whole home on the Protection page, for one device in its details, or for all of a person's devices on the Family page. The built-in lists cover well-known services only; the downloaded lists are much larger. See [Block lists and their licences](#block-lists-and-their-licences).

### SafeSearch and YouTube Restricted Mode

Exactly these are enforced, by answering the lookup with the provider's own filtered address:

- **Google**: `www.google.<tld>` and `google.<tld>` for 66 Google domains: `google.com` and 65 country domains such as `google.co.uk`, `google.com.mx` and `google.es`
- **Bing**: `www.bing.com`
- **DuckDuckGo**: `duckduckgo.com` and `www.duckduckgo.com`
- **YouTube** (moderate or strict): `www.youtube.com`, `m.youtube.com`, `youtubei.googleapis.com`, `youtube.googleapis.com` and `www.youtube-nocookie.com`

Other search engines are not covered. If the filtered address cannot be reached, the site fails to load rather than opening unfiltered.

### Explain risk instead of producing mystery scores

Every device has a trust score that starts at 100 and drops only for evidence: lookups blocked as malware, matches against threat intelligence, open security alerts, out-of-character behaviour, and exposed services. Whether you trust a device is shown separately and does not change the number. The household grade is built from six parts that add up to 100 (devices reviewed, open threats, exposure findings, known-exploited vulnerabilities, DNS protection coverage, block-list freshness) and lists the actions that would raise it. [How the scores are calculated](docs/TRUST_SCORE.md) has every factor and its points.

### Keep control inside the home

Network history and device inventory stay in the appliance's local SQLite database. AbuseIPDB checks and email delivery are optional, and `HOMERADAR_LIST_DOWNLOADS=false` stops all automatic list downloads. The Privacy tab of the Protection page lists every outside service the appliance contacts. Every browser or phone other than the appliance's own screen must be paired before it can read or change anything.

---

## Included features

**Dashboard pages:** Home (household report card), Family, Devices (with the Live map), Alerts, Protection (with Privacy), What happened (with Website lookups), Internet health, and Settings, plus pairing and first-run setup.

- English and Spanish interface with a language picker; automatic, light and dark themes; phone layout with five tabs and the rest under **More**; visible keyboard focus and reduced-motion support
- Local DNS firewall: category block lists, custom local records, caching, TCP, and multiple upstream resolvers with failover
- What to block, for the household, a person or a device: malware & phishing, ads & trackers, adult content, gambling, social media, gaming, streaming
- SafeSearch (Google, Bing, DuckDuckGo) and YouTube Restricted Mode, for the household with per-device overrides
- Check a website, and household or per-device always-allowed lists whose entries can expire
- Bypass protection: optional blocking of the "use my own DNS" canaries and well-known public encrypted-DNS services, with a list of devices that tried and one alert per device per day
- Per-device internet pause, bedtime schedules, and per-device blocked sites
- People profiles (kid, teen, adult, guest) that own devices, timed pauses (15 minutes, 1 hour, until tomorrow, until resumed), and school-night and weekend bedtimes
- Crisis lines, abuse and runaway help, poison control and Wi-Fi calling stay reachable during a pause, bedtime or filter, and those visits are never written down
- New-device approval (off by default) with guest passes from 1 hour to 7 days
- Protection page showing which devices are covered, with a DNS self-test, a setup guide and a printable one-page setup sheet
- Internet health monitoring with outage history, and a read-only router checkup
- Activity timeline, weekly summary, lifetime impact numbers, and a printable household report card
- Weekly email digest (through your own mail provider) with preview, send-now and a weekly schedule
- Privacy page showing which tracking companies each device contacts, built from its DNS lookups
- Data controls: outside-connections list, history retention settings, JSON or CSV export, and confirmed history deletion (older backups keep the history until newer ones replace them)
- Multi-signal device fingerprinting with confidence and evidence
- Explainable device trust scores and a household grade with "how to raise it"
- Keyboard shortcuts with a `?` help dialog (they can be switched off), and a What's new dialog after an update
- New-device, malicious-destination, threat-block, anomaly, bypass and slow- or lost-internet alerts; ad, tracker and bedtime blocks do not raise alerts
- A vulnerability check that matches device makers against CISA's Known Exploited Vulnerabilities catalog (phrased as "products from this maker", never "this device is vulnerable")
- Per-device habit model (a local Isolation Forest that learns each device's normal hourly rhythm and explains out-of-character hours in plain English) alongside statistical baselines, plus optional passive traffic observation and per-device bandwidth sparklines
- Optional AbuseIPDB reputation checks
- Browser notifications, mobile notifications, and real-time WebSockets
- Daily integrity-checked SQLite backups with retention cleanup, a restore script, and health diagnostics
- Installable Progressive Web App served by the appliance
- Native Windows, macOS Intel, macOS Apple Silicon and Linux desktop builds; Android and iOS companion app code
- Docker, native Debian, kiosk, desktop, and live-ISO build paths
- A one-command demo (`python3 scripts/demo.py`) and a demo mode for presentations (`HOMERADAR_DEMO_MODE=true`), with clearly labelled simulated events

**Where the controls are.** People, pauses, school-night bedtimes and what to block for a person are on the Family page. Rules for one device (pause, bedtime, what to block, blocked and allowed sites, SafeSearch) are in the device's details. What to block for the whole home is on the Protection page. Household SafeSearch, the always-allowed list, bypass protection, new-device approval and guest passes, the household clock (time zone and wake-up time) and the weekly email with its mail-server form are in Settings.

---

## Security model

Home Radar is a security appliance, so its management interface is deliberately not open to every device on the LAN.

1. A browser running directly on the appliance can bootstrap the first management token and read the dashboard. It is trusted only when the request truly comes from loopback, carries no proxy headers, and comes from the dashboard's own page.
2. Every other browser and companion app enters a six-digit, single-use pairing code. Codes expire after ten minutes. Five wrong guesses lock that device out for five minutes, and twenty wrong guesses in total lock pairing for everyone for five minutes.
3. Every read of household data from another device, and every change from anywhere, requires the long random pairing token. An unpaired device can only see that the appliance is alive.
4. The appliance only answers to its own names and addresses (HTTP 421 otherwise), which stops a malicious web page from reaching it through DNS rebinding. The live WebSocket checks the page's origin and allows at most 50 connections.
5. Request bodies are limited to 256 KB, the token is kept out of the logs, and the interactive API documentation endpoints are switched off.
6. Database upgrades are versioned, and one that could lose anything saves a copy first. Backups are verified before they appear, never contain the pairing token or the email password, and can be restored with `scripts/restore_backup.py`.
7. The Docker deployment drops all capabilities except raw-network discovery and binding the DNS port, uses a read-only filesystem, and persists only `/data`.

Home Radar does not attempt passwords, exploit devices, or perform invasive vulnerability scans. Service exposure findings are based on deliberately limited, common home-network ports.

Read [SECURITY.md](SECURITY.md) before exposing the interface beyond a trusted home LAN. It has the threat model, the full access rules, what the 2.0 security work fixed, and what Home Radar does not protect against. Home Radar is not designed to be published directly to the internet.

---

## Block lists and their licences

Home Radar's own code is MIT licensed. The large block lists are **not part of this repository or of any Home Radar download**. Each appliance downloads them from their publishers when it runs, onto the user's own machine, and keeps them in its data directory. They stay under their own licences:

| List | Used for | Licence stated by its publisher |
|---|---|---|
| [StevenBlack/hosts](https://github.com/StevenBlack/hosts) | Ads & trackers; the porn and gambling extensions for those categories | MIT |
| [OISD big](https://oisd.nl) | Ads & trackers | GPL-3.0 according to the OISD project |
| [HaGeZi DNS blocklists](https://github.com/hagezi/dns-blocklists): threat intelligence feeds (medium), NSFW, gambling (medium), social networks | Malware & phishing, adult content, gambling, social media | GPL-3.0 |

What this means in practice, stated plainly and without claiming to be legal advice:

- Home Radar reads these lists as data. It does not copy them into its source code, its Docker image, its installers or its releases.
- If you redistribute a list yourself, for example by building an image with the lists baked in, the list's licence applies to that copy and you should read it first.
- The small built-in lists (major social, gaming and streaming services, a handful of adult and gambling sites, and the tracker-company table) were written for this project and are plain lists of well-known public domain names.
- The abuse.ch URLhaus list is no longer downloaded: abuse.ch now requires a personal key for it. The HaGeZi threat feed is used instead.
- The addresses are in `backend/dns/category_lists.py` (categories) and `HOMERADAR_BLOCKLIST_URLS` (ads & trackers). Publishers move files; a list that cannot be downloaded shows as "couldn't update" and the previous copy keeps working.

The same information is in [NOTICE.md](NOTICE.md), which also credits the other third-party data Home Radar uses.

---

## Network position and limitations

Home Radar runs alongside other devices rather than inline between the router and internet. Clients use it as their DNS resolver, while discovery observes the local network.

- A device is only filtered if it uses Home Radar for DNS. The Protection page shows which devices do.
- DNS blocking cannot stop traffic sent directly to a hard-coded IP address, or a device using a VPN or its own encrypted DNS that Home Radar does not recognise.
- A pause or bedtime stops new lookups, and so does blocking a device: it stays on the Wi-Fi, but websites and most apps stop working on it while it uses Home Radar. Sites on the always-allowed list still open at bedtime, never during a pause. An app that is already connected can carry on for a short while, and a phone on mobile data is not on your network at all.
- A switched network may not expose every device's unicast packets without port mirroring.
- ARP discovery is IPv4-specific; other discovery sources still provide additional evidence.
- If the appliance is off or unreachable, devices that use only its DNS address cannot open websites until it is back or their DNS setting is changed. Write down the router's original DNS setting before you replace it, so you can put it back. See [troubleshooting](docs/TROUBLESHOOTING.md#the-appliance-died-and-the-household-has-no-dns-rollback).
- The desktop applications run without elevated privileges by default, so raw-packet discovery and port-53 DNS service may be limited. A Linux appliance is the recommended protection mode.

---

## Safe DNS activation

Do not point the whole household at Home Radar immediately.

1. Review the device list on the Devices page.
2. Set one phone or computer to use the appliance's address as its DNS server. The Protection page has the steps.
3. On the Protection page run **Test my protection**: a normal website must resolve and the test website must be blocked.
4. Change the router's DNS setting only after the test succeeds.
5. Keep the original setting written down as your way back.

---

## Development

### Backend

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/python -m pytest tests/
.venv/bin/python -m backend.main
```

On Windows, replace `.venv/bin/` with `.venv/Scripts/`. [CONTRIBUTING.md](docs/CONTRIBUTING.md) has the rest, and `python3 scripts/demo.py` runs the whole product with a simulated household.

### Frontend

```bash
cd frontend
npm ci
npm test
npm run dev
```

### Desktop packaging

```bash
cd desktop
bash build.sh
npm run build
```

### Android

```bash
cd mobile/android
gradle :core:test :app:assembleDebug
```

Every pull request runs backend tests on Python 3.11, 3.12 and 3.13 with a coverage floor, Ruff, Mypy, Bandit and ESLint, frontend tests and a production build, Electron syntax validation, Android tests and APK compilation, XCTest on an iOS simulator, and a complete Docker build with a smoke test (`tests.yml`). A browser end-to-end suite (`e2e.yml`) and an audit workflow (`deep-audit.yml`: dependency audits, CodeQL and other scanners) run alongside it, and a third workflow packages installable desktop builds for Windows, macOS (Intel and Apple Silicon), and Linux.

The fuzzing harnesses (`tests/fuzz/` for DNS, `tests/fuzz_api/` for the API), the mutation-testing notes ([docs/quality/MUTATION_TESTING.md](docs/quality/MUTATION_TESTING.md)) and the load-test harness (`scripts/loadtest/`, results in [docs/perf/SUMMARY.md](docs/perf/SUMMARY.md)) are described in [docs/overhaul/RESULTS.md](docs/overhaul/RESULTS.md).

---

## Project status

Home Radar is at version 2.0.0, which is **not released yet**. The 2.0 overhaul is being finished on top of the version that placed third in the 2026 Congressional App Challenge (Nevada District 3).

What is implemented and tested in the appliance: discovery, the DNS decision pipeline with categories, SafeSearch, allow lists and bypass protection, family profiles, pauses, bedtimes, new-device approval and guest passes, honest scores and grade, internet health, the timeline, privacy controls, pairing and the hardened management interface, backups and restore, the Spanish interface, and the desktop, Docker and mobile build paths.

Known open items: upstream DNS is plain port 53, and the dashboard is plain HTTP on the LAN. The iOS companion changes were written without a Swift toolchain and have not been run on a device. A pause leaves a phone's own test of the Wi-Fi alone so that the phone stays on it; that follows what Apple and Android publish and has not been tried with real phones.

Before Home Radar is described as production-ready, it still needs documented real-network validation on multiple old machines, physical ISO boot testing, DNS-failure drills, and at least one uninterrupted week-long household reliability test. The load and endurance work so far is incomplete: capacity was measured, but the long endurance run and the outage and restart drills were not ([docs/perf/SUMMARY.md](docs/perf/SUMMARY.md)).

---

## Documentation

For families:

- [Family guide for parents](docs/FAMILY_GUIDE.md) ([en español](docs/es/GUIA_FAMILIAR.md))
- [Old laptop setup guide](docs/OLD_LAPTOP_GUIDE.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)

For installing and running:

- [Installation and DNS rollback](docs/INSTALL.md)
- [Configuration reference (every environment variable)](docs/CONFIGURATION.md)
- [Security policy, threat model and status](SECURITY.md)
- [Changelog](CHANGELOG.md)
- [Third-party notices](NOTICE.md)

For judges, reviewers and contributors:

- [Five-minute quick start](docs/EVALUATOR_QUICKSTART.md) ([en español](docs/es/RECORRIDO_RAPIDO.md))
- [Code tour: learn from the project in ten stops](docs/CODE_TOUR.md) ([en español](docs/es/RECORRIDO_CODIGO.md))
- [What the 2.0 overhaul changed and how it was verified](docs/overhaul/RESULTS.md)
- [2.0 overhaul audit record](docs/overhaul/README.md)
- [Architecture](docs/ARCHITECTURE.md)
- [How the scores are calculated](docs/TRUST_SCORE.md)
- [Device fingerprinting](docs/DEVICE_FINGERPRINTING.md)
- [Security pipeline](docs/SECURITY_PIPELINE.md)
- [Open-source inspiration and prior art](docs/OPEN_SOURCE_INSPIRATION.md)
- [Contributing](docs/CONTRIBUTING.md)

## License

Home Radar is released under the [MIT License](LICENSE). Block lists downloaded at runtime keep their own licences; see [Block lists and their licences](#block-lists-and-their-licences).
