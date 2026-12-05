"""Appliance status, health, and the dashboard overview."""
from __future__ import annotations

from fastapi import APIRouter, Request

from backend import config
from backend import services
from backend.db import get_conn, models
from backend.maintenance import health_report, write_health
from backend.monitor.trust_scoring import household_score
from backend.services import blocklists

router = APIRouter()


@router.get("/status")
def get_status(request: Request):
    if not getattr(request.state, "homeradar_trusted", False):
        # Unpaired remote callers learn liveness, not household details.
        return {"status": "ok", "dns_enabled": config.DNS_ENABLED}
    with get_conn() as conn:
        devices = models.list_devices(conn)
        open_alert_count = models.count_open_alerts(conn)
        score = household_score(conn)
    return {
        "device_count": len(devices),
        "open_alert_count": open_alert_count,
        "security_score": score["score"],
        "dns_enabled": config.DNS_ENABLED,
        "blocklist_domains": blocklists.count,
    }


@router.get("/health")
def get_health(request: Request):
    with get_conn() as conn:
        report = health_report(conn)
        write = write_health(conn)  # Group F: write probe (REL-06)
    if report.get("database"):
        report["database"] = str(report["database"]).splitlines()[0][:200]
    report["write"] = write
    if not write["writable"]:
        report["status"] = "degraded"
        report["warnings"].append("the database could not be written to; new activity is not being recorded")
    proxy = services.dns_proxy
    failure = getattr(proxy, "failure", None) if proxy is not None else None
    if config.DNS_ENABLED and failure:
        # Stay HTTP 200 so container healthchecks don't restart-loop on a port
        # conflict that a restart can't fix; the status field carries the problem.
        report["status"] = "degraded"
        report["warnings"].append(failure)
        report["dns"]["listening"] = False
    elif config.DNS_ENABLED and proxy is not None:
        report["dns"]["listening"] = True
    if not getattr(request.state, "homeradar_trusted", False):
        return {
            "status": report["status"],
            "database": report["database"],
            "dns": {"enabled": report["dns"]["enabled"], "listening": report["dns"].get("listening")},
        }
    return report


@router.get("/dashboard")
def get_dashboard():
    with get_conn() as conn:
        devices = models.list_devices(conn)
        open_alert_count = models.count_open_alerts(conn)
        alerts = models.list_alerts(conn, unresolved_only=True, limit=25)
        traffic = models.traffic_summary(conn, hours=24)
        score = household_score(conn)
        inventory = models.inventory_summary(conn)
    return {
        "status": {
            "device_count": len(devices),
            "open_alert_count": open_alert_count,
            "security_score": score["score"],
            "dns_enabled": config.DNS_ENABLED,
            "blocklist_domains": blocklists.count,
        },
        "devices": devices,
        "alerts": alerts,
        "traffic": traffic,
        "inventory": inventory,
    }
