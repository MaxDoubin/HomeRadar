"""On-demand network discovery scans."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.api.deps import require_token
from backend.db import get_conn
from backend.discovery.scan_runner import ScanBusyError, run_discovery_scan

router = APIRouter(tags=["System"])


@router.post("/scan", summary="Trigger a network discovery scan now", dependencies=[Depends(require_token)])
def trigger_scan():
    """Manually trigger a discovery pass (ARP scan + fingerprinting)."""
    try:
        with get_conn() as conn:
            found = run_discovery_scan(conn, wait=False)
    except ScanBusyError as exc:
        raise HTTPException(
            status_code=409, detail="A scan is already running. Try again in a minute."
        ) from exc
    return {"devices_found": len(found), "devices": found}
