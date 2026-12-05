"""Security alerts: listing and resolving them."""
from __future__ import annotations

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Query

from backend.api.deps import require_token
from backend.db import get_conn, models

router = APIRouter()


class AlertUpdate(BaseModel):
    resolved: bool = True


@router.get("/alerts")
def get_alerts(unresolved_only: bool = False, limit: int = Query(500, ge=1, le=5000)):
    with get_conn() as conn:
        return models.list_alerts(conn, unresolved_only=unresolved_only, limit=limit)


@router.patch("/alerts/{alert_id}", dependencies=[Depends(require_token)])
def update_alert(alert_id: int, update: AlertUpdate):
    with get_conn() as conn:
        if not models.resolve_alert(conn, alert_id, update.resolved):
            raise HTTPException(status_code=404, detail="Alert not found")
    return {"id": alert_id, "is_resolved": update.resolved}
