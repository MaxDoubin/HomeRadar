"""Group D: privacy transparency and data controls."""
from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from backend import maintenance, privacy
from backend.api.deps import require_token
from backend.db import get_conn, models

router = APIRouter(dependencies=[Depends(require_token)])

Scope = Literal["traffic", "alerts", "events", "health"]


class RetentionUpdate(BaseModel):
    traffic_days: int | None = Field(default=None, ge=1, le=365)
    alert_days: int | None = Field(default=None, ge=7, le=730)
    health_days: int | None = Field(default=None, ge=1, le=90)


class DeleteRequest(BaseModel):  # noqa
    scope: list[Scope] = Field(default_factory=lambda: ["traffic"], min_length=1)  # type: ignore[arg-type]


class DeleteConfirm(DeleteRequest):
    confirmation_token: str = Field(min_length=1, max_length=200)


def _retention_payload(conn) -> dict:
    return {
        **maintenance.get_retention(conn),
        "bounds": {k: {"min": lo, "max": hi} for k, (lo, hi) in maintenance.RETENTION_BOUNDS.items()},
        "defaults": maintenance.retention_defaults(),
    }


@router.get("/privacy/connections")
def list_connections():
    with get_conn() as conn:
        return privacy.build_connections(conn)


@router.get("/privacy/retention")
def get_retention():
    with get_conn() as conn:
        return _retention_payload(conn)


def _update_retention(body: RetentionUpdate):
    changes = body.model_dump(exclude_none=True)
    with get_conn() as conn:
        if changes:
            models.set_settings(
                conn, {maintenance._RETENTION_KEYS[k]: v for k, v in changes.items()}
            )
        return _retention_payload(conn)


@router.put("/privacy/retention")
def put_retention(body: RetentionUpdate):
    return _update_retention(body)


@router.patch("/privacy/retention")
def patch_retention(body: RetentionUpdate):
    return _update_retention(body)


@router.post("/privacy/delete-history/request")
def request_delete(body: DeleteRequest | None = None):
    scope = list(dict.fromkeys((body or DeleteRequest()).scope))
    with get_conn() as conn:
        return privacy.issue_delete_token(conn, scope)


@router.post("/privacy/delete-history")
def delete_history(body: DeleteConfirm):
    scope = list(dict.fromkeys(body.scope))
    with get_conn() as conn:
        try:
            privacy.consume_delete_token(conn, body.confirmation_token, scope)
        except privacy.DeleteRefused as exc:
            conn.commit()  # an expired code is cleared even though the delete is refused
            raise HTTPException(status_code=exc.status, detail=exc.message) from None
        return {"deleted": privacy.delete_history(conn, scope), "scope": sorted(scope)}


@router.get("/privacy/export")
def export(format: Literal["json", "csv"] = Query("json")):
    with get_conn() as conn:
        if format == "csv":
            content = privacy.export_csv_zip(conn)
            return Response(
                content,
                media_type="application/zip",
                headers={"Content-Disposition": 'attachment; filename="homeradar-export.zip"'},
            )
        content = json.dumps(privacy.export_data(conn), indent=2, default=str).encode()
    return Response(
        content,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="homeradar-export.json"'},
    )
