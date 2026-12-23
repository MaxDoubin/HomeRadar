"""On-demand network discovery scans."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend import config
from backend.api.deps import require_token
from backend.db import get_conn
from backend.discovery.scan_runner import ScanBusyError, run_discovery_scan
from backend.monitor import lan_access

router = APIRouter(tags=["System"])


@router.post("/scan", summary="Trigger a network discovery scan now", dependencies=[Depends(require_token)])
def trigger_scan():
    """Manually trigger a discovery pass (ARP scan + fingerprinting).

    In a demo with the sample household nothing is scanned and ``simulated`` is true.
    ``lan_access`` is ``held_back`` when this Mac kept the scan from seeing the home.
    """
    try:
        with get_conn() as conn:
            found = run_discovery_scan(conn, wait=False)
            access = lan_access.look(conn)
    except ScanBusyError as exc:
        raise HTTPException(
            status_code=409, detail="A scan is already running. Try again in a minute."
        ) from exc
    return {
        "devices_found": len(found), "devices": found, "simulated": config.simulated_home(),
        "lan_access": access,
    }
