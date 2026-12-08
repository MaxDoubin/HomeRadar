"""Security alerts: listing and resolving them."""
from __future__ import annotations

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Query

from backend import quarantine  # Group C: family
from backend.api.deps import PathId, require_token
from backend.db import get_conn, models
from backend.monitor.trust_scoring import refresh_device_trust

router = APIRouter(tags=["Alerts"])


class AlertUpdate(BaseModel):
    resolved: bool = True


@router.get("/alerts", summary="List alerts, optionally only unresolved ones")
def get_alerts(
    unresolved_only: bool = False,
    limit: int | None = Query(None, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=1_000_000),
    severity: str | None = Query(None, pattern="^(info|warning|critical)$"),
):
    """Full list by default; ``limit``/``offset``/``severity`` are optional."""
    with get_conn() as conn:
        alerts = models.list_alerts(
            conn, unresolved_only=unresolved_only, limit=limit, offset=offset, severity=severity
        )
        return quarantine.decorate_alerts(conn, alerts)  # Group C: family


@router.patch("/alerts/{alert_id}", summary="Resolve or update one alert", dependencies=[Depends(require_token)])
def update_alert(alert_id: PathId, update: AlertUpdate):
    with get_conn() as conn:
        row = conn.execute("SELECT device_id FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        if not models.resolve_alert(conn, alert_id, update.resolved):
            raise HTTPException(status_code=404, detail="Alert not found")
        device = None
        if row is not None and row["device_id"] is not None:
            refresh_device_trust(conn, row["device_id"])
            device = models.get_device(conn, row["device_id"])
    return {"id": alert_id, "is_resolved": update.resolved, "device": device}
