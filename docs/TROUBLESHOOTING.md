# Troubleshooting

**Start in the dashboard.** The **Protection** page has a **Test my protection** button: it
looks up one normal website and one that should be blocked, and says which of the two went
wrong. If a single website does not open, go to **Traffic** and use **Check a website**.

If the dashboard itself does not open, ask the health address on the appliance. It needs no
sign-in and says whether the database, disk, DNS and block lists are fine (`"degraded"`
means one of them needs attention):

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
example `-p 5353:53/udp -p 5353:53/tcp`. That is fine for a test, but routers and phones only
use port 53.

In bridge mode every visitor looks like it comes from Docker, so even a browser on the same
computer has to enter the pairing code from `docker logs homeradar`.

## Port 8000 is already in use

**Symptom:** "bind: address already in use" on port 8000, or the page opens something else.

```bash
sudo ss -lntp 'sport = :8000'      # Linux
lsof -i :8000                      # macOS
netstat -ano | findstr :8000       # Windows
```

Stop the other program, or move Home Radar:

- **Native install:** set `HOMERADAR_API_PORT=8080` in `/etc/homeradar/homeradar.env`, then
  `sudo systemctl restart homeradar`.
- **Docker Compose:** set `HOMERADAR_API_PORT=8080` in `.env` and run the `up -d` command again.
- **`docker run` with host networking:** add `-e HOMERADAR_API_PORT=8080`.
- **Docker with published ports:** publish `-p 8080:8000`.

Use the new port in the dashboard address and in the phone app; an app that finds Home Radar by
itself gets the new port too, except with published ports. If `HOMERADAR_PUBLIC_URL` is set in
your environment file, it is the address in the weekly email: change the port there or leave it
empty.

## I lost the pairing code

Pairing codes are single-use, six digits, and expire (10 minutes after setup, 30 minutes
for the headless first-run code). Repeated wrong guesses lock pairing temporarily, so wait a
few minutes before retrying.

- **You can open the appliance's own screen:** browse to `http://127.0.0.1:8000` directly on
  the appliance. A browser on the appliance itself gets in without a code. Then open
  **Settings → Phones & tablets** and click **Generate pairing code** for your phone or laptop.
- **Another browser is still signed in:** make the code there, in the same place.
- **Headless appliance:** read the code from the logs. A new first-run code is generated on
  every restart until setup is completed.
  ```bash
  docker logs homeradar 2>&1 | grep "PAIRING CODE"            # Docker
  sudo journalctl -u homeradar --no-pager | grep "PAIRING CODE"  # native install
  ```
- **A paired device was lost:** use **Sign out every phone** in the same place. The old
  secret key stops working, and every other phone has to pair again.

## Desktop app says "Home Radar couldn't start"

The page names what went wrong and what to do about it:

| What the page says | What it means |
|---|---|
| Part of Home Radar is missing | Usually an antivirus put it in quarantine. Allow Home Radar there, then install it again. |
| Your data was saved by a newer version | An older Home Radar was installed over a newer one. Install the newest version. |
| This computer's disk is full | Free some space, then choose **Try again**. |
| Home Radar took too long to start | The computer is very busy, or very slow. Choose **Try again**. |
| The part that watches your network stopped | Something else. The log has the reason; see below. |

"Home Radar keeps stopping" means that it started, stopped by itself, and was started again
three times within ten minutes. **Try again** starts it once more.

**Open log folder** on that page shows `backend.log`. Without the page, look here:

| OS | Data folder |
|---|---|
| Windows | `%APPDATA%\desktop` |
| macOS | `~/Library/Application Support/desktop` |
| Linux | `~/.config/desktop` |

Every start adds to the log, so read from the last `=== Home Radar startup ... ===` line. If
it says that the database is damaged (for example "database disk image is malformed"),
[restore a backup](INSTALL.md#restoring-a-backup). The app picks a free port by itself, so
another program on the same port is not the cause. If it keeps failing, open an issue with the
last part of the log; it can contain names and addresses from your network, so look through it
first.

## The appliance died and the household has no DNS (rollback)

Home Radar sits beside your router, not inline, so the internet itself keeps working. Only
name resolution is affected if the router hands out the appliance as its DNS server.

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

## Home says "Blocklists not downloaded yet" or "Blocklist update failed"

Ads, trackers and dangerous websites are only blocked once the lists have been downloaded. A
new installation does that by itself shortly after the first start; give it a few minutes.

- **Try again now.** Open **Settings → Protection → Dangerous website blocklists** and click
  **Update now**. If it fails, the message says which address could not be reached.
- **No internet from the appliance, or the source is unreachable.** Check
  `curl -I https://big.oisd.nl/domainswild2` on the appliance. The previous list stays in use
  if a refresh fails, but on a first run there is nothing to keep.
- **The list gets old.** A missing list is always downloaded, but regular refreshes depend on
  how you installed: the Docker image refreshes by itself, a native install has a systemd
  timer (`systemctl list-timers homeradar-blocklists.timer`), and everything else needs
  `HOMERADAR_BLOCKLIST_AUTO_UPDATE=true` or the **Update now** button. The running service
  notices a new list on its own; no restart is needed.
- **Demo mode.** The public demo turns the manual blocklist update off for remote visitors,
  and has no household DNS traffic, so an empty blocklist there is expected.
- **Custom sources.** Check `HOMERADAR_BLOCKLIST_URLS` for typos; entries are comma
  separated with no spaces required.

## Quiet hours or bedtimes fire at the wrong time

Containers usually run in UTC. The easiest fix is in the dashboard: **Settings → Household
clock → Time zone**. It wins over everything else. Without it Home Radar follows
`HOMERADAR_TIMEZONE`, then the computer's own clock (`TZ` for a container, as in
`-e TZ=America/Los_Angeles`).

## The demo is slow to open on Render

This only matters if you host the demo from `render.yaml` yourself. The free Render plan
sleeps after about 15 minutes idle; the first request can take around a minute while the
container starts. Open the link once ahead of a presentation. Demo data resets whenever the
instance restarts. The [one-command demo](EVALUATOR_QUICKSTART.md) on your own computer has
no such wait.
