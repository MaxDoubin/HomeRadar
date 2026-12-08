"""Appliance status, health, and the dashboard overview."""
from __future__ import annotations

from fastapi import APIRouter

from backend import config
from backend import services
from backend.db import get_conn, models
from backend.maintenance import health_report
from backend.monitor.blocklist_status import blocklist_status
from backend.monitor.household_grade import summary as grade_summary
from backend.monitor.trust_scoring import household_score
from backend.services import blocklists

router = APIRouter()


@router.get("/status")
def get_status():
    with get_conn() as conn:
        devices = models.list_devices(conn)
        open_alerts = models.list_alerts(conn, unresolved_only=True)
        score = household_score(conn)
    return {
        "device_count": len(devices),
        "open_alert_count": len(open_alerts),
        "security_score": score["score"],
        "security_grade": grade_summary(score["grade"]),
        "dns_enabled": config.DNS_ENABLED,
        "blocklist_domains": blocklists.count,
    }


@router.get("/health")
def get_health():
    with get_conn() as conn:
        report = health_report(conn)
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
    return report


@router.get("/dashboard")
def get_dashboard():
    with get_conn() as conn:
        devices = models.list_devices(conn)
        alerts = models.list_alerts(conn, unresolved_only=True)
        traffic = models.traffic_summary(conn, hours=24)
        score = household_score(conn)
        inventory = models.inventory_summary(conn)
        blocklist_state = blocklist_status(conn)
    return {
        "status": {
            "device_count": len(devices),
            "open_alert_count": len(alerts),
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
        "alerts": alerts[:25],
        "traffic": traffic,
        "inventory": inventory,
    }
