"""Protection controls: "why was this blocked?" and the household/device allowlists."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend import category_choices, protection, services
from backend.activity import record_event
from backend.api.category_routes import list_state
from backend.api.deps import RowId, require_token
from backend.db import get_conn, models
from backend.dns import allowlist, categories, category_lists, connection_test, essential
from backend.dns.blocklists import normalize_domain
from backend.dns.decision import (
    ALLOW, DECIDED, PASSED, REASON_PAUSED, REASON_QUARANTINE, REWRITE, SKIPPED, QueryContext, add_step, decide,
)
from backend.dns.policy import active_span, household_now, parse_instant
from backend.dns.proxy import alias_decision, decide_or_allow, lookup_context, read_snapshot
from backend.insights.naming import identity_fields

router = APIRouter(tags=["DNS protection"])

_BAD_DOMAIN = "That doesn't look like a website address. Try something like example.com."


def _block_sources() -> list:
    return services.block_sources()


def _get_device(conn, device_id: int | None) -> dict | None:
    device = models.get_device(conn, device_id) if device_id is not None else None
    if device_id is not None and device is None:
        raise HTTPException(status_code=404, detail="That device wasn't found.")
    return device


def _whose_choice(category: str | None, device: dict | None) -> dict | None:
    """Who decided that this kind of website is blocked: the home, a person or the device."""
    if category not in category_lists.INFO:
        return None  # a bedtime, a pause, a custom rule: not a kind of website
    with get_conn() as conn:
        return category_choices.decided_by(conn, category, device)


def _exempt_from(ctx: QueryContext) -> dict | None:
    """The home or the device's owner blocks this kind of website, but not on this device.

    ``decided_by`` is whose choice lets it through and ``blocked_for`` is who it is blocked
    for otherwise.
    """
    if ctx.device is None or "off" not in ctx.category_modes.values():
        return None
    with get_conn() as conn:
        own = category_choices.own_modes(conn, ctx.device["id"])
        owner = ctx.device.get("person_id")
        theirs = category_choices.person_modes(conn, owner) if owner is not None else {}
        person = conn.execute("SELECT name FROM people WHERE id = ?", (owner,)).fetchone()
    # First without the device's own choices: is this blocked for its owner?
    ctx = replace(ctx, trace=None)
    for_owner = decide(replace(ctx, category_modes=theirs))
    category = for_owner.category or ""
    if for_owner.blocked and theirs.get(category) == "on" and own.get(category) == "off":
        return {
            "category": category, "decided_by": _whose_choice(category, ctx.device),
            "blocked_for": {
                "scope": category_choices.PERSON, "person_id": owner,
                "person_name": person["name"] if person else None,
            },
        }
    at_home = decide(replace(ctx, category_modes={}))
    if not at_home.blocked or ctx.category_modes.get(at_home.category or "") != "off":
        return None
    return {
        "category": at_home.category, "decided_by": _whose_choice(at_home.category, ctx.device),
        "blocked_for": {
            "scope": category_choices.HOME, "person_id": None, "person_name": None,
        },
    }


def _scope_words(scope: str, device: dict | None) -> str:
    if scope != "device":
        return "for the whole household"
    return f"on {(device or {}).get('display_name') or 'one device'}"


def _record_allowlist_change(detail: str, clean: str, scope: str, device_id: int | None) -> None:
    with get_conn() as conn:
        record_event(
            conn, "protection_changed", detail, device_id=device_id if scope == "device" else None,
            meta={"setting": "dns_allowlist", "domain": clean, "scope": scope},
        )


def _evict(domain: str) -> None:
    proxy = services.dns_proxy
    if proxy is not None:
        proxy.cache.evict_domain(domain)


_HELD_EXPLANATIONS = {
    "paused": "This device is paused, so allowing a website won't help until that changes.",
    "waiting": "This device is waiting for your approval, so allowing a website won't help until that changes.",
    "blocked": "This device is blocked by your household, so allowing a website won't help until that changes.",
}
_LEADS_TO_DANGER = "This website sends visitors on to an address on the dangerous list, so allowing it won't help."


_BEDTIME = "device schedule"  # Decision.source of a bedtime


def _is_held(decision) -> bool:
    """Blocked because of the device itself (paused, blocked, waiting), not the website."""
    return decision.blocked and (
        decision.category == categories.QUARANTINE
        or decision.reason in (REASON_PAUSED, REASON_QUARANTINE)
    )


@router.get("/dns/check", summary="Check whether a domain would be blocked and why")
def check_domain(
    domain: str = Query(...),
    device_id: RowId | None = None,
    trace: Annotated[bool, Query(description="1: also list every step of the decision, in order")] = False,
    at: Annotated[str | None, Query(
        pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$",
        description='The next time it is that late ("22:00", household time); every step goes by it',
    )] = None,
):
    clean = normalize_domain(domain)
    if not clean:
        raise HTTPException(status_code=400, detail=_BAD_DOMAIN)
    with get_conn() as conn:
        device = _get_device(conn, device_id)
        household = read_snapshot(conn)
    # The same context, the same decision and the same look at redirects as a real lookup
    # from this device gets (backend/dns/proxy.py), so the answer here can be trusted.
    proxy = services.dns_proxy
    sources = _block_sources()
    moment, day = _next_time(at, household.settings.get("household_timezone")) if at else (None, None)
    steps: list[dict] = []
    targets: tuple[str, ...] | None = None  # looked up once, and only when a site is allowed

    def judge(who: dict | None, collect: list[dict] | None = None):
        nonlocal targets
        ctx = lookup_context(household, who, clean, "A", sources, now=moment, trace=collect)
        decision = decide_or_allow(ctx)
        if proxy is None or decision.action != ALLOW or (
            clean in household.custom and essential.match(clean) is None  # help never follows a custom record
        ):
            return ctx, decision, None
        if targets is None:
            targets = proxy.redirect_targets(clean)
        return (ctx, *(alias_decision(ctx, decision, targets) or (decision, None)))

    def exceptions(blocked_at_home: bool) -> tuple[list[dict], list[dict]]:
        """The devices the answer for the home does not hold for: (blocked on, open on)."""
        blocked_on, open_on = [], []
        for other in household.devices:
            verdict = judge(other)[1]
            if verdict.blocked == blocked_at_home:
                continue
            # The naming fields let the page say a name we made up in the reader's language.
            named = identity_fields(other)
            entry = {**named, "device_id": other["id"], "name": named["display_name"]}
            if blocked_at_home:
                open_on.append(entry)
            else:
                # A pause, a block, a wait or a bedtime: not about this website at all.
                closed = _is_held(verdict) or verdict.source == _BEDTIME
                blocked_on.append({**entry, "all_websites": closed})
        return blocked_on, open_on

    ctx, decision, redirects_to = judge(device, steps if trace else None)
    if trace and redirects_to is not None:
        for step in steps:  # an allowed website that leads to a blocked one: that decides
            step["outcome"] = SKIPPED if step["outcome"] == SKIPPED else PASSED
        add_step(steps, "redirect", DECIDED, decision.code, {**decision.vars, "domain": redirects_to})
    blocked_on, open_on = exceptions(decision.blocked) if device is None else ([], [])
    span = active_span(ctx.policy, ctx.now) if ctx.policy and decision.source == _BEDTIME else None
    waiting = decision.blocked and decision.category == categories.QUARANTINE
    held = _is_held(decision)  # nothing about a website changes this
    # Allowing a site never lets it forward a device to a dangerous one.
    locked = held or (redirects_to is not None and decision.is_threat)
    result = {
        "domain": clean,
        "device_id": device_id,
        "blocked": decision.blocked,
        "category": decision.category if decision.blocked else None,
        "reason": decision.reason if decision.blocked else None,
        "source_list": decision.source if decision.blocked else None,
        "matched_rule": decision.matched_rule if decision.blocked else None,
        "overridable": decision.blocked and not locked,
        "needs_confirm": decision.is_threat,
        # "HH:MM" when a bedtime is what blocks it right now, else null.
        "bedtime_until": span[2][1].strftime("%H:%M") if span else None,
        "allowed_by": None,
        # For a kind of website (gambling, social media...): whose choice blocks it, or
        # whose choice lets this device visit it although the home blocks it.
        "decided_by": _whose_choice(decision.category, device) if decision.blocked else None,
        "exempt": None,
        "redirects_to": redirects_to,
        "safe_version": (decision.rewrite or {}).get("provider") if decision.action == REWRITE else None,
        "protection_on": protection.is_blocking(proxy),  # False: this is what would happen
        # Asked about the home and not blocked there: the devices whose own rule, bedtime
        # or pause blocks it all the same, so "not blocked" never hides one of them.
        "blocked_on": blocked_on,
        # Asked about the home and blocked there: the devices that may open it all the same.
        "open_on": open_on,
    }
    if not decision.blocked and (
        decision.source in (essential.SOURCE, connection_test.SOURCE)
        or (decision.reason or "").startswith("allowed by")
    ):
        result["allowed_by"] = decision.source
        result["matched_rule"] = decision.matched_rule
    elif not decision.blocked:
        result["exempt"] = _exempt_from(ctx)
    if held:
        result["explanation"] = _HELD_EXPLANATIONS[
            "paused" if decision.reason == REASON_PAUSED else "waiting" if waiting else "blocked"
        ]
    elif locked:
        result["explanation"] = _LEADS_TO_DANGER
    if at:
        result["at"], result["at_day"] = at, day
    if trace:
        # [{"stage", "outcome": "passed" | "skipped" | "decided", "code", "vars"}], in the order
        # the steps ran. The words for them are in the dashboard (components/DecisionSteps.jsx).
        result["steps"] = [_in_household_time(step, household.settings.get("household_timezone")) for step in steps]
        _say_which_lists_are_missing(result["steps"], ctx)
    return result


def _in_household_time(step: dict, zone: str | None) -> dict:
    """The end of a pause or an allowance on the household's own clock, like its bedtimes."""
    said = step["vars"].get("until")
    until = parse_instant(said) if isinstance(said, str) else None
    if until is None:
        return step
    return {**step, "vars": {**step["vars"], "until": until.astimezone(household_now(zone).tzinfo).isoformat()}}


def _next_time(clock: str, zone: str | None) -> tuple[datetime, str]:
    """When it is this late next. What is past cannot be asked about: the pause or the
    allowance that holds now did not hold this morning, and may be over tomorrow."""
    now = household_now(zone)
    hour, minute = map(int, clock.split(":"))
    then = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return (then, "today") if then > now else (then + timedelta(days=1), "tomorrow")


def _say_which_lists_are_missing(steps: list[dict], ctx: QueryContext) -> None:
    """In the first minutes the full lists are not here yet, and then "no" is not known."""
    for step in steps:
        if step["outcome"] != PASSED or step["code"] is not None or step["stage"] not in ("danger_list", "lists"):
            continue
        dangerous = step["stage"] == "danger_list"
        if any(
            list_state(category) in ("not_downloaded", "starter")
            for category in category_lists.ORDER
            if categories.is_threat(category) == dangerous and services.categories.enabled(category, ctx)
        ):
            step["code"] = "no_list"


def _is_listed_as_dangerous(domain: str, sources) -> bool:
    return any(
        (m := source.match(domain)) is not None and categories.is_threat(m.category)
        for source in sources
    )


class AllowRequest(BaseModel):
    domain: str
    scope: str = "household"
    device_id: RowId | None = None
    minutes: int | None = None
    confirm_threat: bool = False
    note: str | None = None


@router.post(
    "/dns/allow",
    summary="Allow a blocked domain for the household or one device",
    dependencies=[Depends(require_token)], status_code=201,
)
def allow_domain(body: AllowRequest):
    clean = normalize_domain(body.domain)
    if not clean:
        raise HTTPException(status_code=400, detail=_BAD_DOMAIN)
    if body.scope not in allowlist.SCOPES:
        raise HTTPException(
            status_code=400, detail="Choose whether to allow this for the whole household or one device."
        )
    if body.scope == "device" and body.device_id is None:
        raise HTTPException(status_code=400, detail="Pick which device this should be allowed for.")
    if body.minutes is not None and not 1 <= body.minutes <= allowlist.MAX_MINUTES:
        raise HTTPException(
            status_code=400,
            detail="Choose a time between 1 minute and 1 year, or leave it blank to allow it for good.",
        )
    device = policy = None
    if body.device_id is not None:
        with get_conn() as conn:
            device = _get_device(conn, body.device_id)
            policy = models.get_device_policy(conn, body.device_id)
    if device and device.get("is_authorized") == 2:
        raise HTTPException(
            status_code=409,
            detail="This device is blocked by your household, so allowing a website won't help. "
                   "Approve the device first.",
        )
    if policy is not None and not policy.get("internet_enabled", True):
        raise HTTPException(
            status_code=409,
            detail="This device's internet is paused, so allowing a website won't help until you "
                   "turn its internet back on.",
        )
    on_threat_list = _is_listed_as_dangerous(clean, _block_sources())
    if on_threat_list and not body.confirm_threat:
        raise HTTPException(
            status_code=409,
            detail=f"{clean} is on a list of known malware, phishing or scam sites. Only allow it if "
                   "you are sure it is safe, by confirming that you understand the risk.",
        )
    try:
        entry = allowlist.add(
            clean, body.scope, body.device_id, body.minutes,
            threat_confirmed=bool(on_threat_list and body.confirm_threat), note=body.note,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _evict(clean)
    how = "allowed for a while" if body.minutes else "always allowed"
    _record_allowlist_change(
        f"{clean} is now {how} {_scope_words(body.scope, device)}",
        clean, body.scope, body.device_id,
    )
    return entry


@router.delete(
    "/dns/allow/{domain}",
    summary="Remove a domain from the allow list",
    dependencies=[Depends(require_token)],
)
def remove_allowed_domain(
    domain: str, scope: str = "household", device_id: RowId | None = None
):
    clean = normalize_domain(domain)
    if not clean:
        raise HTTPException(status_code=400, detail=_BAD_DOMAIN)
    if scope not in allowlist.SCOPES:
        raise HTTPException(status_code=400, detail="Scope must be 'household' or 'device'.")
    if scope == "device" and device_id is None:
        raise HTTPException(status_code=400, detail="Pick which device this applies to.")
    if not allowlist.remove(clean, scope, device_id):
        raise HTTPException(status_code=404, detail=f"{clean} isn't on the allowed list.")
    _evict(clean)
    _record_allowlist_change(f"{clean} was taken off the allowed list", clean, scope, device_id)
    return {"removed": True, "domain": clean, "scope": scope, "device_id": device_id}


@router.get("/dns/allow", summary="List allowed domains")
def list_allowed_domains():
    listed = allowlist.list_entries()
    sources = _block_sources()
    for entries in listed.values():
        for entry in entries:
            # Allowed first and listed as dangerous later: it stays blocked until somebody
            # confirms the warning, so the list must not show it as simply open.
            entry["blocked_as_dangerous"] = not entry[
                "threat_confirmed"
            ] and _is_listed_as_dangerous(entry["domain"], sources)
    return listed
