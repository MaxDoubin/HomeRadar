# Repurposing an Old Laptop with Home Radar

An old laptop makes a good always-on Home Radar appliance. This guide uses the
two paths that are tested and supported: **Debian netinst + the Home Radar
installer script**, or **Debian + Docker**. A live ISO exists, but it is
experimental and is not the recommended route (see the last section).

## What you need

1. **A 64-bit laptop or PC** (x86-64) with at least 2 GB RAM and 8 GB free disk. 32-bit-only machines are not supported: the backend's Python dependencies publish no 32-bit wheels.
2. **A USB flash drive** (4 GB or more). **All data on it will be erased.**
3. **An Ethernet cable** to your router. Wi-Fi can work, but wired is far more reliable for a DNS server.
4. **Another computer** to download Debian and write the USB drive.

Installing Debian **erases the laptop's existing system**. Back up anything you want to keep.

## Step 1: Install Debian

1. Download the Debian "netinst" ISO (amd64) from <https://www.debian.org/distrib/netinst>.
2. Write it to the USB drive with [balenaEtcher](https://etcher.balena.io/) or Rufus.
3. Plug the USB drive into the laptop, connect Ethernet and power, and turn it on while pressing the boot-menu key (commonly F12, F9, F10, Esc or F2; the splash screen usually names it).
4. Choose "Install" (text mode is fine). When asked for software, untick the desktop environment and tick **SSH server** and **standard system utilities**.
5. When it finishes, remove the USB drive and reboot.

Tip: in the laptop's settings, set "Lid close action" to do nothing (`HandleLidSwitch=ignore` in `/etc/systemd/logind.conf`) so it keeps running with the lid shut.

## Step 2: Install Home Radar

Log in on the laptop (or over SSH) and run:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
sudo ./scripts/setup.sh
```

The script installs the dependencies (it needs Node.js 20 or newer to build the dashboard; Debian 12's default Node is older, so install a current Node.js first if the script says so), builds the dashboard, downloads the DNS blocklists, installs the systemd services and starts Home Radar. It is safe to re-run to upgrade: it backs up the database, restarts the service and keeps your settings in `/etc/homeradar/homeradar.env`.

**Set your timezone** in `/etc/homeradar/homeradar.env` (`HOMERADAR_TIMEZONE=America/New_York`, for example), then `sudo systemctl restart homeradar`. Bedtime schedules use this clock.

### Alternative: Docker

If you prefer containers, install Docker (`sudo apt-get install -y docker.io docker-compose-v2`) and follow the Docker section of [INSTALL.md](INSTALL.md). Set `TZ` as described there.

## Step 3: Open the dashboard

1. On the laptop, find its address: `hostname -I` (for example `192.168.1.50`). Also check your router's device list.
2. From another device on the same network, open `http://<that address>:8000`.
3. The dashboard asks for a pairing code. On the laptop run:
   ```bash
   sudo journalctl -u homeradar --no-pager | grep "PAIRING CODE"
   ```
   Enter the 6-digit code. (A browser on the laptop itself, at `http://127.0.0.1:8000`, skips pairing.)
4. Follow the first-run wizard.

Give the laptop a **fixed address** (a DHCP reservation in your router) so the DNS address never changes.

## Step 4: Turn on protection

Do not change router DNS until one test device works.

1. On a phone or PC, set the DNS server manually to the laptop's address and browse normally. Confirm queries appear in the dashboard.
2. When you are happy, write down the DNS server your router uses now, then set the router's DHCP **DNS server** to the laptop's address.

From now on the laptop has to stay on, awake and connected. If it is off, websites stop opening on every device that uses it. Turn it back on, or put the old DNS value back in the router, and they open again.

## Optional: a status screen

If the laptop has a screen you want to keep on, the kiosk page shows the security grade, device count, open alerts and **the address to open the dashboard from**. Install a minimal desktop and launch the helper:

```bash
sudo apt-get install -y --no-install-recommends xserver-xorg xinit openbox chromium x11-xserver-utils curl
startx /opt/homeradar/kiosk/homeradar-kiosk.sh
```

The helper waits until Home Radar is up, keeps the screen from blanking, and restarts the browser if it closes. To start it automatically, put the same command in an autologin session of your choice.

## Experimental: live ISO

`iso/build-iso.sh` can build an amd64 live image (see "Live ISO" in [INSTALL.md](INSTALL.md)). Be aware of its limits before using it:

- **A live session keeps everything in RAM.** Unless you install it to disk, a reboot or power cut erases your pairing, device inventory and history. There is no installer launcher in the current image.
- The image has only had limited hardware testing and there is no published download; you build it yourself.
- Its kiosk screen shows the address to open, but the Debian-installer-based disk install is not a tested path.

For a permanent appliance, use Step 1 and Step 2 above instead.
