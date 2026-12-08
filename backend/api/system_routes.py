"""Appliance status, health, and the dashboard overview."""
from __future__ import annotations

from fastapi import APIRouter, Request

from backend import config
from backend import services
from backend.db import get_conn, models
from backend.maintenance import health_report, write_health
from backend.monitor.blocklist_status import blocklist_status
from backend.monitor.household_grade import summary as grade_summary
from backend.monitor.trust_scoring import household_score
from backend.services import blocklists

router = APIRouter(tags=["System"])


@router.get("/status", summary="Device, alert and security-score overview (public)")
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
        "security_grade": grade_summary(score["grade"]),
        "dns_enabled": config.DNS_ENABLED,
        "blocklist_domains": blocklists.count,
    }


@router.get("/health", summary="Minimal health probe for uptime monitors")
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
    status = getattr(proxy, "listener_status", None)
    if config.DNS_ENABLED and callable(status):
        # udp/tcp: "listening" | "retrying" | "stopped", plus how often it re-bound.
        report["dns"]["listener"] = status()
    if not getattr(request.state, "homeradar_trusted", False):
        return {
            "status": report["status"],
            "database": report["database"],
            "dns": {"enabled": report["dns"]["enabled"], "listening": report["dns"].get("listening")},
        }
    return report


@router.get("/dashboard", summary="Aggregated home-screen payload for the dashboard")
def get_dashboard():
    with get_conn() as conn:
        devices = models.list_devices(conn)
        open_alert_count = models.count_open_alerts(conn)
        alerts = models.list_alerts(conn, unresolved_only=True, limit=25)
        traffic = models.traffic_summary(conn, hours=24)
        score = household_score(conn)
        inventory = models.inventory_summary(conn)
        blocklist_state = blocklist_status(conn)
    return {
        "status": {
            "device_count": len(devices),
            "open_alert_count": open_alert_count,
            "security_score": score["score"],
            "security_grade": grade_summary(score["grade"]),
            "dns_enabled": config.DNS_ENABLED,
            "blocklist_domains": blocklists.count,
            "blocklist_status": blocklist_state["state"],
            "threats_blocked": traffic["threats_blocked"],
            "trackers_blocked": traffic["trackers_blocked"],
            "other_blocked": traffic["other_blocked"],
        },
        "blocklists": blocklist_state,
        "devices": devices,
        "alerts": alerts,
        "traffic": traffic,
        "inventory": inventory,
    }
