"""Protection controls: "why was this blocked?" and the household/device allowlists."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend import protection, services
from backend.activity import record_event
from backend.api.deps import logger, require_token
from backend.db import get_conn, models
from backend.dns import allowlist, categories
from backend.dns.blocklists import normalize_domain
from backend.dns.decision import ALLOW, REASON_PAUSED, REASON_QUARANTINE, REWRITE
from backend.dns.proxy import decide_or_allow, lookup_context, read_snapshot

router = APIRouter(tags=["DNS protection"])

_BAD_DOMAIN = "That doesn't look like a website address. Try something like example.com."


def _block_sources() -> list:
    return services.block_sources()


def _get_device(conn, device_id: int | None) -> dict | None:
    device = models.get_device(conn, device_id) if device_id is not None else None
    if device_id is not None and device is None:
        raise HTTPException(status_code=404, detail="That device wasn't found.")
    return device


def _scope_words(scope: str, device: dict | None) -> str:
    if scope != "device":
        return "the whole household"
    name = (device or {}).get("custom_name") or (device or {}).get("hostname")
    return name or "one device"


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


@router.get("/dns/check", summary="Check whether a domain would be blocked and why")
def check_domain(domain: str = Query(...), device_id: int | None = None):
    clean = normalize_domain(domain)
    if not clean:
        raise HTTPException(status_code=400, detail=_BAD_DOMAIN)
    with get_conn() as conn:
        device = _get_device(conn, device_id)
        household = read_snapshot(conn)
    # The same context, the same decision and the same look at redirects as a real lookup
    # from this device gets (backend/dns/proxy.py), so the answer here can be trusted.
    ctx = lookup_context(household, device, clean, "A", _block_sources())
    decision = decide_or_allow(ctx)
    redirects_to = None
    proxy = services.dns_proxy
    if proxy is not None and decision.action == ALLOW and clean not in household.custom:
        decision, redirects_to = proxy.screen_redirects(ctx, decision)
    waiting = decision.blocked and decision.category == categories.QUARANTINE
    held = waiting or (  # nothing about a website changes this
        decision.blocked and decision.reason in (REASON_PAUSED, REASON_QUARANTINE)
    )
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
        "allowed_by": None,
        "redirects_to": redirects_to,
        "safe_version": (decision.rewrite or {}).get("provider") if decision.action == REWRITE else None,
        "protection_on": protection.is_blocking(proxy),  # False: this is what would happen
    }
    if not decision.blocked and (decision.reason or "").startswith("allowed by"):
        result["allowed_by"] = decision.source
        result["matched_rule"] = decision.matched_rule
    if held:
        result["explanation"] = _HELD_EXPLANATIONS[
            "paused" if decision.reason == REASON_PAUSED else "waiting" if waiting else "blocked"
        ]
    elif locked:
        result["explanation"] = (
            "This website sends visitors on to an address on the dangerous list, so allowing "
            "it won't help."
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
    how_long = "for a while" if body.minutes else "always"
    _record_allowlist_change(
        f"{clean} is now {how_long} allowed for {_scope_words(body.scope, device)}",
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
