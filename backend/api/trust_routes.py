"""Trust scoring and the exposure audit whose findings feed it."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.api.deps import require_token
from backend.db import get_conn, models
from backend.monitor.exposure_audit import audit_all
from backend.monitor.trust_scoring import household_score, recalculate_all

router = APIRouter(tags=["Security"])


@router.post(
    "/trust/recalculate",
    summary="Recalculate trust scores for all devices",
    dependencies=[Depends(require_token)],
)
def recalculate_trust():
    with get_conn() as conn:
        updates = recalculate_all(conn)
        household = household_score(conn)
    return {"devices": updates, "household": household}


@router.get("/findings", summary="List security findings across all devices")
def get_findings(unresolved_only: bool = True):
    with get_conn() as conn:
        return models.list_findings(conn, unresolved_only=unresolved_only)


@router.post("/audit", summary="Run the exposure audit now", dependencies=[Depends(require_token)])
def run_exposure_audit():
    with get_conn() as conn:
        findings = audit_all(conn)
    return {"finding_count": len(findings), "findings": findings}
