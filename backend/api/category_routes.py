"""Category blocking: household switches, per-device overrides and list updates."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend import category_choices, config, services
from backend.activity import record_event
from backend.api.deps import PathId, require_token
from backend.db import get_conn, models
from backend.dns import categories as cat
from backend.dns import category_lists as lists
from backend.dns.blocklists import summarize_update
from backend.monitor import blocklist_status
from backend.protection import is_blocking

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


def list_state(category_id: str) -> str:
    """How complete this category's list is, so the dashboard never overstates it.

    ``ready``           the full list has been downloaded
    ``starter``         only the short built-in list so far; the full one is not here yet
    ``not_downloaded``  nothing to block with until the first download
    ``built_in``        there is no list to download, only the built-in one
    """
    if category_id == cat.ADS_TRACKERS:
        downloadable, downloaded = bool(config.BLOCKLIST_URLS), services.blocklists.count
    else:
        downloadable = bool(lists.SOURCES.get(category_id))
        downloaded = services.categories.downloaded_count(category_id)
    if downloaded:
        return "ready"
    if not _count(category_id):
        return "not_downloaded"
    return "starter" if downloadable else "built_in"


def fetch_missing_lists() -> None:
    """Hurry the background download when something now blocked has no full list yet.

    Without this a parent's choice would work with the short built-in list only until the
    hourly check. Call it after the choice has been committed.
    """
    with get_conn() as conn:
        wanted = [cat.ADS_TRACKERS, *services.categories.wanted(conn)]
    if any(list_state(category) in ("starter", "not_downloaded") for category in wanted):
        services.list_downloads.wake()


def record_choice(
    conn, category_ids: Sequence[str], who: str, mode: str | None, *,
    device_id: int | None = None, person_id: int | None = None,
) -> None:
    """One plain timeline line. The dashboard translates these (lib/backendText.js)."""
    if len(category_ids) == 1:
        name = lists.INFO[category_ids[0]]["name"]
        detail = {
            "on": f"{name} is now blocked for {who}",
            "off": f"{name} is now allowed for {who}",
            None: f"{name} for {who} is back to the usual setting",
        }[mode]
    else:
        detail = f"What to block was changed for {who}"
    meta: dict = {"setting": "categories", "categories": list(category_ids)}
    if person_id is not None:
        meta["person_id"] = person_id
    record_event(conn, "protection_changed", detail, device_id=device_id, meta=meta)


@router.get("/dns/categories", summary="Kinds of websites that can be blocked, for the home")
def list_categories():
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    marks = ",".join("?" * len(lists.ORDER))
    with get_conn() as conn:
        choices = lists.household_choices(models.get_settings(conn))
        blocked = {
            r["block_category"]: r["n"] for r in conn.execute(
                # "+" keeps SQLite off the was_blocked index, which would read every blocked
                # row of the last month instead of the last day's rows per category.
                f"""SELECT block_category, COUNT(*) AS n FROM traffic_logs
                    WHERE +was_blocked = 1 AND block_category IN ({marks}) AND created_at >= ?
                    GROUP BY block_category""",  # nosec B608
                (*lists.ORDER, since),
            ).fetchall()
        }
        overrides, people = category_choices.overview(conn)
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
                "list_state": list_state(category_id),
                "device_overrides_count": overrides.get(category_id, 0),
                "people_count": len(people.get(category_id, [])),
                "people": people.get(category_id, []),
                "blocked_24h": blocked.get(category_id, 0),
            })
    return {"categories": categories_out, "protection_on": is_blocking(services.dns_proxy)}


@router.post("/dns/categories/update", summary="Download the category lists in use now", dependencies=[Depends(require_token)])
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


@router.post(
    "/dns/categories/{category_id}",
    summary="Block or stop blocking one kind of website for the home",
    dependencies=[Depends(require_token)],
)
def set_category(category_id: str, body: CategoryToggle):
    _known(category_id)
    if lists.INFO[category_id]["always_on"] and not body.enabled:
        raise HTTPException(
            status_code=400,
            detail="Malware and phishing protection is always on and can't be turned off.",
        )
    with get_conn() as conn:
        if not lists.INFO[category_id]["always_on"]:
            before = lists.save_household_choice(conn, category_id, body.enabled)
            if before != body.enabled:
                record_choice(
                    conn, [category_id], "everyone at home", "on" if body.enabled else "off"
                )
    if body.enabled:
        fetch_missing_lists()
    return {"id": category_id, "enabled": True if lists.INFO[category_id]["always_on"]
            else body.enabled}


def _device_or_404(conn, device_id: int) -> dict:
    device = models.get_device(conn, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return device


@router.get(
    "/devices/{device_id}/dns/categories", summary="What one device blocks and whose choice it is"
)
def get_device_categories(device_id: PathId):
    """``mode`` is the device's own choice; ``inherit`` follows ``person`` when the device
    belongs to someone with a choice in that category, and the household otherwise."""
    with get_conn() as conn:
        device = _device_or_404(conn, device_id)
        choices = lists.household_choices(models.get_settings(conn))
        modes = category_choices.own_modes(conn, device_id)
        person = None
        if device.get("person_id") is not None:
            row = conn.execute(
                "SELECT id, name FROM people WHERE id = ?", (device["person_id"],)
            ).fetchone()
            person = row and {
                "id": row["id"], "name": row["name"],
                "choices": category_choices.person_modes(conn, row["id"]),
            }
    theirs = person["choices"] if person else {}
    out = []
    for category_id in lists.ORDER:
        info = lists.INFO[category_id]
        chosen = modes.get(category_id) or theirs.get(category_id)
        out.append({
            "id": category_id, "name": info["name"], "always_on": info["always_on"],
            "household_enabled": choices[category_id],
            "mode": modes.get(category_id, "inherit"),
            "effective_enabled": info["always_on"]
            or (choices[category_id] if chosen is None else chosen == "on"),
            "list_state": list_state(category_id),
        })
    return {
        "device_id": device_id, "categories": out, "person": person,
        "protection_on": is_blocking(services.dns_proxy),
    }


def _save_device_choice(device_id: int, category_id: str, mode: str | None) -> dict:
    with get_conn() as conn:
        device = _device_or_404(conn, device_id)
        before = category_choices.own_modes(conn, device_id).get(category_id)
        category_choices.set_device_mode(conn, device_id, category_id, mode)
        if before != mode:
            record_choice(
                conn, [category_id], device.get("display_name") or "one device", mode,
                device_id=device_id,
            )
    if mode == "on":
        fetch_missing_lists()
    return {"device_id": device_id, "id": category_id, "mode": mode or "inherit"}


@router.put(
    "/devices/{device_id}/dns/categories/{category_id}",
    summary="Block, allow or follow the usual setting for one device",
    dependencies=[Depends(require_token)],
)
def set_device_category(device_id: PathId, category_id: str, body: DeviceCategoryMode):
    _known(category_id)
    if body.mode not in ("on", "off", "inherit"):
        raise HTTPException(status_code=400, detail="Mode must be 'on', 'off' or 'inherit'.")
    if lists.INFO[category_id]["always_on"]:
        raise HTTPException(
            status_code=400,
            detail="Malware and phishing protection is always on for every device.",
        )
    return _save_device_choice(
        device_id, category_id, None if body.mode == "inherit" else body.mode
    )


@router.delete(
    "/devices/{device_id}/dns/categories/{category_id}",
    summary="Forget one device's own choice",
    dependencies=[Depends(require_token)],
)
def clear_device_category(device_id: PathId, category_id: str):
    _known(category_id)
    return _save_device_choice(device_id, category_id, None)
