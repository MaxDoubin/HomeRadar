"""Security alerts: listing and resolving them."""
from __future__ import annotations

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Query

from backend.api.deps import PathId, require_token
from backend.db import get_conn, models

router = APIRouter()


class AlertUpdate(BaseModel):
    resolved: bool = True


@router.get("/alerts")
def get_alerts(
    unresolved_only: bool = False,
    limit: int | None = Query(None, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=1_000_000),
    severity: str | None = Query(None, pattern="^(info|warning|critical)$"),
):
    """Full list by default; ``limit``/``offset``/``severity`` are optional."""
    with get_conn() as conn:
        return models.list_alerts(
            conn, unresolved_only=unresolved_only, limit=limit, offset=offset, severity=severity
        )


@router.patch("/alerts/{alert_id}", dependencies=[Depends(require_token)])
def update_alert(alert_id: PathId, update: AlertUpdate):
    with get_conn() as conn:
        if not models.resolve_alert(conn, alert_id, update.resolved):
            raise HTTPException(status_code=404, detail="Alert not found")
    return {"id": alert_id, "is_resolved": update.resolved}
