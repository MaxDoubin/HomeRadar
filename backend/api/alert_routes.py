"""Security alerts: listing and resolving them."""
from __future__ import annotations

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Query

from backend import features, quarantine  # Group C: family
from backend.api.deps import PathId, require_token
from backend.db import get_conn, models
from backend.monitor.trust_scoring import refresh_device_trust

router = APIRouter()


class AlertUpdate(BaseModel):
    resolved: bool = True


def list_decorated_alerts(conn, **filters) -> list[dict]:
    """Alerts exactly as every client should see them.

    The one place that adds server-provided fields (group C's Approve/Block
    ``actions`` on quarantine alerts, and what a feature file adds), so GET /alerts, GET /dashboard and the
    WebSocket snapshot can never disagree about what an alert offers.
    """
    alerts = quarantine.decorate_alerts(conn, models.list_alerts(conn, **filters))  # Group C: family
    return features.alert_actions(conn, alerts)


@router.get("/alerts")
def get_alerts(
    unresolved_only: bool = False,
    limit: int | None = Query(None, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=1_000_000),
    severity: str | None = Query(None, pattern="^(info|warning|critical)$"),
):
    """Full list by default; ``limit``/``offset``/``severity`` are optional."""
    with get_conn() as conn:
        return list_decorated_alerts(
            conn, unresolved_only=unresolved_only, limit=limit, offset=offset, severity=severity
        )


@router.patch("/alerts/{alert_id}", dependencies=[Depends(require_token)])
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
