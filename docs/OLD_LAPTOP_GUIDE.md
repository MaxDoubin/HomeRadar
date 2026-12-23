# Repurposing an Old Laptop with Home Radar

An old laptop makes a good always-on Home Radar appliance. This guide uses the
two supported paths: **Debian netinst + the Home Radar installer script**, or
**Debian + Docker**. A live ISO exists, but it is
experimental and is not the recommended route (see the last section).

## What you need

1. **A 64-bit laptop or PC** (x86-64) with at least 2 GB RAM and 8 GB free disk. 32-bit-only machines are not supported: the backend's Python dependencies publish no 32-bit wheels.
2. **A USB flash drive** (4 GB or more). **All data on it will be erased.**
3. **An Ethernet cable** to your router. Wi-Fi can work, but wired is far more reliable for a DNS server.
4. **Another computer** to download Debian and write the USB drive.

Installing Debian **erases the laptop's existing system**. Back up anything you want to keep.

## Step 1: Install Debian

1. Download the Debian 13 "netinst" ISO (amd64) from <https://www.debian.org/distrib/netinst>.
2. Write it to the USB drive with [balenaEtcher](https://etcher.balena.io/) or Rufus.
3. Plug the USB drive into the laptop, connect Ethernet and power, and turn it on while pressing the boot-menu key (commonly F12, F9, F10, Esc or F2; the splash screen usually names it).
4. Choose "Install" (text mode is fine). When asked for a root password, leave it empty: Debian then lets your own user run the `sudo` commands below. When asked for software, untick the desktop environment and tick **SSH server** and **standard system utilities**.
5. When it finishes, remove the USB drive and reboot.

Tip: so the laptop keeps running with the lid shut, put the line `HandleLidSwitch=ignore` in `/etc/systemd/logind.conf` and reboot.

## Step 2: Install Home Radar

Log in on the laptop (or over SSH) and run:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
sudo ./scripts/setup.sh
```

The script installs the dependencies, builds the dashboard, installs the systemd services, starts Home Radar and downloads the block lists. On an old laptop, expect the building part to take a while. If the lists cannot be downloaded at that moment, the script says so and Home Radar tries again later. Building needs Node.js 20 or newer: Debian 13 has it; on Debian 12 the script stops and asks for a current [Node.js](https://nodejs.org/en/download) first.

To upgrade later, run `git pull` and the script again. It backs up the database first and keeps your settings.

**Check the time zone.** Bedtimes follow it, and a fresh server often runs on UTC. Once the dashboard is open, choose yours under **Settings → Household clock**.

### Alternative: Docker

If you prefer containers, install Docker on Debian 13 with `sudo apt-get install -y docker.io docker-cli docker-compose` and follow the Docker section of [INSTALL.md](INSTALL.md), with `sudo` in front of each `docker` command. (Debian 12's own Docker Compose is an older generation; use [Docker's packages](https://docs.docker.com/engine/install/debian/) there.) Set `TZ` as described there.

## Step 3: Open the dashboard

1. On the laptop, find its address: `hostname -I` (for example `192.168.1.50`). Also check your router's device list.
2. From another device on the same network, open `http://<that address>:8000`.
3. The dashboard asks for a pairing code. On the laptop run:
   ```bash
   sudo journalctl -u homeradar --no-pager | grep "PAIRING CODE"
   ```
   Enter the 6-digit code. (A browser on the laptop itself, at `http://127.0.0.1:8000`, skips pairing.)
4. Follow the first-run wizard. To add a phone or another browser later, get a new code under **Settings → Phones & tablets**.

Give the laptop a **fixed address** (a DHCP reservation in your router) so the DNS address never changes. The Protection page shows the hardware address to type in, and warns you if the address changes anyway.

## Step 4: Turn on protection

Do not change router DNS until one test device works.

1. On a phone or PC, set the DNS server to the laptop's address and browse normally. The **Protection** page has the steps for each kind of device.
2. On the same page, click **Test my protection**, and check that this device is counted as protected.
3. When you are happy, set the router's **DNS server** (often under DHCP or LAN) to the laptop's address and leave the second DNS box empty. Write the old value on the rescue card (Protection page) and keep the card on the fridge: it is your way back.

From then on your devices need the laptop to look up websites, so leave it plugged in, awake and connected. If it is off, websites stop opening on every device that uses it. Turn it back on, or [put the old value back](TROUBLESHOOTING.md#the-appliance-died-and-the-household-has-no-dns-rollback).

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
