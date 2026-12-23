"""Group D: router checkup endpoints (read-only router assessment)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.api.deps import require_token
from backend.db import get_conn
from backend.monitor import router_checkup

router = APIRouter(tags=["Security"])


@router.post(
    "/router-checkup",
    summary="Run the router security checkup now",
    dependencies=[Depends(require_token)],
)
def run_router_checkup():
    try:
        with get_conn() as conn:
            return router_checkup.run_checkup(conn)
    except router_checkup.CheckupRunning as exc:
        raise HTTPException(status_code=409, detail="A router checkup is already running. Give it a minute, then try again.") from exc


@router.get(
    "/router-checkup",
    summary="Latest router security checkup result",
    dependencies=[Depends(require_token)],
)
def get_router_checkup():
    with get_conn() as conn:
        report = router_checkup.last_report(conn)
    return report or {
        "checked_at": None, "gateway_ip": None, "gateway_device_id": None,
        "admin_page": {"http": False, "https": False, "title": None},
        "upnp": {"enabled": False, "mappings": []},
        "findings": [], "summary": "No router checkup has been run yet.",
        "all_clear": False,
    }
