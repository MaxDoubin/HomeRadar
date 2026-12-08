"""Security alerts: listing and resolving them."""
from __future__ import annotations

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Query

from backend import quarantine  # Group C: family
from backend.api.deps import require_token
from backend.db import get_conn, models
from backend.monitor.trust_scoring import refresh_device_trust

router = APIRouter()


class AlertUpdate(BaseModel):
    resolved: bool = True


@router.get("/alerts")
def get_alerts(unresolved_only: bool = False, limit: int = Query(500, ge=1, le=5000)):
    with get_conn() as conn:
        return quarantine.decorate_alerts(conn, models.list_alerts(conn, unresolved_only=unresolved_only, limit=limit))  # Group C: family


@router.patch("/alerts/{alert_id}", dependencies=[Depends(require_token)])
def update_alert(alert_id: int, update: AlertUpdate):
    with get_conn() as conn:
        row = conn.execute("SELECT device_id FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        if not models.resolve_alert(conn, alert_id, update.resolved):
            raise HTTPException(status_code=404, detail="Alert not found")
        device = None
        if row is not None and row["device_id"] is not None:
            refresh_device_trust(conn, row["device_id"])
            device = models.get_device(conn, row["device_id"])
    return {"id": alert_id, "is_resolved": update.resolved, "device": device}
