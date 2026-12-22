# Troubleshooting

Start with the health endpoint. It is public and tells you whether the database, disk, DNS
proxy and blocklist are healthy:

```bash
curl http://127.0.0.1:8000/health
```

Every environment variable mentioned below is documented in
[CONFIGURATION.md](CONFIGURATION.md).

## Port 53 is already in use (Ubuntu and systemd-resolved)

**Symptom:** the container or service fails to start with "address already in use", or
DNS filtering shows as off. On Ubuntu desktop and many server images, `systemd-resolved`
listens on `127.0.0.53:53` (and sometimes `0.0.0.0:53` via its stub listener).

Check what holds the port:

```bash
sudo ss -lntup 'sport = :53'
```

Pick one fix:

1. **Free the port (appliance on Ubuntu).** Disable the stub listener, then restart:
   ```bash
   sudo mkdir -p /etc/systemd/resolved.conf.d
   printf '[Resolve]\nDNSStubListener=no\n' | sudo tee /etc/systemd/resolved.conf.d/homeradar.conf
   sudo ln -sf /run/systemd/resolve/resolv.conf /etc/resolv.conf
   sudo systemctl restart systemd-resolved
   ```
   Then restart Home Radar. The appliance machine itself keeps resolving names through
   `systemd-resolved`'s upstream servers.
2. **Run DNS on another port while you test.** Set `HOMERADAR_DNS_PORT=5354` (the default
   outside Docker) and point a test client at it with a tool that allows a custom port
   such as `dig -p 5354 @<appliance-ip> example.com`. Routers cannot use a custom port, so
   this is for testing only.
3. **Turn DNS off** with `HOMERADAR_DNS_ENABLED=false`. Discovery, alerts and the
   dashboard still work.

## Docker Desktop (Mac and Windows) and bridge mode

`--network host` only works on Linux. On Docker Desktop, publish ports instead:

```bash
docker run -d --name homeradar -e TZ=America/Los_Angeles \
  -p 8000:8000 -p 53:53/udp -p 53:53/tcp \
  -v homeradar-data:/data ghcr.io/maxdoubin/homeradar:latest
```

In bridge mode the dashboard and DNS filtering work, but ARP, mDNS and SSDP discovery only
see the container's own Docker network, so you will see few or no household devices. That
is a Docker limitation, not a bug. For full LAN discovery use a Linux machine with host
networking, or use the desktop app for a quick look. Port 53 may also be taken by the host
(Windows "Internet Connection Sharing", macOS mDNS helpers); map a different host port, for
example `-p 5353:53/udp -p 5353:53/tcp`.

## Port 8000 is already in use

**Symptom:** "bind: address already in use" on port 8000, or the page opens something else.

```bash
sudo ss -lntp 'sport = :8000'      # Linux
lsof -i :8000                      # macOS
netstat -ano | findstr :8000       # Windows
```

Stop the other program, or move Home Radar: set `HOMERADAR_API_PORT=8080` (native or
desktop-style runs), or for Docker with bridge networking publish `-p 8080:8000`. Remember
to use the new port in the dashboard address and in the phone app.

## I lost the pairing code

Pairing codes are single-use, six digits, and expire (10 minutes after setup, 30 minutes
for the headless first-run code). Repeated wrong guesses lock pairing temporarily, so wait a
few minutes before retrying.

- **You can open the appliance's own screen:** browse to `http://127.0.0.1:8000` directly on
  the appliance. A browser on the appliance itself can bootstrap access without a code, then
  open **Settings, Device pairing** to generate a fresh code for your phone or laptop.
- **Headless appliance:** read the code from the logs. A new first-run code is generated on
  every restart until setup is completed.
  ```bash
  docker logs homeradar 2>&1 | grep "PAIRING CODE"            # Docker
  sudo journalctl -u homeradar --no-pager | grep "PAIRING CODE"  # native install
  ```
- **A paired device was lost:** rotate the access token from Settings so the old token stops
  working.

## Desktop app says "Home Radar could not start" (backend couldn't start)

The desktop app launches a bundled backend and waits for it. The error dialog prints the
log path; the log is `backend.log` in the app's data folder:

| OS | Typical location |
|---|---|
| Windows | `%APPDATA%\Home Radar\backend.log` |
| macOS | `~/Library/Application Support/Home Radar/backend.log` |
| Linux | `~/.config/Home Radar/backend.log` |

(The folder name follows the app's product name; if you do not find it, look for
`backend.log` under the same parent folder.) The log is appended on every launch, so read
the last `=== Home Radar startup ... ===` block.

Common causes: antivirus or SmartScreen quarantined the bundled backend executable
(restore it or allow-list the install folder), the data folder is read-only or on a full
disk, or a corrupt database from a force-quit (move `homeradar.db` aside and restart; the
app creates a new one, and daily backups live in the `backups` folder next to it). The
desktop app picks a free port automatically, so a port conflict is not the usual cause. If
it keeps failing, open an issue and attach the last startup block of `backend.log`.

## The appliance died and the household has no DNS (rollback)

Home Radar sits beside your router, not inline, so your internet connection stays up. But if
the router hands out the appliance as its only DNS server, websites and most apps stop
working on every device that uses it until the appliance is back or the setting is changed.
If the computer is simply off or asleep, turning it on is enough.

Fastest recovery, no matter what failed:

1. Log in to the router and set the DHCP DNS server back to the original value (your ISP's
   resolver, or a public one such as `1.1.1.1` and `8.8.8.8`). Write the original value
   down before you ever switch, as [INSTALL.md](INSTALL.md) recommends.
2. Renew each device's lease, or toggle Wi-Fi off and on. Until then clients keep using the
   appliance address.
3. For a single machine, set its DNS manually to `1.1.1.1` in its network settings to
   regain access immediately.

Then restart the appliance and check `curl http://127.0.0.1:8000/health`. Only switch the
router back after the check passes and a test client resolves normally.

## The blocklist is empty or shows "Loading blocklists"

DNS blocking needs a downloaded list at `HOMERADAR_BLOCKLIST_PATH` (default
`<data dir>/blocklist.txt`).

- **No internet from the appliance, or the source is unreachable.** Check
  `curl -I https://big.oisd.nl/domainswild2` from the appliance. The proxy keeps serving the
  previous list if a refresh fails, but on a first run there is nothing to keep.
- **Auto-update is off.** `HOMERADAR_BLOCKLIST_AUTO_UPDATE` defaults to `false` for native
  and desktop runs (the Docker image turns it on). Use the blocklist update button in
  Settings, or enable the variable.
- **Native or ISO installs.** The `homeradar-blocklists` systemd timer downloads the list in
  a separate process, and the running service may not pick it up until it restarts. After
  an update, run `sudo systemctl restart homeradar`. Check the timer with
  `systemctl list-timers homeradar-blocklists.timer`.
- **Demo mode.** The public demo turns the manual blocklist update off for remote visitors,
  and has no household DNS traffic, so an empty blocklist there is expected.
- **Custom sources.** Check `HOMERADAR_BLOCKLIST_URLS` for typos; entries are comma
  separated with no spaces required.

## Quiet hours or bedtimes fire at the wrong time

Containers usually run in UTC. Set your timezone: `-e TZ=America/Los_Angeles` on
`docker run`, `TZ` in your compose environment, or `HOMERADAR_TIMEZONE`, or choose a
household timezone in the dashboard.

## The demo is slow to open on Render

The free Render plan sleeps after about 15 minutes idle; the first request can take around a
minute while the container starts. Open the link once ahead of a presentation. Demo data
resets whenever the instance restarts.
