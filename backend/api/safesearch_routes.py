"""SafeSearch and YouTube Restricted Mode: household setting and per-device overrides."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend import services
from backend.api.deps import PathId, require_token
from backend.db import get_conn, models

router = APIRouter(tags=["DNS protection"])

YoutubeLevel = Literal["off", "moderate", "strict"]


class HouseholdUpdate(BaseModel):
    enabled: bool | None = None
    youtube_restricted: YoutubeLevel | None = None


class DeviceUpdate(BaseModel):
    # Omitted = leave as is; null = follow the household setting.
    safesearch: bool | None = None
    youtube_restricted: YoutubeLevel | None = None


def _clear_cache() -> None:
    proxy = services.dns_proxy
    if proxy is not None:
        proxy.cache.clear()


def _household(conn) -> tuple[bool, str]:
    enabled = (models.get_setting(conn, "safesearch_enabled", "0") or "0").lower() in (
        "1", "true", "yes", "on")
    level = (models.get_setting(conn, "youtube_restricted", "off") or "off").lower()
    return enabled, level if level in ("off", "moderate", "strict") else "off"


def _devices(conn) -> list[dict]:
    return [
        {
            "device_id": row["device_id"],
            "safesearch": None if row["safesearch"] is None else bool(row["safesearch"]),
            "youtube_restricted": row["youtube_restricted"],
        }
        for row in conn.execute(
            "SELECT device_id, safesearch, youtube_restricted "
            "FROM device_safesearch_overrides ORDER BY device_id"
        ).fetchall()
    ]


def _state(conn) -> dict:
    enabled, level = _household(conn)
    return {"enabled": enabled, "youtube_restricted": level, "devices": _devices(conn)}


def _require_device(conn, device_id: int) -> None:
    if models.get_device(conn, device_id) is None:
        raise HTTPException(status_code=404, detail="That device wasn't found.")


@router.get("/dns/safesearch", summary="Get SafeSearch settings for the household and devices")
def get_safesearch():
    with get_conn() as conn:
        return _state(conn)


@router.put(
    "/dns/safesearch",
    summary="Update household SafeSearch settings",
    dependencies=[Depends(require_token)],
)
def update_safesearch(update: HouseholdUpdate):
    changes: dict[str, str] = {}
    if update.enabled is not None:
        changes["safesearch_enabled"] = "1" if update.enabled else "0"
    if update.youtube_restricted is not None:
        changes["youtube_restricted"] = update.youtube_restricted
    with get_conn() as conn:
        if changes:
            models.set_settings(conn, changes)
        state = _state(conn)
    _clear_cache()
    return state


@router.put(
    "/devices/{device_id}/dns/safesearch",
    summary="Override SafeSearch for one device",
    dependencies=[Depends(require_token)],
)
def update_device_safesearch(device_id: PathId, update: DeviceUpdate):
    with get_conn() as conn:
        _require_device(conn, device_id)
        row = conn.execute(
            "SELECT safesearch, youtube_restricted FROM device_safesearch_overrides "
            "WHERE device_id = ?", (device_id,)
        ).fetchone()
        safesearch = row["safesearch"] if row else None
        youtube = row["youtube_restricted"] if row else None
        fields = update.model_fields_set
        if "safesearch" in fields:
            safesearch = None if update.safesearch is None else int(update.safesearch)
        if "youtube_restricted" in fields:
            youtube = update.youtube_restricted
        conn.execute(
            """INSERT INTO device_safesearch_overrides (device_id, safesearch, youtube_restricted)
               VALUES (?, ?, ?)
               ON CONFLICT(device_id) DO UPDATE SET safesearch = excluded.safesearch,
               youtube_restricted = excluded.youtube_restricted""",
            (device_id, safesearch, youtube),
        )
    _clear_cache()
    return {
        "device_id": device_id,
        "safesearch": None if safesearch is None else bool(safesearch),
        "youtube_restricted": youtube,
    }


@router.delete(
    "/devices/{device_id}/dns/safesearch",
    summary="Remove the SafeSearch override for one device",
    dependencies=[Depends(require_token)],
)
def reset_device_safesearch(device_id: PathId):
    with get_conn() as conn:
        _require_device(conn, device_id)
        conn.execute("DELETE FROM device_safesearch_overrides WHERE device_id = ?", (device_id,))
    _clear_cache()
    return {"device_id": device_id, "safesearch": None, "youtube_restricted": None}
