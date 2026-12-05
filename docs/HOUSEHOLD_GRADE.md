# Household grade

`GET /scores/household` (code: `backend/monitor/household_grade.py`) returns a 0-100
score built from six components. Every component reports `points`, `max_points`,
`status` and a plain-English `reason`; the points always add up to `score`.
`/status` and `/dashboard` carry a short `security_grade` (state, letter, score,
headline). The legacy `score`, `device_average` and `alert_penalty` fields remain
on `household_score()`.

| Component | Max | Formula |
|---|---|---|
| Devices reviewed | 30 | `30 * reviewed / devices` (authorized and blocked both count as reviewed; no devices = 30). A reviewed device whose `trust.status` is `needs_attention` and has no counted alert or finding costs 2 more (cap 6). |
| Open threat alerts | 25 | `25 - penalty`; critical alert 12 each, warning alert 3 each (warnings capped at 10 in total). |
| Exposure findings | 15 | `15 - penalty`; critical 6 each, warning 2 each (warnings capped at 8). Info is free. |
| Known exploited vulnerabilities | 10 | `10 - 3` per device whose maker is in the real CISA catalog, minus 2 if the catalog is over 30 days old. Missing, sample or chip-maker data is "unknown" and free. |
| DNS filtering | 12 | 12 when enabled and answering, 4 when enabled but silent, 0 when off. Answering means a query was logged in the last 15 minutes, or the proxy started without failure and logged one in the last 24 hours. |
| Blocklists | 8 | 4 when a blocklist is loaded, plus 4 when updated successfully within 14 days. |

## What is never counted

- Info alerts, simulated/demo alerts (text contains "Simulated") and "New device connected" alerts (scored under devices reviewed).
- "Blocked DNS request" alerts unless the blocked domain was a real threat: its logged `traffic_logs.block_category` is `threat`, or, with no log row, it is not on the tracker table. Ad and tracker blocks never lower the grade, and block counts are never read.
- Anything about a blocked device (alerts, findings, vulnerability matches), so blocking an intruder never lowers the grade.
- The `pending-authorization` and `unknown-device` findings (scored under devices reviewed).

## State and letter

`getting_started` (letter null, headline "Getting started: review your devices") while no device has been reviewed and there are no open threat alerts or findings. Otherwise `graded`: A+ 97+, A 90+, B 80+, C 70+, D 60+, else F.

## Actions

`actions` lists ranked improvements with `points_gain` and `target {screen, device_id}`
(screen is one of devices, alerts, findings, vulnerabilities, dns, blocklists, settings;
`device_id` is null unless the action concerns one device). Gains are exact differences
of the formulas above, so applying every action reaches 100. At most 8 are returned;
when more apply, the smallest are merged into a final "more improvements" entry.
