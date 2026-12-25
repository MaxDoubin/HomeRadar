"""Device inventory: per-device detail, authorization, traffic, habits, trust,
policy, and findings, plus the household habit and inventory summaries."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator
from fastapi import APIRouter, Depends, HTTPException, Query

from backend import protection, services
from backend.activity import record_event
from backend.api.deps import PathId, require_token
from backend.db import get_conn, models
from backend.dns import essential
from backend.dns.blocklists import normalize_domain
from backend.dns.policy import is_valid_clock
from backend.insights import device_display_name
from backend.insights.naming import clean_custom_name
from backend.monitor import habits
from backend.monitor.exposure_audit import audit_device
from backend.monitor.trust_scoring import refresh_device_trust

router = APIRouter(tags=["Devices"])


class AuthorizationUpdate(BaseModel):
    state: int = Field(ge=0, le=2)


class DeviceNameUpdate(BaseModel):
    # Typed loosely on purpose: pydantic echoes invalid strings (e.g. lone
    # surrogates) back in its 422 body, which crashes the JSON encoder.
    name: Any = None


MAX_DEVICE_NAME = 40
MAX_RAW_NAME = 256


class DevicePolicyUpdate(BaseModel):
    internet_enabled: bool = True
    block_start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    block_end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    blocked_domains: list[str] = Field(default_factory=list, max_length=500)
    allowed_domains: list[str] = Field(default_factory=list, max_length=500)

    @field_validator("blocked_domains", "allowed_domains")
    @classmethod
    def _valid_domains(cls, values: list[str]) -> list[str]:
        cleaned = []
        for item in values:
            if len(item) > 253:
                raise ValueError("Domain names are limited to 253 characters.")
            domain = normalize_domain(item)
            if domain is None:
                raise ValueError(f"{item[:60]!r} isn't a valid domain name.")
            cleaned.append(domain)
        return cleaned

    @field_validator("block_start", "block_end")
    @classmethod
    def _valid_clock(cls, value: str | None) -> str | None:
        if value is not None and not is_valid_clock(value):
            raise ValueError("Use a 24-hour time like 21:00.")
        return value


@router.get("/devices", summary="List every device seen on the network")
def get_devices():
    with get_conn() as conn:
        return models.list_devices(conn)


@router.get("/devices/{device_id}", summary="Get one device with its details")
def get_device(device_id: PathId):
    with get_conn() as conn:
        device = models.get_device(conn, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return device


@router.patch("/devices/{device_id}/authorization", summary="Set the authorization state of one device", dependencies=[Depends(require_token)])
def update_device_authorization(device_id: PathId, update: AuthorizationUpdate):
    with get_conn() as conn:
        if not models.set_device_authorization(conn, device_id, update.state):
            raise HTTPException(status_code=404, detail="Device not found")
        # set_device_authorization already refreshed the trust score.
        device = models.get_device(conn, device_id) or {}
    # A block only does something while protection runs, so the reply says whether it does.
    return {**device, "protection_on": protection.is_blocking(services.dns_proxy)}


@router.patch("/devices/{device_id}/name", dependencies=[Depends(require_token)])
def update_device_name(device_id: PathId, update: DeviceNameUpdate):
    """Rename a device; a null or blank name reverts to the automatic one."""
    if update.name is not None and not isinstance(update.name, str):
        raise HTTPException(status_code=422, detail="name must be a string or null")
    if update.name is not None and len(update.name) > MAX_RAW_NAME:
        raise HTTPException(status_code=422, detail="Device name is too long.")
    name = clean_custom_name(update.name)
    if len(name) > MAX_DEVICE_NAME:
        raise HTTPException(
            status_code=422,
            detail=f"Device names can be at most {MAX_DEVICE_NAME} characters.",
        )
    with get_conn() as conn:
        if not models.set_device_custom_name(conn, device_id, name or None):
            raise HTTPException(status_code=404, detail="Device not found")
        return models.get_device(conn, device_id)


@router.delete(
    "/devices/{device_id}",
    summary="Forget one device with its rules and history",
    dependencies=[Depends(require_token)],
)
def forget_device(device_id: PathId):
    """For devices that are gone for good. If it connects again, it is a new device."""
    with get_conn() as conn:
        device = models.get_device(conn, device_id)
        if device is None:
            raise HTTPException(status_code=404, detail="Device not found")
        models.forget_device(conn, device_id)
        record_event(conn, "device_forgotten", f"Forgot {device_display_name(device)}")
    return {"forgotten": device_id}


@router.get("/devices/{device_id}/traffic", summary="Recent connections for one device")
def get_device_traffic(device_id: PathId, limit: int = Query(200, ge=1, le=1000)):
    with get_conn() as conn:
        if models.get_device(conn, device_id) is None:
            raise HTTPException(status_code=404, detail="Device not found")
        return models.list_traffic(conn, device_id=device_id, limit=limit)


@router.get("/devices/{device_id}/traffic/timeseries", summary="Hourly bandwidth buckets for one device")
def get_device_traffic_timeseries(device_id: PathId, hours: int = Query(24, ge=1, le=24 * 30)):
    """Hourly bandwidth buckets for the Devices page sparkline."""
    with get_conn() as conn:
        if models.get_device(conn, device_id) is None:
            raise HTTPException(status_code=404, detail="Device not found")
        return {"hours": hours, "buckets": models.device_bandwidth_timeseries(conn, device_id, hours=hours)}


@router.get("/devices/{device_id}/habits", summary="Learned normal activity rhythm for one device")
def get_device_habits(device_id: PathId):
    """What the habit model has learned about one device's normal rhythm."""
    with get_conn() as conn:
        if models.get_device(conn, device_id) is None:
            raise HTTPException(status_code=404, detail="Device not found")
        return habits.profile(conn, device_id)


@router.get("/habits/summary", summary="Habit-learning summary across all devices")
def get_habits_summary():
    with get_conn() as conn:
        return habits.summary(conn)


@router.get("/devices/{device_id}/trust", summary="Trust score and its contributing factors for one device")
def get_device_trust(device_id: PathId):
    with get_conn() as conn:
        device = models.get_device(conn, device_id)
        if device is None:
            raise HTTPException(status_code=404, detail="Device not found")
        result = refresh_device_trust(conn, device_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Device not found")
        history = models.trust_history(conn, device_id)
    return {
        "score": result.score,
        "reasons": result.reasons,
        "factors": result.factors,
        "factor_list": result.factor_list,
        "trust": {
            "score": result.score,
            "factors": result.factor_list,
            "computed_at": result.computed_at,
            "status": result.status,
            "identification": result.identification,
            "status_action": result.status_action,
        },
        "history": history,
    }


@router.get("/devices/{device_id}/policy", summary="Get the protection policy applied to one device")
def get_device_policy(device_id: PathId):
    with get_conn() as conn:
        if models.get_device(conn, device_id) is None:
            raise HTTPException(status_code=404, detail="Device not found")
        return models.stored_device_policy(conn, device_id)  # what the form saves again


@router.put("/devices/{device_id}/policy", summary="Replace the protection policy for one device", dependencies=[Depends(require_token)])
def update_device_policy(device_id: PathId, update: DevicePolicyUpdate):
    try:
        with get_conn() as conn:
            # Such a rule would do nothing (backend/dns/essential.py), so say so. One saved
            # by an older version stays, or nothing else on this form could be saved.
            saved = models.stored_device_policy(conn, device_id)["blocked_domains"]
            for domain in update.blocked_domains:
                if essential.covers(domain) and domain not in saved:
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            f"{domain} is always reachable, so it can't be blocked. "
                            "Nothing was saved. Remove it, then save again."
                        ),
                    )
            policy = models.set_device_policy(conn, device_id, **update.model_dump())
            refresh_device_trust(conn, device_id)
            return {**policy, "device": models.get_device(conn, device_id)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Device not found") from exc


@router.get("/devices/{device_id}/findings", summary="Security findings for one device")
def get_device_findings(device_id: PathId):
    with get_conn() as conn:
        device = models.get_device(conn, device_id)
        if device is None:
            raise HTTPException(status_code=404, detail="Device not found")
        return models.list_findings(conn, device_id=device_id)


@router.post("/devices/{device_id}/audit", dependencies=[Depends(require_token)])
def audit_one_device(device_id: PathId):
    """Refresh one device's exposure findings (the GET above is read-only)."""
    with get_conn() as conn:
        device = models.get_device(conn, device_id)
        if device is None:
            raise HTTPException(status_code=404, detail="Device not found")
        return audit_device(conn, device)


@router.get("/inventory/summary", summary="Device counts by type and top vendor")
def get_inventory_summary():
    """Counts by device type and top vendor for dashboard visualizations."""
    with get_conn() as conn:
        return models.inventory_summary(conn)
