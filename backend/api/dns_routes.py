"""DNS filtering: blocklist status and updates, resolver stats, and the cache."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend import config, services
from backend.api.deps import require_token
from backend.db import get_conn
from backend.dns.blocklists import summarize_update
from backend.monitor import blocklist_status as bl_status
from backend.services import blocklists

router = APIRouter(tags=["DNS protection"])


@router.get("/blocklists", summary="Blocklist sources, sizes and last update")
def get_blocklist_status():
    with get_conn() as conn:
        sources = [
            dict(row) for row in conn.execute(
                "SELECT * FROM blocklist_metadata ORDER BY source"
            ).fetchall()
        ]
        status = bl_status.blocklist_status(conn)
    return {
        "domain_count": blocklists.count,
        "sources": sources,
        # Added fields: how the lists are kept fresh and how the last attempt went.
        "auto_update": config.BLOCKLIST_AUTO_UPDATE,
        "update_interval_hours": config.BLOCKLIST_UPDATE_HOURS,
        "last_update": blocklists.last_update,
        "next_update_at": blocklists.next_update_at,
        "next_retry_at": blocklists.next_retry_at,
        # One explicit state (never_downloaded / updating / ready / failed) plus detail.
        "status": status,
    }


@router.get("/dns/stats", summary="DNS proxy query, block and cache counters")
def get_dns_stats():
    if services.dns_proxy is None:
        return {"running": False, "cache": {}, "upstreams": {}}
    return {"running": True, **services.dns_proxy.stats()}


@router.post("/dns/cache/clear", summary="Flush the DNS proxy cache", dependencies=[Depends(require_token)])
def clear_dns_cache():
    if services.dns_proxy is None:
        raise HTTPException(status_code=503, detail="DNS proxy is not running")
    services.dns_proxy.cache.clear()
    return {"cleared": True, "cache": services.dns_proxy.cache.stats()}


@router.post(
    "/blocklists/update",
    summary="Download fresh blocklists now",
    dependencies=[Depends(require_token)],
)
def update_blocklists():
    with bl_status.updating():
        try:
            results = blocklists.update()
        except Exception as exc:
            with get_conn() as conn:
                bl_status.record_failure(conn, list(config.BLOCKLIST_URLS), exc)
            raise
        with get_conn() as conn:
            results = bl_status.record_results(conn, results)
    with get_conn() as conn:
        status = bl_status.blocklist_status(conn)
    summary = summarize_update(results, blocklists.count)
    for source in summary["sources"]:
        # Older dashboard builds read source/status/error.
        source["source"] = source["url"]
        source["status"] = "ok" if source["ok"] else "error"
        source["error"] = source["error_friendly"]
    summary["status"] = status
    return summary
