"""Traffic logs: recent connections, summaries, and collector ingestion."""
from __future__ import annotations

import ipaddress

from pydantic import BaseModel, Field, field_validator
from fastapi import APIRouter, Depends, Query

from backend.api.deps import require_token
from backend.db import get_conn, models
from backend.monitor.traffic_analyzer import record_connection

router = APIRouter(tags=["Traffic"])


class ConnectionObservation(BaseModel):
    source_ip: str
    destination_ip: str
    bytes_sent: int = Field(default=0, ge=0, le=2**53)
    bytes_received: int = Field(default=0, ge=0, le=2**53)

    @field_validator("source_ip", "destination_ip")
    @classmethod
    def _is_ip(cls, value: str) -> str:
        try:
            return str(ipaddress.ip_address(value.strip()))
        except ValueError:
            raise ValueError("Must be an IP address.") from None


@router.get("/traffic", summary="Recent connections across the network")
def get_traffic(device_id: int | None = Query(None, ge=1, le=2**31 - 1), limit: int = Query(200, ge=1, le=1000)):
    with get_conn() as conn:
        return models.list_traffic(conn, device_id=device_id, limit=limit)


@router.get("/traffic/summary", summary="Traffic summary for the last N hours")
def get_traffic_summary(hours: int = Query(24, ge=1, le=24 * 30)):
    with get_conn() as conn:
        return models.traffic_summary(conn, hours=hours)


@router.post("/traffic/observe", summary="Ingest a connection seen by a collector or router integration", dependencies=[Depends(require_token)])
def observe_connection(observation: ConnectionObservation):
    """Ingest a connection seen by a packet collector or router integration."""
    with get_conn() as conn:
        result = record_connection(
            conn,
            source_ip=observation.source_ip,
            destination_ip=observation.destination_ip,
            bytes_sent=observation.bytes_sent,
            bytes_received=observation.bytes_received,
        )
    return {**result, "reputation": result["reputation"].__dict__}
