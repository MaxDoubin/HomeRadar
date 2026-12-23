# See Home Radar in five minutes

[En español](es/RECORRIDO_RAPIDO.md)

For judges, teachers and reviewers. You need a computer, not a network to test on.

## Start it

You need Python 3.11 or newer and, the first time, [Node.js](https://nodejs.org/en/download)
20 or newer to build the dashboard.

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar
python3 scripts/demo.py
```

(On Windows: `python scripts/demo.py`.) The first start installs what it needs inside the
project folder and can take a few minutes; start it before your audience arrives. After that
it takes seconds. Your browser opens on a pretend household of five devices.

This is the real program, not a mock-up. The household in it is simulated, and a line above
every page says so. Only this computer can open the page. Your own network is left alone: no
scan, no question to your router. From the internet the demo fetches the public block lists and
the US government's list of known security flaws, and checks that the connection works.
**Ctrl+C** in the terminal deletes everything it stored.

You can start it long before you present. The pretend family keeps using the internet while it
runs, so an hour later the numbers are still from today.

![Home page of the demo household: grade A with a score of 94 of 100, 4 of 5 devices protected, 3 threats stopped today, and a list of steps that would raise the grade.](images/home-en-light.webp)

## Five minutes of clicking

| | Do this | What it proves |
|---|---|---|
| **1** | Stay on **Home**. Scroll to the grade if it is not at the top. Read it and "How to raise your grade". | A family gets one letter and the exact steps, with points, that would improve it. |
| **2** | Open **Devices**, then **Kids' tablet**. Read "Why this trust score". | Every score starts at 100 and every lost point has a reason and a next step. [The rules are written down](TRUST_SCORE.md). |
| **3** | Open **Protection**. Under "Check a website" try `doubleclick.net`, then `wikipedia.org`. | One is blocked and one is not, with the reason in plain words. The answer comes from the same code that decides about real lookups. |
| **4** | Open **Family**. On Leo's card choose **Pause internet**, then **1 hour**. Go back to **Protection**, choose "Kids' tablet" under "Check for", and check `khanacademy.org`. | A rule for a person reaches all of that person's devices at once. |
| **5** | Stay on **Protection**. Under "What to block" switch on **Social media**. On the same page click **Test my protection**. | The test is real: Home Radar asks its own DNS server for a normal website and for one on a downloaded block list, and checks both answers. |
| **6** | Open **Settings**, then **Presentation mode**, and click **Play demo story**. Watch the Live map, then open **Alerts**. | An unknown device joins, tries to open a dangerous website, then a Wi-Fi attack starts. The attack is made up and labeled *Simulated*. The alerts, scores and explanations are produced by the normal code. |
| **7** | Open **Protection**, then the tab **Privacy**. Look at "Who's tracking you?", then "Outside connections". | Which companies the devices talk to, and every outside service Home Radar itself uses, with how to turn it off. |
| **8** | At the bottom of the side menu choose **Dark**, then **Español**. Make the window as narrow as a phone. | Menus, buttons and explanations are translated and work on a phone. Names a family types stay as typed. |

If step 5 says that no block list is loaded yet, wait half a minute and test again: the demo
downloads the public lists when it starts. Without internet that step cannot pass, and the
page says so.

![The live map during the demo story: a map of the home with a new, unknown device marked "Needs review", and next to it what Home Radar found out about it. A label says the events are simulated.](images/live-en-light.webp)

**For a class that knows a terminal:** while the demo runs, ask its DNS server directly, as a
phone would. The first name does not exist, says Home Radar; the second gets its address.
(`dig` is in the `dnsutils` package. If the port is taken, the demo picks another one; the
Protection page shows it.)

```bash
dig -p 5354 @127.0.0.1 doubleclick.net
dig -p 5354 @127.0.0.1 wikipedia.org
```

## Other ways to open it

- **Docker.** One command, but a visitor can only look: pausing, switching and the self-test
  are turned off, and there is no DNS server, so steps 3 to 5 do not apply.

  ```bash
  docker run --rm -p 127.0.0.1:8000:8000 \
    -e HOMERADAR_DEMO_MODE=true \
    -e HOMERADAR_DEMO_SEED=true \
    -e HOMERADAR_DNS_ENABLED=false \
    ghcr.io/maxdoubin/homeradar:latest
  ```

  The published image has the pretend household from version 2.0 on. Until 2.0 is released,
  build the image from this folder first (`docker build -t homeradar -f docker/Dockerfile .`)
  and put `homeradar` in place of the last line.

  Then open <http://127.0.0.1:8000>.
- **A public link.** [`render.yaml`](../render.yaml) puts the same look-only demo on Render's
  free tier under your own account. It sleeps when nobody uses it, so open it a minute before
  you present.
- **Your own home.** The desktop apps on the
  [download page](https://github.com/MaxDoubin/HomeRadar/releases/tag/latest) look at your
  real network and have no pretend household. They are not signed; the
  [README](../README.md#first-launch-notes) says what your computer will ask.

## What is real and what is simulated

| Real, the same code as in a home | Simulated, only in the demo |
|---|---|
| The dashboard, scores, grade, alerts and their explanations | The five devices, the three people and a day of their website lookups |
| The DNS server, block lists, "Check a website" and "Test my protection" | The attacks. Nobody is attacking, and no attack traffic is sent |
| Family rules, pauses, bedtimes, privacy page, history, export and deletion | One internet outage and the internet-health history |
| The outside connections: public block lists are really downloaded, and the internet check asks the real internet | A short excerpt of the government's vulnerability catalog, until the real one is downloaded |

Demo mode lets visitors in without a pairing code. It is off by default and must never be
used in a real home.

## What this does not show

Honest limits, so nobody has to find them out by asking:

- A demo cannot show device discovery, because it leaves your network alone. The code is in
  `backend/discovery/`, and [Device fingerprinting](DEVICE_FINGERPRINTING.md) explains it.
- Blocking works for devices that use Home Radar to look up websites. A phone on mobile data
  or a VPN is outside its reach.
- What has been tested, and what has not (a week in a real home, for example), is in
  [the results summary](overhaul/RESULTS.md) and in the README's
  [project status](../README.md#project-status).

## Look inside

- [Code tour](CODE_TOUR.md): ten stops through the code, each with a small exercise.
- [Architecture](ARCHITECTURE.md) and [Security policy](../SECURITY.md).
- Run the tests yourself:

  ```bash
  python3 -m venv .venv
  .venv/bin/pip install -r backend/requirements-dev.txt
  .venv/bin/python -m pytest tests/
  cd frontend && npm ci && npm test
  ```

  Every change also runs them on GitHub; the badge at the top of the [README](../README.md)
  links to the results.
