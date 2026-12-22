"""REST API for inventory, security operations, traffic, settings, and digests.

Each area of the API lives in its own ``*_routes`` module with its own
``APIRouter``; shared dependencies live in ``backend.api.deps``. This module
only combines those routers into the single ``router`` that ``backend.main``
mounts.

FastAPI matches routes in registration order, so the include order below is
part of the API's behaviour: it reproduces the order the endpoints were
originally declared in. Add new routers at the end, and only move one if its
paths must deliberately win over another router's.
"""
from __future__ import annotations

from fastapi import APIRouter

from backend.api import (
    alert_routes,
    quarantine_routes,
    backup_routes,
    bypass_routes,
    category_routes,
    demo_routes,
    device_routes,
    digest_routes,
    email_routes,
    essential_routes,
    family_routes,
    dns_routes,
    pairing_routes,
    scores_routes,
    privacy_routes,
    protection_status_routes,
    health_routes,
    router_checkup_routes,
    safesearch_routes,
    protection_routes,
    scan_routes,
    settings_routes,
    system_routes,
    threat_intel_routes,
    timeline_routes,
    traffic_routes,
    trust_routes,
)

router = APIRouter()

router.include_router(system_routes.router, tags=["System"])  # /status, /health, /dashboard
router.include_router(device_routes.router)  # /devices/..., /habits/summary, /inventory/summary
router.include_router(alert_routes.router, tags=["Alerts"])  # /alerts
router.include_router(traffic_routes.router)  # /traffic
router.include_router(trust_routes.router)  # /trust/recalculate, /findings, /audit
router.include_router(dns_routes.router)  # /blocklists, /dns
router.include_router(threat_intel_routes.router)  # /threat-intel/cisa-kev
router.include_router(settings_routes.router, tags=["Settings"])  # /settings, /setup
router.include_router(backup_routes.router)  # /backups
router.include_router(digest_routes.router)  # /digest
router.include_router(scan_routes.router)  # /scan
router.include_router(pairing_routes.router)  # /pair
router.include_router(demo_routes.router)  # /demo/simulate-attack
router.include_router(scores_routes.router)  # /scores/household
router.include_router(protection_status_routes.router)  # /protection/...
router.include_router(health_routes.router)  # /internet-health/...
router.include_router(router_checkup_routes.router)  # /router-checkup
router.include_router(privacy_routes.router)  # /privacy/...
router.include_router(safesearch_routes.router)  # /dns/safesearch, /devices/{id}/dns/safesearch
router.include_router(bypass_routes.router)  # /dns/bypass
router.include_router(protection_routes.router)  # /dns/check, /dns/allow
router.include_router(category_routes.router)  # /dns/categories, /devices/{id}/dns/categories
router.include_router(email_routes.router)  # /settings/email, /settings/digest-schedule
router.include_router(timeline_routes.router)  # /timeline, /timeline/weekly-summary, /impact
router.include_router(quarantine_routes.router)  # Group C: family: quarantine + guest passes

router.include_router(family_routes.router)  # /people, /devices/{id}/pause
router.include_router(essential_routes.router)  # /dns/always-reachable
