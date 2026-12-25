"""Quarantine mode and guest-pass endpoints (Group C: family)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend import quarantine
from backend.db import get_conn, models
from backend.api.deps import PathId, require_token

router = APIRouter(tags=["Family"])


class QuarantineUpdate(BaseModel):
    mode: str


class GuestPassRequest(BaseModel):
    hours: int


@router.get("/settings/quarantine", summary="Get new-device quarantine settings")
def get_quarantine_settings():
    with get_conn() as conn:
        return quarantine.get_settings(conn)


@router.put(
    "/settings/quarantine",
    summary="Update new-device quarantine settings",
    dependencies=[Depends(require_token)],
)
def put_quarantine_settings(update: QuarantineUpdate):
    with get_conn() as conn:
        try:
            return quarantine.set_mode(conn, update.mode)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/quarantine/devices", summary="List devices waiting in quarantine")
def get_quarantine_devices():
    with get_conn() as conn:
        return quarantine.list_waiting(conn)


@router.post(
    "/devices/{device_id}/guest-pass",
    summary="Start a time-limited guest pass for a device",
    dependencies=[Depends(require_token)],
)
def start_guest_pass(device_id: PathId, request: GuestPassRequest):
    with get_conn() as conn:
        if models.get_device(conn, device_id) is None:
            raise HTTPException(status_code=404, detail="Device not found")
        try:
            until = quarantine.start_guest_pass(conn, device_id, request.hours)
        except ValueError as exc:
            status = 422 if "hours" in str(exc) else 409
            raise HTTPException(status_code=status, detail=str(exc)) from exc
    return {"device_id": device_id, "hours": request.hours, "guest_pass_until": until}


@router.delete(
    "/devices/{device_id}/guest-pass",
    summary="End a device's guest pass",
    dependencies=[Depends(require_token)],
)
def end_guest_pass(device_id: PathId):
    with get_conn() as conn:
        if models.get_device(conn, device_id) is None:
            raise HTTPException(status_code=404, detail="Device not found")
        ended = quarantine.end_guest_pass(conn, device_id)
    return {"device_id": device_id, "ended": ended}
