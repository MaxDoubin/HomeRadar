"""Appliance status, health, and the dashboard overview."""
from __future__ import annotations

from fastapi import APIRouter, Request

from backend import config, features
from backend import services
from backend.api.alert_routes import list_decorated_alerts
from backend.db import get_conn, models
from backend.maintenance import health_report, write_health
from backend.monitor import lan_access
from backend.monitor.blocklist_status import blocklist_status
from backend.monitor.household_grade import summary as grade_summary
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
        "security_grade": grade_summary(score["grade"]),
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


LIVE_ALERT_LIMIT = 25


def _is_simulated(device: dict) -> bool:
    return "demo" in (device.get("discovery_sources") or ())


def live_dashboard(conn) -> dict:
    """The part of the dashboard that changes minute to minute.

    Shared by GET /dashboard and the WebSocket snapshot. The dashboard lays each
    snapshot over its first /dashboard payload, so the two must carry the same
    status fields and the same alert decoration; building both from this one
    function is what keeps them from drifting apart.
    """
    devices = models.list_devices(conn)
    open_alert_count = models.count_open_alerts(conn)
    alerts = list_decorated_alerts(conn, unresolved_only=True, limit=LIVE_ALERT_LIMIT)
    traffic = models.traffic_summary(conn, hours=24)
    score = household_score(conn)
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
            # When this changes, Home and the Protection page ask again what to say about it.
            "lan_access": lan_access.state(),
            "demo_mode": config.DEMO_MODE_ENABLED,
            # Demo devices are in the list, so the dashboard says what is shown is not real.
            "simulated_household": config.DEMO_MODE_ENABLED and any(map(_is_simulated, devices)),
        },
        "blocklists": blocklist_state,
        "devices": devices,
        "alerts": alerts,
        "traffic": traffic,
        "features": features.live(conn),  # {feature: what it shows live}
    }


@router.get("/dashboard")
def get_dashboard():
    with get_conn() as conn:
        payload = live_dashboard(conn)
        payload["inventory"] = models.inventory_summary(conn)
    return payload
