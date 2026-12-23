# Adding a feature

A new part of Home Radar is a few new files. You do not edit the DNS filter, the clean-up, the
backups or the list of who may do what: your files say what they need, and the program asks
them at the right moment.

This page builds a small one, **dinner time**: the internet of chosen devices rests while the
family eats. `tests/test_adding_a_feature.py` takes the code from this page, runs it, and fails
when the page no longer works.

## 1. The feature file

`backend/features/<name>.py` is found by being there. Everything in it is optional; the full
list is at the top of [`backend/features/__init__.py`](../backend/features/__init__.py).

```python
# backend/features/dinner.py
"""Dinner time: the internet of the chosen devices rests while the family eats."""
from backend.dns import categories
from backend.dns.decision import BLOCK, Decision
from backend.dns.hooks import DnsHooks
from backend.features import Table

SCHEMA = """
CREATE TABLE IF NOT EXISTS dinners (
    device_id INTEGER PRIMARY KEY,
    starts TEXT NOT NULL,
    ends TEXT NOT NULL
);
"""
# What the family decided ("rules"). A device that is forgotten takes its row with it.
TABLES = {"dinners": Table("rules", device="device_id")}

ROUTERS = ["backend.api.dinner_routes"]
ROLES = {"GET /dinners": "viewer", "PUT /dinners/{device_id}": "parent"}


def _load(conn):
    """Read with the other rules, at most every two seconds; never during a lookup."""
    rows = conn.execute("SELECT device_id, starts, ends FROM dinners")
    return {row["device_id"]: (row["starts"], row["ends"]) for row in rows}


def _rests(ctx):
    """None means: nothing to say, ask the next rule."""
    dinners = ctx.extras.get("dinner", {})
    starts, ends = dinners.get((ctx.device or {}).get("id"), ("", ""))
    if not starts <= ctx.now.strftime("%H:%M") < ends:
        return None
    return Decision(BLOCK, categories.POLICY, "dinner time", "dinner", code="dinner", vars={"ends": ends})


DNS = DnsHooks(load=_load, quiet_time=_rests)
```

Three things to know about functions like `_rests`:

- They run for every website a device looks up. Compare what `load` prepared, and touch no
  database, file or network. `scripts/loadtest/bench_decide.py` shows what a change costs.
- They cannot get past what comes earlier: help that is always reachable stays open, and a
  website on the danger list stays closed. A phone may go on testing the Wi-Fi.
- One that fails is noted in the log once and passed over. The internet keeps working.
- A website you open with one of them also stays open when it leads to another address, as most
  do. Only the danger list still counts there.

The places are `before_pause`, `quiet_time` and `before_lists`, in the order of
[`decide()`](../backend/dns/decision.py), and `skip_match`, which can open a listed website.

## 2. Its addresses

```python
# backend/api/dinner_routes.py
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.api.deps import RowId, require_token
from backend.db import get_conn

router = APIRouter()
_CLOCK = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"


class Dinner(BaseModel):
    starts: str = Field(pattern=_CLOCK)
    ends: str = Field(pattern=_CLOCK)


@router.get("/dinners", summary="When dinner is, for each device that rests")
def dinners():
    with get_conn() as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM dinners ORDER BY device_id")]


@router.put("/dinners/{device_id}", summary="Let a device rest during dinner",
            dependencies=[Depends(require_token)])
def set_dinner(device_id: RowId, body: Dinner):
    with get_conn() as conn:
        if conn.execute("SELECT 1 FROM devices WHERE id = ?", (device_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Device not found")
        conn.execute("INSERT OR REPLACE INTO dinners VALUES (?, ?, ?)", (device_id, body.starts, body.ends))
        conn.commit()
    return {"device_id": device_id, "starts": body.starts, "ends": body.ends}
```

`ROLES` says who may use each address:

| Role | Who |
| --- | --- |
| `parent` | changes something: the key, from anywhere |
| `viewer` | reads: the key, or this computer itself |
| `home` | a device at home without a key, a limited number of times |
| `public` | anyone who reaches Home Radar. Only for what a stranger may see |

An address you forget to list is not open: it needs the key, and
`tests/test_trust_boundary_review.py` fails until you decide. After a write the filter reads
the rules again, so the change counts within a second. A WebSocket needs a role too, as
`"WEBSOCKET /path"`.

## 3. Its words

The backend sends codes and facts, and the page has the words, in English and in Spanish. This
one stands in "Show how this was decided" on the Protection page:

```js
// frontend/src/decisionSteps/dinner.js
import { atTime } from "../lib/bedtime";
import { clockTime } from "../lib/clock";
import { t } from "../lib/i18n";

export default ({ outcome, vars }) => ({
  question: t("Is it dinner time?"),
  answer: outcome === "decided" ? t("Yes, until {time}, so it stops here", { time: atTime(clockTime(vars.ends)) }) : "",
});
```

The Spanish goes into a file of its own, `frontend/src/i18n/es/<name>.js`. If the backend does
write a sentence for a family, `SENTENCES = SentenceNotes(...)` in the feature file helps
`scripts/gen_backend_sentences.py` to find it.

## 4. Its test

```python
# tests/test_dinner.py
from tests.helpers_features import NOON, check_matches_proxy, make_home


def test_the_tablet_rests_during_dinner_and_the_phone_does_not(conn):
    home = make_home(conn)
    conn.execute("INSERT INTO dinners VALUES (?, '18:00', '19:00')", (home.devices["tablet"],))
    dinner = NOON.replace(hour=18, minute=30)

    said = check_matches_proxy(conn, home.devices["tablet"], "games.example", now=dinner)
    assert said["blocked"] and said["steps"][-1]["stage"] == "dinner"
    assert not check_matches_proxy(conn, home.devices["phone"], "games.example", now=dinner)["blocked"]
    assert not check_matches_proxy(conn, home.devices["tablet"], "988lifeline.org", now=dinner)["blocked"]
```

[`tests/helpers_features.py`](../tests/helpers_features.py) has a household with a kid, a teen
and their bedtimes, and `check_matches_proxy`, which asks the page and the real filter the same
question and fails when they disagree. `plant(monkeypatch, conn, "name", DNS=..., TABLES=...)`
puts a feature there for one test only.

## What else a file can say

- `COLUMNS` and `on_upgrade(conn, added)`: a new column in a table that exists, and what to do
  with it in a household that has been running for years. It succeeds once: if it fails or the
  power goes, what it wrote is taken back and the next start calls it again. So it never commits.
- `JOBS = [Job("name", every=3600, run=function)]`: work in the background, with a database
  connection of its own ([`backend/jobs.py`](../backend/jobs.py)). `enabled=demo_only` and
  `enabled=real_home_only` keep the simulated household and real ones apart.
- `person_extras`, `live`, `alert_actions`, `rule_facts`: facts for a person's card, the
  dashboard, an alert, or the list of rules somebody lives with. Only values that JSON knows: a
  date is text. An answer of another shape is passed over like one that failed.
- `log_row(conn, row)`: what is stored about an ordinary lookup. It may take facts out or keep
  nothing. If it fails, only a row without the website's name is stored. It is not asked about
  dangerous websites: those are always kept by name, so that the family can see them.
- `connections(conn)`: every connection to the outside must be in the list a family can read, with
  `id name purpose data_sent` and `enabled` or `state`, as in [`backend/privacy.py`](../backend/privacy.py).
- `seed_demo(conn, home)`: rows for the simulated household of the public demo.

A table must say what it is, or a test fails: `home`, `rules`, `history`, `cache`, or `keys`,
which are never in a backup, an export or an answer.

## Before you send it

Run `python scripts/gen_api_docs.py` and `python scripts/gen_backend_sentences.py`, then the
checks in [CONTRIBUTING.md](CONTRIBUTING.md). A feature file is part of the program: nothing is
ever loaded from the data folder.
