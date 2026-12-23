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

### On a Mac: let Home Radar see your network

Since macOS 15 a Mac asks before an app may talk to devices at home. When it asks about Home
Radar, choose **Allow**. Without it Home Radar finds almost nothing.

Did you choose **Don't Allow**, or never see the question? Open the Apple menu, choose
**System Settings**, then **Privacy & Security**, then **Local Network**, and turn on Home
Radar. The Protection page tells you when this is needed, and the message goes away by itself.

The app isn't signed with a paid Apple certificate, so after an update your Mac may ask again.
More help: [Your Mac is holding Home Radar back](TROUBLESHOOTING.md#your-mac-is-holding-home-radar-back).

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

Set your time zone: either the `TZ` line in `.env`, or later in the dashboard under
**Settings → Household clock**. Bedtimes follow it.

Only the variables listed in `docker/docker-compose.yml` reach the container. To use another
one from the [configuration reference](CONFIGURATION.md), add it to that file's
`environment:` section.

To update later: `git pull`, then run
`docker compose --env-file .env -f docker/docker-compose.yml pull` and the `up -d` command
again. Your data is in the volume and stays.

Open `http://127.0.0.1:8000` in a browser running directly on the appliance, or open `http://<appliance-ip>:8000` from another device and enter the first-run code printed in the service logs.

```bash
# Docker or Docker Compose
docker logs homeradar 2>&1 | grep "PAIRING CODE"

# Native systemd installation
sudo journalctl -u homeradar --no-pager | grep "PAIRING CODE"
```

The headless first-run code is regenerated on each restart until setup is completed and expires after 30 minutes. After setup, new browsers and mobile applications use a ten-minute code: on an already paired browser open **Settings → Phones & tablets → Pair the mobile app** and click **Generate pairing code**.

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

**Set your timezone:** change `TZ` in this command and the next one to your own zone, or quiet hours and bedtimes will follow UTC until you choose a zone in the dashboard (**Settings → Household clock**).

Host networking only works on Linux. On Docker Desktop (Mac or Windows), or to try
Home Radar quickly anywhere, publish the ports instead:

```bash
docker run -d \
  --name homeradar \
  --restart unless-stopped \
  --log-opt max-size=10m --log-opt max-file=3 \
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

For Debian 12 and 13, Ubuntu 24.04 and newer versions of both, on a 64-bit PC or a Raspberry
Pi. The script brings what it needs. Building the dashboard takes a recent Node.js; where the
system has none, the official one is downloaded, checked, used for the build and deleted again.

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
sudo ./scripts/setup.sh
```

The installer builds the dashboard, creates `/opt/homeradar`, stores runtime data in `/var/lib/homeradar`, installs the systemd service and blocklist timer, and creates `/etc/homeradar/homeradar.env`. To upgrade, `git pull` and run it again: it copies the database first, keeps your settings, and puts the previous version back if the new one does not start.

Edit the environment file for your time zone (`HOMERADAR_TIMEZONE`), another port (`HOMERADAR_API_PORT`) or an AbuseIPDB key, then restart. Email is easier to set up in the dashboard, under **Settings → Weekly email**.

```bash
sudo systemctl restart homeradar
sudo systemctl status homeradar
```

## Secure first-run flow

1. Open the dashboard directly on the appliance, or retrieve the temporary code from local service logs.
2. Pair the first browser when required.
3. Complete household name, DNS resolver, optional digest address, and notification settings.
4. Run discovery and review detected devices.
5. Under **Settings → Phones & tablets**, click **Generate pairing code** for each additional browser or mobile device.
6. On a phone, check that the app shows the same address as the one beside the code. Another device on the Wi-Fi could use the same name. If it differs, type the address yourself.
7. Enter the code on that device. Normal pairing codes expire after ten minutes and are single-use.
8. If a paired device is lost, use **Sign out every phone** on the same card. It replaces the secret key, so every other device has to pair again.

Do not expose port 8000 directly to the public internet. Home Radar is intended for a trusted home LAN or a properly secured private VPN.

## DNS activation

Do not change router DNS until the service and one test client work correctly.

Before you start, open **Protection** in the dashboard, print the **rescue card** (one page, how to undo all of this) and follow **Keep this address** so the appliance's address never changes.

1. Confirm `http://<appliance-ip>:8000/health` reports a healthy database and service.
2. Configure one test client to use `<appliance-ip>` as its DNS server.
3. Confirm ordinary websites open on it.
4. On the **Protection** page click **Test my protection**: a normal website must resolve and a listed one must be blocked. Home Radar then remembers this address and warns you if it ever changes ([how that works](TROUBLESHOOTING.md#home-radars-address-changed-websites-stopped-opening-at-home)).
5. Write down the router's current DNS setting. It is your way back, and the rescue card has a box for it.
6. Set the router's DNS server (often under DHCP or LAN) to `<appliance-ip>`. Leave the second DNS box empty, because a second server lets devices skip Home Radar.

While the appliance is switched off, devices that use only Home Radar cannot open websites. [Troubleshooting](TROUBLESHOOTING.md#the-appliance-died-and-the-household-has-no-dns-rollback) has the quick way back.

Port 53 requires `NET_BIND_SERVICE`; ARP discovery requires `NET_RAW`. DNS filtering still works when optional passive traffic capture is disabled.

## Health, retention, and backups

`GET /health` remains public so container and systemd health checks can operate. Inventory, alerts, settings, traffic, backups, and all modifying endpoints require a paired session when accessed remotely.

Home Radar retains DNS and traffic metadata for 30 days and resolved alerts for 180 days by default. It creates one integrity-checked SQLite backup per day and retains the latest seven. Backup downloads require authentication. The daily backup is skipped when less than twice the size of the database is free.

Further retention (override with `HOMERADAR_*` environment variables): events 90 days, the newest 200 trust-score rows per device, resolved exposure findings 30 days, unresolved `info` alerts auto-resolve after 30 days and `warning` alerts after 90, and at most 5,000 open non-critical alerts are kept. At most 2 million lookups are kept. Devices nobody reviewed, named or gave rules are forgotten 90 days after they were last seen, or 30 days after a short visit.

### Restoring a backup

A restore replaces everything Home Radar knows with what the backup holds. The database from
just before is kept too, in the folder `pre-restore`. `FILE` below is a backup you downloaded
from **Settings**, or one of the daily ones, which are named after the moment they were made.

**Native Debian or Ubuntu:**

```bash
sudo ls /var/lib/homeradar/backups
sudo systemctl stop homeradar
sudo /opt/homeradar/.venv/bin/python /opt/homeradar/scripts/restore_backup.py FILE
sudo systemctl reset-failed homeradar
sudo systemctl start homeradar
```

`reset-failed` makes the system forget earlier crashes. Without it, a Home Radar that kept
crashing a moment ago may not be allowed to start.

**Docker**, however the container was started. The daily backups:

```bash
docker exec --user homeradar homeradar ls /data/backups
docker stop homeradar
docker run --rm -it --volumes-from homeradar --entrypoint python3 \
  "$(docker inspect -f '{{.Config.Image}}' homeradar)" scripts/restore_backup.py /data/backups/FILE
docker start homeradar
```

For a backup you downloaded, go to its folder first, add `-v "$PWD":/from:ro` after
`--volumes-from homeradar`, and write `/from/FILE` at the end.

**Desktop app:** quit Home Radar. In its data folder, rename `homeradar.db` to keep it, delete
`homeradar.db-wal` and `homeradar.db-shm` if they are there, and copy the backup in under the
name `homeradar.db`. Then open Home Radar again. The folder is `%APPDATA%\desktop` on Windows,
`~/Library/Application Support/desktop` on a Mac and `~/.config/desktop` on Linux; the daily
backups are in `backups` inside it.

Afterwards every phone and browser pairs once more, because backups hold no pairing keys. (The
desktop app pairs with itself.) They do not hold your email password either: type it again under
**Settings → Weekly email**; Home Radar reminds you. The start-up log shows the code:
`sudo journalctl -u homeradar --no-pager | grep "PAIRING CODE:"` or
`docker logs homeradar 2>&1 | grep "PAIRING CODE:"`. It works for 30 minutes; restarting Home
Radar makes a new one.

Add `--dry-run` to the restore command to check a backup without restoring it.

The script checks `PRAGMA integrity_check`, the core tables and that the backup's schema version is not newer than this release, copies the current database to `pre-restore/` next to it, and atomically swaps in the backup. Started with `sudo`, it works as the owner of the data folder rather than as root. Pairing tokens and the email password are not stored in backups and are removed from any file you restore, so after a restore devices must pair again and you type the email password again under **Settings, Weekly email** (Home Radar reminds you). Backups are written to a hidden temporary name and renamed only after they pass the integrity check; a database upgrade that could lose anything first saves `homeradar.db.pre-v<N>.bak`.

The setup script saves the whole database as `backups/pre-upgrade-<date>.db` before an upgrade. You can restore that file the same way. It is complete for its first day; after that Home Radar takes the passwords and the access token out. The copies in `pre-restore/` and the `.bak` files stay complete, so do not share them. The appliance deletes all of these after 30 days, except the newest of each kind.

### API limits

Request bodies are limited to 256 KB (`HOMERADAR_MAX_BODY_BYTES`; HTTP 413). Error responses keep `detail` and add `error: {code, message}`. Every response carries `X-HomeRadar-API-Version`. `/alerts` and `/findings` accept optional `limit` (max 1000), `offset` and `severity`; without them the full list is returned as before.

## Upgrading from 1.x

Your devices, rules, alerts, history and settings move over by themselves, and paired phones
stay paired. Download a backup from **Settings** first; it takes a minute and costs nothing.
([Restoring a backup](#restoring-a-backup) shows how to use it.)
How you upgrade depends on how you installed:

- **Native Debian or Ubuntu:** in your download of Home Radar run `git pull`, then
  `sudo ./scripts/setup.sh`. The new version is built while the old one keeps working. Then the
  database is converted, which takes seconds in most homes and some minutes with a very long
  history on an old disk. If anything goes wrong, the old version and its database are put
  back. The upgrade needs free disk space of about two and a half times the size of the
  database, and says so before it changes anything.
- **Docker Compose:** run `git pull`, then
  `docker compose --env-file .env -f docker/docker-compose.yml up -d --build`. Without
  `--build` Docker keeps using the old image.
- **Published Docker image:** first give the image you have a name of its own, as your way
  back: `docker tag ghcr.io/maxdoubin/homeradar:latest homeradar:before-2.0`. Then run
  `docker pull ghcr.io/maxdoubin/homeradar:latest` and `docker rm -f homeradar`, and the same
  `docker run` command as before. Your data is in the `homeradar-data` volume, not in the
  container.
- **Desktop app:** close Home Radar and install the new version over the old one. If you still
  have the old installer, keep it: it is the only way back.

What you will notice afterwards: old "Blocked DNS request" notices are filed as resolved,
because 2.0 raises alerts only for real threats, and scores are worked out in a new way, so
the numbers change even though your home did not.

### Going back to 1.x

1.x can open a database that 2.0 has used. It ignores what is new, such as people and weekend
bedtimes. The download links always give the newest version, so how to go back depends on what
you have:

- **Native Debian or Ubuntu:** `f79f4ce` is the last 1.x version. In your download of Home Radar:

  ```bash
  git fetch origin
  git checkout f79f4ce
  sudo systemctl stop homeradar
  sudo systemctl reset-failed homeradar
  sudo ./scripts/setup.sh
  ```

  To return to 2.0 later: `git checkout main`, `git pull`, and `sudo ./scripts/setup.sh`.
- **Docker Compose:** `git checkout f79f4ce`, then the same `up -d --build` command.
- **Published Docker image:** `docker rm -f homeradar`, then your `docker run` command with
  `homeradar:before-2.0` as the image, if you named it before upgrading. No 1.x image is
  published under a name of its own; without yours, use Docker Compose as above.
- **Desktop app:** install the old version from the installer you kept. There is no 1.x
  download any more.

To also undo what happened to the data since then, restore the backup you downloaded before
upgrading ([Restoring a backup](#restoring-a-backup)), while 2.0 is still installed. On a
native installation the database from just before each upgrade is kept as well, as
`/var/lib/homeradar/backups/pre-upgrade-<date>.db` (the newest three).

## Live ISO

The live-build configuration is in `iso/`. Build on Debian 12 or 13, from a git checkout:

```bash
sudo apt-get install -y live-build rsync git
cd iso
sudo ./build-iso.sh
```

The script creates one Debian 12 (bookworm) hybrid image for 64-bit PCs (amd64). It still needs physical boot, networking, graphics, and DNS testing on target hardware before it should be published as a supported download.

## Reverse proxies and host names

Home Radar only answers to its own names: `localhost`, loopback and LAN addresses, `homeradar.local`, this
machine's hostname and the host in `HOMERADAR_PUBLIC_URL`. Add more with `HOMERADAR_ALLOWED_HOSTS`
(comma-separated); other `Host` headers get HTTP 421. Forwarded headers (`X-Forwarded-*`, `Forwarded`, `Via`)
are ignored by default, and a loopback request carrying any of them is not trusted as "the appliance itself", so
a same-host reverse proxy cannot give remote users a no-token session. Behind a proxy, clients must pair. Set
`HOMERADAR_TRUST_PROXY=1` only if the proxy overwrites `X-Forwarded-For`. Without it, all visitors through the proxy count as one client, so five wrong pairing codes lock pairing for all of them for five minutes.

## Safety and privacy

- Home Radar stores network metadata locally in SQLite.
- AbuseIPDB is optional and sends only public destination IP addresses to that provider.
- Blocking a device affects DNS requests handled by Home Radar; it is not a router firewall rule and cannot block hard-coded IP traffic.
- Passive visibility depends on topology. Normal switches may hide unicast traffic unless a mirror port is configured.
- Remote management requires a pairing token, including WebSocket snapshots and database backups.
- Cross-origin browser access is disabled unless the operator explicitly configures trusted origins.
