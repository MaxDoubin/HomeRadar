"""Category blocking: household switches, per-device overrides and list updates."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend import config, services
from backend.api.deps import PathId, require_token
from backend.db import get_conn, models
from backend.dns import categories as cat
from backend.dns import category_lists as lists
from backend.dns.blocklists import summarize_update
from backend.monitor import blocklist_status

router = APIRouter(tags=["DNS protection"])


class CategoryToggle(BaseModel):
    enabled: bool


class DeviceCategoryMode(BaseModel):
    mode: str  # "on" | "off" | "inherit"


def _known(category_id: str) -> str:
    if category_id not in lists.INFO:
        raise HTTPException(status_code=404, detail="Unknown category")
    return category_id


def _source_rows(conn, category_id: str) -> list[dict]:
    if category_id == cat.ADS_TRACKERS:
        rows = [dict(r) for r in conn.execute(
            "SELECT source, status, updated_at FROM blocklist_metadata ORDER BY source"
        ).fetchall()]
        # Rows are stored under the sanitized URL (no credentials or query string).
        configured = {blocklist_status.safe_source(url): url for url in config.BLOCKLIST_URLS}
        known = {r["source"] for r in rows}
        for key in configured:
            if key not in known:
                rows.append({"source": key, "status": None, "updated_at": None})
        return [
            {"url": r["source"], "licence": lists.community_licence(configured[r["source"]]),
             "ok": r["status"] == "ok" if r["status"] else None, "updated_at": r["updated_at"]}
            for r in rows
            if r["source"] in configured
        ]
    out = []
    for source in lists.SOURCES.get(category_id, []):
        row = conn.execute(
            "SELECT status, updated_at FROM blocklist_metadata WHERE source = ?",
            (blocklist_status.safe_source(source.url),)
        ).fetchone()
        out.append({
            "url": source.url, "licence": source.licence,
            "ok": (row["status"] == "ok") if row else None,
            "updated_at": row["updated_at"] if row else None,
        })
    return out


def _count(category_id: str) -> int:
    total = services.categories.count(category_id)
    if category_id == cat.ADS_TRACKERS:
        total += services.blocklists.count
    return total


@router.get("/dns/categories")
def list_categories():
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    with get_conn() as conn:
        choices = lists.household_choices(models.get_settings(conn))
        blocked = {
            r["block_category"]: r["n"] for r in conn.execute(
                """SELECT block_category, COUNT(*) AS n FROM traffic_logs
                   WHERE was_blocked = 1 AND block_category IS NOT NULL AND created_at >= ?
                   GROUP BY block_category""", (since,),
            ).fetchall()
        }
        overrides = {
            r["category"]: r["n"] for r in conn.execute(
                "SELECT category, COUNT(*) AS n FROM device_category_overrides GROUP BY category"
            ).fetchall()
        }
        categories_out = []
        for category_id in lists.ORDER:
            info = lists.INFO[category_id]
            categories_out.append({
                "id": category_id,
                "name": info["name"],
                "description": info["description"],
                "enabled": choices[category_id],
                "always_on": info["always_on"],
                "domain_count": _count(category_id),
                "sources": _source_rows(conn, category_id),
                "device_overrides_count": overrides.get(category_id, 0),
                "blocked_24h": blocked.get(category_id, 0),
            })
    return {"categories": categories_out}


@router.post("/dns/categories/update", dependencies=[Depends(require_token)])
def update_category_lists():
    with get_conn() as conn:
        wanted = services.categories.wanted(conn)
    with blocklist_status.updating():
        results = services.categories.update(wanted)
        with get_conn() as conn:
            # Sanitized errors plus per-source last_success_at, like the community list.
            results = blocklist_status.record_results(conn, results)
    total = sum(services.categories.count(c) for c in wanted)
    summary = summarize_update(results, total)
    summary["categories_updated"] = wanted
    return summary


@router.post("/dns/categories/{category_id}", dependencies=[Depends(require_token)])
def set_category(category_id: str, body: CategoryToggle):
    _known(category_id)
    if lists.INFO[category_id]["always_on"] and not body.enabled:
        raise HTTPException(
            status_code=400,
            detail="Malware and phishing protection is always on and can't be turned off.",
        )
    with get_conn() as conn:
        if not lists.INFO[category_id]["always_on"]:
            lists.save_household_choice(conn, category_id, body.enabled)
    return {"id": category_id, "enabled": True if lists.INFO[category_id]["always_on"]
            else body.enabled}


def _device_or_404(conn, device_id: int) -> None:
    if models.get_device(conn, device_id) is None:
        raise HTTPException(status_code=404, detail="Device not found")


@router.get("/devices/{device_id}/dns/categories")
def get_device_categories(device_id: PathId):
    with get_conn() as conn:
        _device_or_404(conn, device_id)
        choices = lists.household_choices(models.get_settings(conn))
        modes = lists.device_modes(conn, device_id)
    out = []
    for category_id in lists.ORDER:
        info = lists.INFO[category_id]
        mode = modes.get(category_id, "inherit") if not info["always_on"] else "inherit"
        effective = (True if info["always_on"]
                     else choices[category_id] if mode == "inherit" else mode == "on")
        out.append({
            "id": category_id, "name": info["name"], "always_on": info["always_on"],
            "household_enabled": choices[category_id], "mode": mode,
            "effective_enabled": effective,
        })
    return {"device_id": device_id, "categories": out}


@router.put("/devices/{device_id}/dns/categories/{category_id}",
            dependencies=[Depends(require_token)])
def set_device_category(device_id: PathId, category_id: str, body: DeviceCategoryMode):
    _known(category_id)
    if body.mode not in ("on", "off", "inherit"):
        raise HTTPException(status_code=400, detail="Mode must be 'on', 'off' or 'inherit'.")
    if lists.INFO[category_id]["always_on"]:
        raise HTTPException(
            status_code=400,
            detail="Malware and phishing protection is always on for every device.",
        )
    with get_conn() as conn:
        _device_or_404(conn, device_id)
        lists.set_device_mode(conn, device_id, category_id,
                              None if body.mode == "inherit" else body.mode)
    return {"device_id": device_id, "id": category_id, "mode": body.mode}


@router.delete("/devices/{device_id}/dns/categories/{category_id}",
               dependencies=[Depends(require_token)])
def clear_device_category(device_id: PathId, category_id: str):
    _known(category_id)
    with get_conn() as conn:
        _device_or_404(conn, device_id)
        lists.set_device_mode(conn, device_id, category_id, None)
    return {"device_id": device_id, "id": category_id, "mode": "inherit"}
