"""Protection controls: "why was this blocked?" and the household/device allowlists."""
from __future__ import annotations

from dataclasses import replace

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend import category_choices, quarantine, services
from backend.activity import record_event
from backend.api.deps import logger, require_token
from backend.db import get_conn, models
from backend.dns import allowlist, categories, category_lists, connection_test, essential
from backend.dns.blocklists import normalize_domain
from backend.dns.decision import (
    REASON_PAUSED,
    REASON_QUARANTINE,
    QueryContext,
    decide,
)
from backend.dns.policy import active_span, household_now
from backend.protection import is_blocking

router = APIRouter(tags=["DNS protection"])

_BAD_DOMAIN = "That doesn't look like a website address. Try something like example.com."


def _block_sources() -> list:
    proxy = services.dns_proxy
    if proxy is not None:
        return proxy.block_sources()
    # Protection is off: answer with the lists and choices it would use when switched on.
    return [*services.categories.sources(), services.categories.gate(services.blocklists)]


def _category_modes(device: dict | None) -> dict[str, str]:
    """The same per-device on/off choices the DNS proxy keeps in its policy snapshot."""
    if device is None:
        return {}
    with get_conn() as conn:
        return category_lists.device_modes(conn, device["id"])


def _load_device_context(device_id: int | None):
    """(device, policy, settings) for a device id, or (None, None, settings)."""
    with get_conn() as conn:
        settings = models.get_settings(conn)
        device = models.get_device(conn, device_id) if device_id is not None else None
        if device_id is not None and device is None:
            raise HTTPException(status_code=404, detail="That device wasn't found.")
        policy = models.get_device_policy(conn, device["id"]) if device else None
    return device, policy, settings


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


def _quarantine_decision(device: dict | None, domain: str):
    """The same "waiting for approval" check the DNS proxy makes for this device."""
    if device is None:
        return None
    with get_conn() as conn:
        return quarantine.dns_decision(conn, device["id"], domain)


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


@router.get("/dns/check", summary="Check whether a domain would be blocked and why")
def check_domain(domain: str = Query(...), device_id: int | None = None):
    clean = normalize_domain(domain)
    if not clean:
        raise HTTPException(status_code=400, detail=_BAD_DOMAIN)
    device, policy, settings = _load_device_context(device_id)
    ctx = QueryContext(
        domain=clean,
        device=device,
        policy=policy,
        now=household_now(settings.get("household_timezone")),
        settings=settings,
        block_sources=_block_sources(),
        category_modes=_category_modes(device),
        quarantine=_quarantine_decision(device, clean),
    )
    decision = decide(ctx)
    span = None
    if decision.source == "device schedule" and ctx.now is not None:
        span = active_span(policy, ctx.now)
    waiting = decision.blocked and decision.category == categories.QUARANTINE
    locked = waiting or (
        decision.blocked and decision.reason in (REASON_PAUSED, REASON_QUARANTINE)
    )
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
        # False while protection is switched off: the answer is what *would* happen.
        "protection_on": is_blocking(services.dns_proxy),
    }
    if not decision.blocked and (
        decision.source in (essential.SOURCE, connection_test.SOURCE)
        or (decision.reason or "").startswith("allowed by")
    ):
        result["allowed_by"] = decision.source
        result["matched_rule"] = decision.matched_rule
    elif not decision.blocked:
        result["exempt"] = _exempt_from(ctx)
    if locked:
        result["explanation"] = (
            "This device is "
            + ("paused" if decision.reason == REASON_PAUSED
               else "waiting for your approval" if waiting
               else "blocked by your household")
            + ", so allowing a website won't help until that changes."
        )
    return result


class AllowRequest(BaseModel):
    domain: str
    scope: str = "household"
    device_id: int | None = None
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
        device, policy, _ = _load_device_context(body.device_id)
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
    on_threat_list = any(
        (m := source.match(clean)) is not None and categories.is_threat(m.category)
        for source in _block_sources()
    )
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
    logger.info("Allowlist: %s allowed for %s", clean, body.scope)
    return entry


@router.delete(
    "/dns/allow/{domain}",
    summary="Remove a domain from the allow list",
    dependencies=[Depends(require_token)],
)
def remove_allowed_domain(
    domain: str, scope: str = "household", device_id: int | None = None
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
    logger.info("Allowlist: %s no longer allowed (%s)", clean, scope)
    return {"removed": True, "domain": clean, "scope": scope, "device_id": device_id}


@router.get("/dns/allow", summary="List allowed domains")
def list_allowed_domains():
    return allowlist.list_entries()
