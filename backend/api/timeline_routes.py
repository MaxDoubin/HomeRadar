"""Activity timeline, weekly summary and lifetime impact numbers."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend import timeline
from backend.api.deps import RowId
from backend.db import get_conn

router = APIRouter(tags=["Timeline"])


@router.get("/timeline", summary="Paged household activity timeline")
def get_timeline(
    limit: int = Query(timeline.DEFAULT_LIMIT, ge=1, le=timeline.MAX_LIMIT),
    before: str | None = Query(None, description="Cursor: items older than this"),
    after: str | None = Query(None, description="Cursor: items newer than this"),
    kind: str | None = Query(None, description="Comma-separated kinds or groups"),
    device_id: RowId | None = None,
    person_id: RowId | None = None,
    since: str | None = None,
    until: str | None = None,
):
    try:
        with get_conn() as conn:
            return timeline.get_timeline(
                conn, limit=limit, before=before, after=after, kind=kind,
                device_id=device_id, person_id=person_id, since=since, until=until,
            )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/timeline/weekly-summary", summary="Summary of the past week's activity")
def get_weekly_summary(format: str = Query("json", pattern="^(json|text)$")):
    with get_conn() as conn:
        summary = timeline.weekly_summary(conn)
    if format == "text":
        return {**summary, "text": timeline.render_weekly_summary_text(summary)}
    return summary


@router.get("/impact", summary="What Home Radar has blocked and protected so far")
def get_impact():
    with get_conn() as conn:
        return timeline.impact_summary(conn)
