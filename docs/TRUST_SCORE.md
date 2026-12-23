# How the scores are calculated

Every device gets a health score from 0 to 100 (stored as its "trust score"), and the
household gets one grade. This page describes exactly what the code does, so a score is
never a mystery. The sources are `backend/monitor/trust_scoring.py` (device score),
`backend/monitor/household_grade.py` (household grade), `backend/monitor/habits.py` and
`backend/monitor/anomaly_detection.py` (behavior).

Scores are recalculated every `HOMERADAR_TRUST_SCORE_INTERVAL` seconds (default 300), and
once at startup for any device that has none. The full breakdown is stored with each
score, which is what the dashboard's "Why this trust score" list shows, so the explanation
and the number always come from the same calculation.

## Per-device score

Every device starts at **100**. Points come off only for evidenced, fixable problems, and
the total is clamped to 0-100.

| Deduction | Points | When it applies |
|---|---|---|
| Blocked from known malware sites | -3 per blocked lookup, max -25 | Lookups in the last 24 hours that were blocked with category `threat`. |
| Contacted flagged sites | -7 per lookup, max -35 | Lookups in the last 24 hours that were allowed but carry threat level `warning` or `critical` (for example an AbuseIPDB match), for domains classed as threats. |
| Unusually broad network activity | -10 | More than 150 distinct domains contacted in the last 24 hours. |
| Open security alerts | -10 per alert, max -30 | Unresolved `warning` or `critical` alerts for this device, not counting "New device connected", simulated demo alerts, or habit alerts (next row). |
| Out-of-character activity | -10 | An unresolved habit-model alert exists for this device. |
| Network exposure | -12 per critical finding, -5 per warning, max -25 | Unresolved findings from the exposure audit. |

Design choices worth knowing:

- **Only threat blocks count.** Ad and tracker blocks, bedtime and pause blocks, sites the
  household blocked itself, quarantine and bypass blocks are not evidence of compromise.
  They never lower a score and are not counted as "broad activity".
- **Status is separate from the number.** A device is `trusted`, `blocked`,
  `needs_attention` (an open real alert or a critical finding) or `unreviewed`. Trusting a
  device does not add points, and an unreviewed device does not lose any; the dashboard
  asks you to review it instead.
- **Identification is separate too.** Whether Home Radar recognised the maker and type is
  reported alongside the score and does not change it.

## Household grade

The household grade is a 0-100 score built from six components. Each reports its points,
its maximum, a status and a plain-English reason, and the points add up to the score.

| Component | Max | How it is worked out |
|---|---|---|
| Devices reviewed | 30 | 30 x (1 - devices waiting for review / devices). Trusted and blocked devices both count as reviewed. A reviewed device that needs attention costs 2 more (at most 6), unless its alert or finding is already counted below. No devices: full points. |
| Threat alerts | 25 | Open critical alerts cost 12 each. Open warning alerts cost 3 each, capped at 10 in total, so a flood of warnings cannot outweigh one real threat. |
| Exposure findings | 15 | Open critical findings cost 6 each; warnings 2 each, capped at 8 in total. Info findings are free. |
| Vulnerabilities | 10 | 3 off per device whose maker has actively exploited vulnerabilities in the CISA catalog (never for the demo sample catalog, an empty catalog, or chip makers). A real catalog older than 30 days costs 2. |
| DNS filtering | 12 | From the protection status: `protected` 12, `partial` 8, enabled but nothing protected 4, off 0. |
| Block lists | 8 | 4 when a list is loaded, plus 4 when it was updated successfully in the last 14 days. |

Never counted as threat alerts: info alerts, simulated demo alerts, "New device connected"
alerts (scored under devices reviewed), and blocked-DNS alerts for ad or tracker domains.
Blocked devices never cost points: their alerts, findings and vulnerability matches are
ignored, so blocking an intruder can only raise the grade. Device health scores are not
averaged into the grade.

**Actions.** The grade comes with a ranked list of actions, each with the exact points it
would gain, so applying all of them reaches 100. `GET /scores/household` returns the
components, the deductions and the actions.

**Letter.** The API reports `state` and `letter`. While no device has been reviewed and
there are no open threat alerts or findings, the state is `getting_started` and there is
no letter. Otherwise the letter is A+ (97 and up), A (90), B (80), C (70), D (60) or F.

The dashboard, the wall display and the phone apps show that letter as it is. (A finer
scale with plus and minus steps in `frontend/src/insights.js` is only used when an older
appliance sends a score without a letter.)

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

`anomaly_detection.py` is the older, simpler check that still runs alongside the habit
model. It keeps an online mean and variance per device for three numbers of each completed
hour: lookups, different websites and bytes. After 48 hourly samples (two days), an hour
becomes a warning alert only when all of these are true: it is at least 3 standard
deviations above the device's usual level, at least 5 times that level, and higher by an
amount worth mentioning (20 lookups, 10 websites or 5 MB). The alerts are titled "Busier
than usual online", "Contacting more websites than usual" and "Sending more data than
usual". An hour that was flagged is not learned as normal.

## What the score is not

It is an explanation aid, not a verdict. A low score means "look at this device and read
the reasons", never "this device is hacked". Exposure findings come from deliberately
limited port checks on common home-network ports and never claim a specific CVE.
