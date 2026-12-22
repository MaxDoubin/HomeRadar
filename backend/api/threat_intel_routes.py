"""Threat intelligence: the CISA Known Exploited Vulnerabilities catalog."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from backend import config
from backend.api.deps import logger, require_token
from backend.db import get_conn
from backend.monitor.cisa_kev import search_catalog, update_catalog

router = APIRouter(tags=["Security"])


@router.get("/threat-intel/cisa-kev", summary="Status of the CISA Known Exploited Vulnerabilities feed")
def get_cisa_kev(query: str = Query("", max_length=200), limit: int = Query(100, ge=1, le=500)):
    with get_conn() as conn:
        return search_catalog(conn, query=query, limit=limit)


@router.post(
    "/threat-intel/cisa-kev/update",
    summary="Refresh the CISA KEV feed now",
    dependencies=[Depends(require_token)],
)
def refresh_cisa_kev():
    try:
        with get_conn() as conn:
            count = update_catalog(conn)
        return {"records": count, "source": config.CISA_KEV_URL}
    except Exception as exc:
        logger.warning("CISA KEV update failed: %s", exc)
        return JSONResponse(
            status_code=502,
            content={
                "detail": (
                    "Couldn't reach cisa.gov to update the vulnerability catalog. "
                    "Check the internet connection and try again."
                ),
                "error_detail": type(exc).__name__,
            },
        )
