# Third-party notices

Home Radar's own source code is released under the [MIT License](LICENSE). This file lists
the third-party data and software it uses and where each one comes from. It is a plain
statement of how the project works, not legal advice.

## Block lists (downloaded at runtime, not distributed with Home Radar)

No block list from the publishers below is stored in this repository, in the Docker image,
in the desktop installers or in any release. Each appliance downloads the lists it needs
from the publisher onto the user's own machine and keeps them in its data directory. The
lists remain under their publishers' licences.

| List | Publisher | Used for | Licence stated by the publisher |
|---|---|---|---|
| StevenBlack/hosts (unified list) | <https://github.com/StevenBlack/hosts> | Ads & trackers | MIT |
| StevenBlack/hosts `extensions/porn/clefspeare13` | same repository | Adult content | MIT (repository licence) |
| StevenBlack/hosts `extensions/gambling/sinfonietta` | same repository | Gambling | MIT (repository licence) |
| OISD big | <https://oisd.nl> | Ads & trackers | GPL-3.0 according to the OISD project |
| HaGeZi threat intelligence feeds (medium) | <https://github.com/hagezi/dns-blocklists> | Malware & phishing | GPL-3.0 |
| HaGeZi NSFW | same repository | Adult content | GPL-3.0 |
| HaGeZi gambling (medium) | same repository | Gambling | GPL-3.0 |
| HaGeZi social networks | same repository | Social media | GPL-3.0 |

Notes:

- The category list addresses are in `backend/dns/category_lists.py`. The ads & trackers
  addresses are the default of `HOMERADAR_BLOCKLIST_URLS` in `backend/config.py` and can be
  changed.
- The malware & phishing list is always wanted, and the ads & trackers lists are fetched
  whenever addresses for them are configured. The adult, gambling and social lists are
  downloaded only while that category is switched on for the household or for a device.
- Home Radar reads the lists as data to decide which lookups to refuse. If you build and
  share an image or bundle that includes a downloaded list, that copy is covered by the
  list's licence, and you should read it before distributing.
- The abuse.ch URLhaus host file was used by earlier development builds and has been
  removed, because abuse.ch now requires a personal Auth-Key to download it.

## Data that is part of this repository

- **Built-in category lists** (`backend/dns/category_lists.py`) and the **tracker company
  table** (`backend/insights/trackers.py`): short lists of well-known public domain names,
  written for this project.
- **MAC vendor table** (`backend/discovery/data/oui_vendors.json`, with its text form in
  `backend/discovery/oui_data/`): derived from the IEEE's public OUI registry
  (<https://standards-oui.ieee.org/>). See `backend/discovery/oui_lookup.py` for how it is
  regenerated.
- **CISA sample catalog** (`backend/insights/kev_sample.py`): a short verbatim excerpt of
  CISA's public catalog, used only in demo mode when the real catalog has not been
  downloaded.

## Data fetched at runtime from public sources

- **CISA Known Exploited Vulnerabilities catalog**, published by the U.S. Cybersecurity and
  Infrastructure Security Agency at <https://www.cisa.gov/known-exploited-vulnerabilities-catalog>.
- **AbuseIPDB** reputation data, only when the user supplies their own API key, under
  AbuseIPDB's terms.

## Software dependencies

Python packages (`backend/requirements.txt`), JavaScript packages (`frontend/package.json`,
`desktop/package.json`, `e2e/package.json`) and the mobile build dependencies are installed
from their own registries and keep their own licences. Most are permissively licensed
(MIT, BSD, Apache-2.0). Two to be aware of when redistributing a bundled build such as the
desktop app or the Docker image: **Scapy**, used for ARP discovery and optional passive
traffic observation, declares GPL-2.0-only, and **zeroconf**, used for mDNS, declares
LGPL-2.1-or-later.
