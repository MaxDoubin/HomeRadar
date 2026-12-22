"""Trust scoring and the exposure audit whose findings feed it."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from backend.api.deps import require_token
from backend.db import get_conn, models
from backend.monitor.exposure_audit import audit_all
from backend.monitor.trust_scoring import household_score, recalculate_all

router = APIRouter(tags=["Security"])


@router.post("/trust/recalculate", summary="Recalculate trust scores for all devices", dependencies=[Depends(require_token)])
def recalculate_trust():
    with get_conn() as conn:
        updates = recalculate_all(conn)
        household = household_score(conn)
    return {"devices": updates, "household": household}


@router.get("/findings", summary="List security findings across all devices")
def get_findings(
    unresolved_only: bool = True,
    limit: int | None = Query(None, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=1_000_000),
    severity: str | None = Query(None, pattern="^(info|warning|critical)$"),
):
    """Full list by default; ``limit``/``offset``/``severity`` are optional."""
    with get_conn() as conn:
        return models.list_findings(
            conn, unresolved_only=unresolved_only, limit=limit, offset=offset, severity=severity
        )


@router.post("/audit", summary="Run the exposure audit now", dependencies=[Depends(require_token)])
def run_exposure_audit():
    with get_conn() as conn:
        findings = audit_all(conn)
    return {"finding_count": len(findings), "findings": findings}
