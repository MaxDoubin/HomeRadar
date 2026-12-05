"""Security alerts: listing and resolving them."""
from __future__ import annotations

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException

from backend import quarantine  # Group C: family
from backend.api.deps import require_token
from backend.db import get_conn, models

router = APIRouter(tags=["Alerts"])


class AlertUpdate(BaseModel):
    resolved: bool = True


@router.get("/alerts", summary="List alerts, optionally only unresolved ones")
def get_alerts(unresolved_only: bool = False):
    with get_conn() as conn:
        return quarantine.decorate_alerts(conn, models.list_alerts(conn, unresolved_only=unresolved_only))  # Group C: family


@router.patch(
    "/alerts/{alert_id}",
    summary="Resolve or update one alert",
    dependencies=[Depends(require_token)],
)
def update_alert(alert_id: int, update: AlertUpdate):
    with get_conn() as conn:
        if not models.resolve_alert(conn, alert_id, update.resolved):
            raise HTTPException(status_code=404, detail="Alert not found")
    return {"id": alert_id, "is_resolved": update.resolved}
