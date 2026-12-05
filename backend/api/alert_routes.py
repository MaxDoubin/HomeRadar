"""Security alerts: listing and resolving them."""
from __future__ import annotations

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException

from backend.api.deps import PathId, require_token
from backend.db import get_conn, models

router = APIRouter()


class AlertUpdate(BaseModel):
    resolved: bool = True


@router.get("/alerts")
def get_alerts(unresolved_only: bool = False):
    with get_conn() as conn:
        return models.list_alerts(conn, unresolved_only=unresolved_only)


@router.patch("/alerts/{alert_id}", dependencies=[Depends(require_token)])
def update_alert(alert_id: PathId, update: AlertUpdate):
    with get_conn() as conn:
        if not models.resolve_alert(conn, alert_id, update.resolved):
            raise HTTPException(status_code=404, detail="Alert not found")
    return {"id": alert_id, "is_resolved": update.resolved}
