"""Group D: internet health and outage history."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query

from backend.api.deps import require_token
from backend.db import get_conn
from backend.monitor import internet_health

router = APIRouter(tags=["Internet health"])


@router.get("/internet-health/status", summary="Current internet connection status")
def internet_health_status():
    with get_conn() as conn:
        return internet_health.current_status(conn)


@router.get("/internet-health/history", summary="Recent internet health check results")
def internet_health_history(range: Literal["24h", "7d"] = "24h"):
    with get_conn() as conn:
        return internet_health.history(conn, range)


@router.get("/internet-health/outages", summary="Recent internet outages")
def internet_health_outages(limit: int = Query(default=50, ge=1, le=500)):
    with get_conn() as conn:
        return internet_health.list_outages(conn, limit)


@router.post(
    "/internet-health/check",
    summary="Run an internet health check now",
    dependencies=[Depends(require_token)],
)
def internet_health_check():
    with get_conn() as conn:
        internet_health.run_health_check(conn)
        return internet_health.current_status(conn)
