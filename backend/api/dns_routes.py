"""DNS filtering: blocklist status and updates, resolver stats, and the cache."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend import services
from backend.api.deps import require_token
from backend.db import get_conn
from backend.dns.blocklists import record_update_results, summarize_update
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
    return {"domain_count": blocklists.count, "path": str(blocklists.path), "sources": sources}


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
    results = blocklists.update()
    with get_conn() as conn:
        record_update_results(conn, results)
    summary = summarize_update(results, blocklists.count)
    for source in summary["sources"]:
        # Older dashboard builds read source/status/error.
        source["source"] = source["url"]
        source["status"] = "ok" if source["ok"] else "error"
        source["error"] = source["error_friendly"]
    return summary
