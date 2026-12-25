"""Database backups: listing, creating, and downloading them."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from backend import config
from backend.api.deps import require_token
from backend.maintenance import (
    backup_path,
    create_backup,
    list_backups,
    prune_backups,
)

router = APIRouter(tags=["Settings"])


@router.get("/backups", summary="List database backups")
def get_backups():
    return {"backups": list_backups(), "retention": config.BACKUP_RETENTION_COUNT}


@router.post("/backups", summary="Create a database backup now", dependencies=[Depends(require_token)])
def create_database_backup():
    path = create_backup()
    prune_backups()
    return {"backup": next(item for item in list_backups() if item["name"] == path.name)}


@router.get("/backups/{name}", summary="Download one database backup", dependencies=[Depends(require_token)])
def download_database_backup(name: str):
    path = backup_path(name)
    if path is None:
        raise HTTPException(status_code=404, detail="Backup not found")
    return FileResponse(path, filename=path.name, media_type="application/x-sqlite3")
