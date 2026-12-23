"""Does this person have internet right now, until when, and what comes after it?

Never guessed from what is stored: ``decide()``, the code that answers every lookup, is asked
about a website nobody has a rule for, on each of the person's devices. So what a page says
and what the devices get cannot differ.

``{"code", "vars", "until", "then"}`` with one of these codes:

* ``open``, ``paused``, ``bedtime`` {start, end}, ``waiting`` (for approval), ``blocked`` (by the
  household), or the code of a feature's own decision (``dinner``);
* ``mixed`` {on, off}: some devices have internet and some do not, and how many;
* ``no_devices``; ``filter_off``: Home Radar is not answering lookups, so no rule holds.

``until`` is the moment this ends, ISO text in UTC, or None when nothing is planned. ``then`` is
the code after it: a pause that ends in the middle of the night is followed by a bedtime.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone

from backend import config, protection
from backend.dns.context import decide_or_allow, lookup_context
from backend.dns.policy import household_now, next_window_change, parse_instant
from backend.dns.snapshot import Snapshot, read_snapshot

NEUTRAL = "no-rule-for-this-name.invalid"  # on no list and in nobody's rules
# Reasons to close the internet as a whole. A block of the website itself would not be one.
_ABOUT_A_WEBSITE = frozenset({"list", "own_block", "private_dns"})


def _state(code: str, facts: dict | None = None, until: str | None = None, then: str | None = None) -> dict:
    return {"code": code, "vars": facts or {}, "until": until, "then": then}


def _one_device(snapshot: Snapshot, device: dict, now: datetime) -> tuple[str, dict, datetime | None]:
    """(code, facts, when it ends) for one device."""
    ctx = lookup_context(snapshot, device, NEUTRAL, "A", [], now=now)
    decision = decide_or_allow(ctx)
    if not decision.blocked or decision.code in _ABOUT_A_WEBSITE:
        return "open", {}, next_window_change(ctx.policy, now)
    code, facts = decision.code or "blocked", dict(decision.vars)
    if code == "bedtime":
        return code, facts, next_window_change(ctx.policy, now)
    return code, facts, parse_instant(facts.pop("until", None))


def _together(snapshot: Snapshot, devices: list[dict], now: datetime) -> tuple[str, dict, list[datetime]]:
    found = [_one_device(snapshot, device, now) for device in devices]
    changes = sorted({end for _, _, end in found if end is not None and end > now})
    codes = [code for code, _, _ in found]
    on = codes.count("open")
    if 0 < on < len(found):
        return "mixed", {"on": on, "off": len(found) - on}, changes
    # All alike, or all without internet for different reasons: then the most common one,
    # and rather one that ends (a bedtime) than one that does not (a blocked old tablet).
    code, facts, _ = max(found, key=lambda one: (codes.count(one[0]), one[2] is not None))
    return code, facts, changes


def _of(snapshot: Snapshot, devices: list[dict], now: datetime) -> dict:
    code, facts, changes = _together(snapshot, devices, now)
    # One device may change alone, and the person's state only later: look at a few moments.
    for _ in range(4):
        if not changes:
            break
        moment = changes[0]
        then, then_facts, later = _together(snapshot, devices, moment)
        if (then, then_facts) != (code, facts):
            return _state(code, facts, moment.astimezone(timezone.utc).isoformat(), then)
        changes = sorted({change for change in (*changes[1:], *later) if change > moment})
    return _state(code, facts)


def internet_states(conn, proxy, person_ids: Iterable[int], now: datetime | None = None) -> dict[int, dict]:
    """``internet_state`` of several people, with one look at the household."""
    snapshot = read_snapshot(conn)
    now = now or household_now(snapshot.settings.get("household_timezone"))
    # The public demo has no filter of its own; its pages show the simulated household's rules.
    working = config.DEMO_MODE_ENABLED or protection.is_blocking(proxy)
    states = {}
    for person_id in person_ids:
        devices = [device for device in snapshot.devices if device.get("person_id") == person_id]
        if not devices:
            states[person_id] = _state("no_devices")
        elif not working:
            states[person_id] = _state("filter_off")
        else:
            states[person_id] = _of(snapshot, devices, now)
    return states


def internet_state(conn, proxy, person_id: int, now: datetime | None = None) -> dict:
    return internet_states(conn, proxy, [person_id], now)[person_id]
