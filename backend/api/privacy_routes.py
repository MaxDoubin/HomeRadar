"""Group D: privacy transparency and data controls."""
from __future__ import annotations

import json
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AfterValidator, BaseModel, Field
from pydantic_core import PydanticCustomError

from backend import config, maintenance, privacy
from backend.api.deps import logger, require_token
from backend.db import get_conn, models

router = APIRouter(tags=["Privacy"], dependencies=[Depends(require_token)])


def _known_scope(name: str) -> str:
    known = sorted(privacy.delete_scopes())
    if name not in known:
        options = f"{', '.join(map(repr, known[:-1]))} or {known[-1]!r}"
        raise PydanticCustomError("literal_error", "Input should be {expected}", {"expected": options})
    return name


Scope = Annotated[str, Field(max_length=40), AfterValidator(_known_scope)]


class RetentionUpdate(BaseModel):
    traffic_days: int | None = Field(default=None, ge=1, le=365)
    alert_days: int | None = Field(default=None, ge=7, le=730)
    health_days: int | None = Field(default=None, ge=1, le=90)


class DeleteRequest(BaseModel):  # noqa
    scope: list[Scope] = Field(default_factory=lambda: ["traffic"], min_length=1, max_length=20)


class DeleteConfirm(DeleteRequest):
    confirmation_token: str = Field(min_length=1, max_length=200)
    delete_backups: bool = False


def _retention_payload(conn) -> dict:
    return {
        **maintenance.get_retention(conn),
        "bounds": {k: {"min": lo, "max": hi} for k, (lo, hi) in maintenance.RETENTION_BOUNDS.items()},
        "defaults": maintenance.retention_defaults(),
    }


@router.get("/privacy/connections", summary="Everything Home Radar connects to and why")
def list_connections():
    with get_conn() as conn:
        return privacy.build_connections(conn)


@router.get("/privacy/retention", summary="Get data retention settings")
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


@router.put("/privacy/retention", summary="Update data retention settings")
def put_retention(body: RetentionUpdate):
    return _update_retention(body)


@router.patch("/privacy/retention", summary="Update data retention settings (PATCH alias)")
def patch_retention(body: RetentionUpdate):
    return _update_retention(body)


@router.post("/privacy/delete-history/request", summary="Request a confirmation token for deleting history")
def request_delete(body: DeleteRequest | None = None):
    scope = list(dict.fromkeys((body or DeleteRequest()).scope))
    with get_conn() as conn:
        return privacy.issue_delete_token(conn, scope)


@router.post("/privacy/delete-history", summary="Delete stored history using a confirmation token")
def delete_history(body: DeleteConfirm):
    scope = list(dict.fromkeys(body.scope))
    with get_conn() as conn:
        try:
            privacy.consume_delete_token(conn, body.confirmation_token, scope)
        except privacy.DeleteRefused as exc:
            conn.commit()  # an expired code is cleared even though the delete is refused
            raise HTTPException(status_code=exc.status, detail=exc.message) from None
        deleted = privacy.delete_history(conn, scope)
    with get_conn() as conn:
        erased = maintenance.erase_deleted_data(conn)
    result = {"deleted": deleted, "scope": sorted(scope), "erased_from_disk": erased, "backups_deleted": 0}
    if body.delete_backups:
        try:
            result["backups_deleted"] = maintenance.replace_copies(config.DB_PATH, config.BACKUP_DIR)
        except (OSError, RuntimeError, sqlite3.Error):
            logger.exception("History was deleted, but older backups could not be replaced")
            result["backups_deleted"] = None  # not done: the older backups are still there
    return result


@router.get("/privacy/export", summary="Export all stored data as JSON or a CSV zip")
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
