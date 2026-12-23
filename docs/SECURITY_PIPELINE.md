# Security pipeline

## DNS firewall

`backend/dns/proxy.py` is a concurrent UDP and TCP DNS proxy. For each request it:

1. drops packets from outside the home network and clients that ask too fast, then parses
   the DNS question;
2. finds the device by its address, together with its rules, the household's settings and
   its list choices (kept in memory for a few seconds);
3. asks `decide()` in `backend/dns/decision.py`, the one ordered decision for every lookup:
   blocked or waiting device, help that is always reachable, pause, allowed sites, the
   device's blocked sites, bedtime, ways around the filter, block lists by category,
   SafeSearch, otherwise allow. The exact order is in [ARCHITECTURE.md](ARCHITECTURE.md#dns-backenddns);
4. answers a blocked name with `NXDOMAIN`, a SafeSearch name with the provider's own safe
   address, and anything else from the household's own records, the cache or the upstream
   servers;
5. checks the names that answer points at (CNAME and alias records) through the same
   `decide()`, so a tracker or malware host hiding behind a harmless name is blocked too. A
   site the family allowed keeps working unless it points at a dangerous name;
6. sends the reply: the question copied exactly as asked, at most 1232 bytes over UDP
   (longer answers move to TCP);
7. hands domain, type, sizes, result, device, category and reason to a background writer
   for SQLite, so logging never delays an answer.

Remote block lists are normalized into a deterministic local file and replaced atomically.
StevenBlack and OISD are the defaults for ads and trackers and can be replaced with
`HOMERADAR_BLOCKLIST_URLS`; malware and phishing, adult, gambling and social media have their
own lists (`backend/dns/category_lists.py`). A missing list is downloaded shortly after the
start. After that lists are refreshed by the appliance itself
(`HOMERADAR_BLOCKLIST_AUTO_UPDATE`), by a systemd timer on native installs, or with the
**Update now** button in Settings. The previous list stays in use if a download fails.

Allowed answers use a bounded TTL-aware memory cache. Simultaneous identical misses are
coalesced into one upstream request, and multiple resolver IPs fail over in observed
health and latency order. Cache and resolver behavior is visible through `/dns/stats`.

## Threat intelligence

Public destination IPs can be checked against AbuseIPDB when an API key is configured.
Results are cached with an expiry to protect the free-tier rate limit. Private,
link-local, multicast, loopback, and reserved addresses never leave the appliance.

The CISA Known Exploited Vulnerabilities catalog is stored separately and searchable.
CISA KEV is a software-vulnerability catalog, not a bad-IP feed; Home Radar does not
mislabel it as network reputation. `backend/insights/vulnerabilities.py` compares the maker
and kind of each device with it and says "products from this maker have been attacked, keep
it updated". It never says that a device is vulnerable, because Home Radar cannot see which
firmware version a device runs.

## Traffic observation

DNS logging is the reliable household visibility path. An optional Scapy observer also
aggregates public IPv4 flows by source/destination before reputation analysis. On switched
networks it can only observe traffic visible to the appliance interface unless switch
port mirroring is enabled.

## Explainable trust

Every device starts at 100 and loses points only for evidence: lookups blocked as
malware or phishing, threat-intelligence matches, unusually broad activity, open security
alerts, out-of-character activity, and exposure findings. Ad and tracker blocks, bedtimes,
pauses and the household's own blocks never lower a score. Whether a device is trusted, and
how well it was identified, are reported separately and do not change the number. Scores
are clamped to 0-100; changes and reasons are stored in `trust_scores`, and the full
breakdown is stored with the device so the explanation always matches the number. The
factor table is in [TRUST_SCORE.md](TRUST_SCORE.md).

Two behavior detectors run alongside each other:

- **Habit model (Isolation Forest).** `backend/monitor/habits.py` implements an Isolation
  Forest in plain Python (100 trees, 64-hour subsamples). Each completed hour of the last
  seven days is one point, described relative to that device's own median at the same time
  of day: data volume, DNS requests, distinct domains, plus never-seen and blocked domains.
  It learns without labels and needs 48 hours of history before it scores a device. An hour
  becomes an alert only when its score is at least 0.70 *and* it is concretely higher than
  the device's own history on a measured dimension, so every alert comes with a
  plain-English reason a family can check.
- **Statistical baseline.** An online mean/variance baseline tracks lookups, different
  websites and observed bytes per completed hour. After 48 hours of samples, an hour that is
  at least three standard deviations above the device's own level, at least five times that
  level, and higher by a worthwhile amount creates one deduplicated alert.

The Isolation Forest is a model, but a small, local, explainable one: it uses only
metadata already stored on the appliance, nothing is sent anywhere, and alerts are
gated by human-readable reasons rather than a bare score. See
[TRUST_SCORE.md](TRUST_SCORE.md) for how these signals feed the score.

The household grade is built from six components that add up to 100 (devices reviewed,
threat alerts, exposure findings, vulnerabilities, DNS filtering, block lists) and comes
with ranked actions; device scores are not averaged into it. Dashboard and weekly-digest
values come from the same calculation.

## Operational resilience

An hourly maintenance worker prunes expired threat cache, old traffic metadata, and old
resolved alerts. It uses SQLite's online backup API to create a daily copy, runs
`PRAGMA quick_check` against the copy, and only then exposes it for download. Backup
filenames are validated before file access.

The health endpoint checks the live database, data-volume free space, DNS settings,
blocklist presence/freshness, latest discovery timestamp, and backup count. The dashboard
surfaces degraded conditions without exposing credentials.

## Device policy and exposure review

Each inventoried device can pause internet access, define a recurring quiet-hour window,
and add exact or parent-domain rules. Policy is enforced only for DNS handled by Home
Radar; an allow rule does not unblock a site on the malware and phishing list unless the
household confirmed it despite the warning. A short built-in list of crisis lines and Wi-Fi
calling names is always allowed and never recorded ([SECURITY.md](../SECURITY.md)).

The exposure audit reuses ports already observed by fingerprinting. It reports concrete
evidence such as an accepting Telnet, SMB, RTSP, FTP, HTTP, or Remote Desktop port and
gives a hardening recommendation. It never attempts a password, exploit, or destructive
probe and never claims that an open port proves a CVE. Current findings contribute an
explainable penalty to the device trust score.
