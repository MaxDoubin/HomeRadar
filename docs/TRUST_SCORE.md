# How the trust score is calculated

Every device gets a trust score from 0 to 100, and the household gets one overall score
and a letter grade. This page describes exactly what the code does, so a score is never a
mystery. The sources are `backend/monitor/trust_scoring.py` (the score),
`backend/monitor/habits.py` and `backend/monitor/anomaly_detection.py` (behavior), and
`frontend/src/insights.js` (letter grades).

Scores are recalculated every `HOMERADAR_TRUST_SCORE_INTERVAL` seconds (default 300) and
the reasons are stored with each score, which is what the dashboard's "Why this trust
score" list shows.

## Per-device score

Every device starts at **50**. Each factor below adds or subtracts points, and the total is
clamped to 0-100.

| Factor | Points | When it applies |
|---|---|---|
| recognized manufacturer | +8 | A vendor was identified from the MAC address (not "Unknown" or a randomized private MAC). |
| recognized device type | +7 | The fingerprint produced a device type other than `unknown`. |
| strong fingerprint | +5 | Fingerprint confidence is at least 0.75. |
| household authorized | +15 | A person marked the device as trusted. |
| household blocked | -50 | A person marked the device as blocked. |
| blocked requests | -3 per blocked DNS request, max -25 | Requests Home Radar blocked in the last 24 hours, excluding tracker domains (see below). |
| threat-intel matches | -7 per match, max -35 | DNS lookups in the last 24 hours whose threat level is `warning` or `critical` (for example an AbuseIPDB match), excluding tracker domains. |
| unusually broad domain activity | -10 | More than 150 distinct domains contacted in the last 24 hours. |
| unresolved alerts | -4 per open alert, max -20 | Open `warning` or `critical` alerts for this device. |
| out-of-character activity | -10 | An unresolved habit-model alert exists for this device. |
| clean recent activity | +10 | The device is household-authorized and has no blocked requests, threat matches, open alerts or broad-domain flag, and no open habit alert. |
| network exposure findings | up to -25 | Unresolved findings from the exposure audit: -12 critical, -5 warning, -1 info, each per finding. |

If no factor applies the reason reads "No behavior history yet".

Two design choices worth knowing:

- **Ad and analytics lookups do not hurt the score.** Blocked tracker lookups are a privacy
  matter, shown in the Privacy page, not evidence of compromise. Nearly every phone and TV
  makes them, so counting them would punish healthy homes. Domains that match the curated
  tracker table in `backend/insights/trackers.py` are excluded from the blocked-request
  and threat-match factors.
- **A trusted, quiet device can earn an A.** The best case is 50 + 8 + 7 + 5 + 15 + 10 = 95.

## Household score and letter grade

```
household score = average device trust score - open alert penalty
open alert penalty = min(35, sum of severity weights of all open alerts)
severity weights: info 1, warning 4, critical 10, anything else 2
```

With no devices the household score is 100. The result is clamped to 0-100.

The dashboard turns the score into a letter grade:

| Score | Grade | Score | Grade | Score | Grade |
|---|---|---|---|---|---|
| 97+ | A+ | 87+ | B+ | 77+ | C+ |
| 93+ | A | 83+ | B | 73+ | C |
| 90+ | A- | 80+ | B- | 70+ | C- |

67+ is D+, 63+ D, 60+ D-, and anything lower is F.

## The behavior signals

Two independent detectors feed alerts, and through those alerts the trust score.

### Habit model (Isolation Forest)

`habits.py` learns each device's normal hourly rhythm and flags out-of-character hours.

- The model is an Isolation Forest (Liu, Ting and Zhou, 2008) written in plain Python, so
  the desktop bundle stays small. There is no neural network and no data leaves the
  device.
- Each completed hour of the last 7 days becomes one point. Its features are how far the
  hour's data volume, DNS request count and distinct-domain count sit from that device's
  median at the same time of day, plus the logarithm of the number of never-before-seen
  domains and of blocked requests.
- The forest has 100 trees, each grown on a random subsample of 64 hours. A device needs
  at least 48 hours of history before it is scored; until then it is "still learning".
- The score is between 0 and 1. Near 1 means "very unusual", around 0.5 or below means
  ordinary.
- An hour becomes a warning alert only when the score is at least **0.70** and the hour is
  concretely higher than the device's own history on at least one measured dimension, so
  every alert carries a plain-English reason (for example "made 400 DNS requests at 3 AM,
  about 20x its usual 20").

### Statistical baselines

`anomaly_detection.py` keeps an online mean and variance per device for three hourly
metrics: queries, unique domains and bytes. After at least 5 samples, a value that is above
the mean and at least 3 standard deviations high creates a deduplicated "Unusual ..."
warning alert. This is the older, simpler check and it still runs alongside the habit
model.

## What the score is not

It is an explanation aid, not a verdict. A low score means "look at this device and read
the reasons", never "this device is hacked". Exposure findings come from deliberately
limited port checks on common home-network ports and never claim a specific CVE.
