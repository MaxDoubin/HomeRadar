# Install Home Radar

Home Radar can run as a desktop application for evaluation or as a dedicated Linux appliance for full household DNS protection and LAN discovery.

## Desktop downloads

These stable links always point to the newest successful build from `main`:

- [Windows 64-bit installer](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Windows-x64-Setup.exe)
- [macOS for Apple Silicon](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-macOS-Apple-Silicon.dmg)
- [macOS for Intel processors](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-macOS-Intel.dmg)
- [Linux AppImage](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Linux-x86_64.AppImage)
- [Debian or Ubuntu DEB](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Linux-amd64.deb)
- [Android companion APK](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-Android.apk)
- [iOS Xcode source package](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/HomeRadar-iOS-Xcode-Source.tar.gz)
- [SHA-256 checksums](https://github.com/MaxDoubin/HomeRadar/releases/download/latest/SHA256SUMS.txt)

The desktop application binds only to `127.0.0.1`, stores data in the operating system's application-data directory, and disables port-53 DNS service by default. Use a dedicated Linux installation when other household devices need Home Radar as their DNS resolver.

The public builds are not yet commercially code-signed. Verify the checksum before bypassing an Apple Gatekeeper or Microsoft SmartScreen warning.

## Progressive Web App (no download)

Any running appliance also serves itself as an installable Progressive Web App at its
own dashboard address. Open that address in Chrome, Edge, or Safari and use the
browser's **Install app** / **Add to Home Screen** option — no download, certificate, or
app store required. The static app shell (HTML/JS/CSS/icons) is cached for offline use;
live device, alert, and traffic data still require a network connection to the
appliance.

Service worker registration only happens in a secure browsing context (HTTPS, or
`http://localhost`), per the Service Worker specification. It is a silent no-op on a
plain `http://<lan-ip>:8000` address — the common way to reach a household appliance —
so installability and offline caching are unavailable there today, but the dashboard
itself works exactly the same either way. Reverse-proxying the appliance behind HTTPS is
the way to unlock installability on a LAN address.

## Docker Compose appliance

Requirements: Linux, Docker Engine, and the Compose plugin.

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
cp .env.example .env
docker compose --env-file .env -f docker/docker-compose.yml up -d
```

`--env-file .env` matters: Compose otherwise looks for `.env` next to the compose
file (in `docker/`) and silently ignores the one you just edited.

Open `http://127.0.0.1:8000` in a browser running directly on the appliance, or open `http://<appliance-ip>:8000` from another device and enter the first-run code printed in the service logs.

```bash
# Docker or Docker Compose
docker logs homeradar 2>&1 | grep "PAIRING CODE"

# Native systemd installation
sudo journalctl -u homeradar --no-pager | grep "PAIRING CODE"
```

The headless first-run code is regenerated on each restart until setup is completed and expires after 30 minutes. After setup, new browsers and mobile applications use a ten-minute code generated from **Settings → Device pairing** on an already paired session.

The container:

- uses host networking so ARP, mDNS, SSDP, and DNS can reach the LAN;
- starts as root only long enough to switch to the unprivileged `homeradar` user, keeping
  just `NET_BIND_SERVICE` (DNS on port 53) and `NET_RAW` (ARP discovery). The
  `SETUID`/`SETGID`/`SETPCAP` capabilities in the compose file exist only for that
  switch and are removed from the app process's bounding set;
- runs with a read-only root filesystem and a temporary `/tmp`;
- persists the database, blocklists, and backups in the `homeradar-data` volume;
- leaves passive packet capture disabled by default.

Enabling passive traffic capture may require adding `NET_ADMIN`. Do not grant that capability unless the feature is intentionally enabled and understood.

## Published Docker image

On a Linux appliance (host networking, so discovery can see the whole LAN):

```bash
docker run -d \
  --name homeradar \
  --restart unless-stopped \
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

**Set your timezone:** change `TZ` in both commands to your own zone, or quiet hours and bedtimes will follow UTC.

Host networking only works on Linux. On Docker Desktop (Mac or Windows), or to try
Home Radar quickly anywhere, publish the ports instead:

```bash
docker run -d \
  --name homeradar \
  --restart unless-stopped \
  --init \
  -p 8000:8000 -p 53:53/udp -p 53:53/tcp \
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

In this bridge mode the dashboard and DNS filtering work normally, but ARP, mDNS, and
SSDP discovery only see the container's own Docker network, not your home LAN. Use
host networking on Linux for a full appliance.

## Native Debian service

On Debian 12 or newer:

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
sudo ./scripts/setup.sh
```

The installer builds the dashboard, creates `/opt/homeradar`, stores runtime data in `/var/lib/homeradar`, installs the systemd service and blocklist timer, and creates `/etc/homeradar/homeradar.env`.

Edit the environment file for optional email or AbuseIPDB credentials, then restart:

```bash
sudo systemctl restart homeradar
sudo systemctl status homeradar
```

## Secure first-run flow

1. Open the dashboard directly on the appliance, or retrieve the temporary code from local service logs.
2. Pair the first browser when required.
3. Complete household name, DNS resolver, optional digest address, and notification settings.
4. Run discovery and review detected devices.
5. From Settings, generate a six-digit code for each additional browser or mobile device.
6. Enter the code on that device. Normal pairing codes expire after ten minutes and are single-use.
7. Rotate the access token from Settings if a paired device is lost or compromised.

Do not expose port 8000 directly to the public internet. Home Radar is intended for a trusted home LAN or a properly secured private VPN.

## DNS activation

Do not change router DNS until the service and one test client work correctly.

1. Confirm `http://<appliance-ip>:8000/health` reports a healthy database and service.
2. Configure one test client to use `<appliance-ip>` as its DNS server.
3. Confirm ordinary domains resolve.
4. Confirm a known test entry in the local blocklist is denied.
5. Configure the router's DHCP DNS server as `<appliance-ip>`.
6. Keep the router or provider resolver documented as the rollback setting.

Port 53 requires `NET_BIND_SERVICE`; ARP discovery requires `NET_RAW`. DNS filtering still works when optional passive traffic capture is disabled.

## Health, retention, and backups

`GET /health` remains public so container and systemd health checks can operate. Inventory, alerts, settings, traffic, backups, and all modifying endpoints require a paired session when accessed remotely.

Home Radar retains DNS and traffic metadata for 30 days and resolved alerts for 180 days by default. It creates one integrity-checked SQLite backup per day and retains the latest seven. Backup downloads require authentication.

Further retention (override with `HOMERADAR_*` environment variables): events 90 days, the newest 200 trust-score rows per device, resolved exposure findings 30 days, unresolved `info` alerts auto-resolve after 30 days and `warning` alerts after 90, and at most 5,000 open non-critical alerts are kept.

### Restoring a backup

Restore is an offline, command-line operation. Stop the appliance first, then run:

```bash
python scripts/restore_backup.py /path/to/homeradar-YYYYMMDDTHHMMSS...Z.db --dry-run   # validate only
python scripts/restore_backup.py /path/to/homeradar-YYYYMMDDTHHMMSS...Z.db             # asks for confirmation
```

The script checks `PRAGMA integrity_check`, the core tables and that the backup's schema version is not newer than this release, copies the current database to `pre-restore/` next to it, and atomically swaps in the backup. Pairing tokens are not stored in backups, so devices must pair again after a restore. Backups are written to a hidden temporary name and renamed only after they pass the integrity check; a database upgrade that changes the schema first saves `homeradar.db.pre-v<N>.bak`.

### API limits

Request bodies are limited to 256 KB (`HOMERADAR_MAX_BODY_BYTES`; HTTP 413). Error responses keep `detail` and add `error: {code, message}`. Every response carries `X-HomeRadar-API-Version`. `/alerts` and `/findings` accept optional `limit` (max 1000), `offset` and `severity`; without them the full list is returned as before.

## Upgrading from 1.x

Your devices, rules, alerts, history and settings move over by themselves, and paired phones
stay paired. Download a backup from **Settings** first; it takes a minute and costs nothing.
How you upgrade depends on how you installed:

- **Native Debian or Ubuntu:** in your download of Home Radar run `git pull`, then
  `sudo ./scripts/setup.sh`. The new version is built while the old one keeps working. If it
  does not start, the old version and its database are put back.
- **Docker Compose:** run `git pull`, then
  `docker compose --env-file .env -f docker/docker-compose.yml up -d --build`. Without
  `--build` Docker keeps using the old image.
- **Published Docker image:** run `docker pull ghcr.io/maxdoubin/homeradar:latest` and
  `docker rm -f homeradar`, then the same `docker run` command as before. Your data is in the
  `homeradar-data` volume, not in the container.
- **Desktop app:** close Home Radar and install the new version over the old one.

What you will notice afterwards: old "Blocked DNS request" notices are filed as resolved,
because 2.0 raises alerts only for real threats, and scores are worked out in a new way, so
the numbers change even though your home did not.

To go back, install 1.x again in the same way. It can open a database that 2.0 has used and
ignores what is new, such as people and weekend bedtimes. On a native installation the
database from just before each upgrade is also kept as
`/var/lib/homeradar/backups/pre-upgrade-<date>.db` (the newest three).

## Live ISO

The live-build configuration is in `iso/`. Build on Debian with `live-build` and `rsync` installed:

```bash
cd iso
sudo ./build-iso.sh
```

The script creates Debian Bookworm hybrid images for amd64 and i386. These images still require physical boot, networking, graphics, and DNS testing on target hardware before they should be published as supported downloads.

## Reverse proxies and host names

Home Radar only answers to its own names: `localhost`, loopback and LAN addresses, `homeradar.local`, this
machine's hostname and the host in `HOMERADAR_PUBLIC_URL`. Add more with `HOMERADAR_ALLOWED_HOSTS`
(comma-separated); other `Host` headers get HTTP 421. Forwarded headers (`X-Forwarded-*`, `Forwarded`, `Via`)
are ignored by default, and a loopback request carrying any of them is not trusted as "the appliance itself", so
a same-host reverse proxy cannot give remote users a no-token session. Behind a proxy, clients must pair. Set
`HOMERADAR_TRUST_PROXY=1` only if the proxy overwrites `X-Forwarded-For`.

## Safety and privacy

- Home Radar stores network metadata locally in SQLite.
- AbuseIPDB is optional and sends only public destination IP addresses to that provider.
- Blocking a device affects DNS requests handled by Home Radar; it is not a router firewall rule and cannot block hard-coded IP traffic.
- Passive visibility depends on topology. Normal switches may hide unicast traffic unless a mirror port is configured.
- Remote management requires a pairing token, including WebSocket snapshots and database backups.
- Cross-origin browser access is disabled unless the operator explicitly configures trusted origins.
