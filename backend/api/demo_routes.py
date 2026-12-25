"""Demo mode: synthetic security events for live demonstrations."""
from __future__ import annotations

import ipaddress
import random

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException

from backend import config
from backend.api.deps import require_token
from backend.db import get_conn, models
from backend.db.blockstats import SIMULATED_REASONS
from backend.discovery.scan_runner import create_new_device_alert
from backend.dns import categories
from backend.insights.demo_household import label_events, last_event_id
from backend.insights.naming import display_names
from backend.monitor import habits
from backend.monitor.traffic_analyzer import deauth_description
from backend.monitor.trust_scoring import refresh_device_trust

# Malware retries: one stopped attempt would only move the score by 3 points.
MALICIOUS_ATTEMPTS = 3
# RFC 2606 example names: they never exist.
DEMO_DANGEROUS_SITES = ("free-prizes.example", "account-check.example", "video-player-update.example")

router = APIRouter(tags=["Demo"])


class DemoAttackRequest(BaseModel):
    kind: str = Field(default="deauth", pattern="^(deauth|malicious_dns|new_device|night_upload)$")


@router.post(
    "/demo/simulate-attack",
    summary="Inject one labelled synthetic security event",
    dependencies=[Depends(require_token)],
)
def simulate_demo_attack(request: DemoAttackRequest):
    """Injects one clearly-labeled synthetic security event through the same
    create_alert/log_traffic code paths a real detection would use, so a demo
    audience sees the exact dashboard experience a genuine attack produces --
    without needing real attack traffic. Only available when the operator has
    explicitly set HOMERADAR_DEMO_MODE=true; a real appliance should never be
    able to fabricate its own alerts."""
    if not config.DEMO_MODE_ENABLED:
        raise HTTPException(status_code=404, detail="Not found")
    with get_conn() as conn:
        device = conn.execute(
            "SELECT id, ip, mac FROM devices WHERE ip IS NOT NULL ORDER BY last_seen DESC, id DESC LIMIT 1"
        ).fetchone()
        device_id = device["id"] if device else None
        habits_payload = None
        before = last_event_id(conn)
        alert_id: int | None

        if request.kind == "new_device":
            alert_id, device_id = _simulate_new_device(conn, device["ip"] if device else None)
        elif request.kind == "night_upload":
            existing = conn.execute(
                "SELECT ip FROM devices WHERE mac = ?", (habits.DEMO_CAMERA_MAC,)
            ).fetchone()
            ip = existing["ip"] if existing and existing["ip"] else _demo_free_ip(conn, device["ip"] if device else None)
            camera, result, alert_id = habits.simulate_night_upload(conn, ip)
            device_id = camera["id"]
            habits_payload = {
                "score": result.score if result else None,
                "explanation": habits.describe(camera, result) if result and result.is_anomaly else None,
                "typical_active_hours": habits.profile(conn, device_id)["typical_active_hours"],
            }
        elif request.kind == "malicious_dns":
            # The same alert the DNS filter raises for a listed website. Home Radar blocks
            # by refusing the lookup, so the target is a name, never an address.
            site = random.choice(DEMO_DANGEROUS_SITES)
            for _ in range(MALICIOUS_ATTEMPTS):
                models.log_traffic(
                    conn,
                    device_id=device_id,
                    domain=site,
                    was_blocked=True,
                    threat_level="critical",
                    threat_reason=SIMULATED_REASONS[1],
                    query_type="A",
                    block_category=categories.THREAT,
                )
            source = display_names(conn, [device_id]).get(device_id or 0, "A device on your network")
            alert_id = models.create_alert(
                conn,
                device_id=device_id,
                severity="critical",
                title=f"Blocked a dangerous website: {site}",
                description=(
                    f"{source} tried to reach {site}, which is on a list of known malware, "
                    "phishing or scam sites. Home Radar blocked it, so nothing was loaded. "
                    "(Simulated for demonstration -- no real threat-intel lookup "
                    "was performed.)"
                ),
            )
        else:
            # Network-level: the transmitter address of a deauth frame is spoofable,
            # so no single device is blamed.
            alert_id = models.create_alert(
                conn,
                device_id=None,
                severity="warning",
                title="Many Wi-Fi disconnect frames seen",
                description=(
                    f"{deauth_description(34, 34, True)} (Simulated for demonstration.)"
                ),
                alert_key="wifi-deauth",
            )
        if device_id:
            # Same scorer as a real detection. Simulated alerts never count against a
            # device, but the stopped connections logged above do.
            refresh_device_trust(conn, device_id)
        label_events(conn, before)
        alert = conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        return {
            "alert_id": alert_id,
            "kind": request.kind,
            "alert": dict(alert) if alert else None,
            "device": models.get_device(conn, device_id) if device_id else None,
            "habits": habits_payload,
        }


def _demo_free_ip(conn, near_ip: str | None) -> str:
    """An unused address in the same private /24 as the household's devices."""
    try:
        network = ipaddress.ip_network(f"{near_ip}/24", strict=False)
        if not network.is_private:
            raise ValueError(near_ip)
    except ValueError:
        network = ipaddress.ip_network("192.168.1.0/24")
    taken = {row["ip"] for row in conn.execute("SELECT ip FROM devices").fetchall()}
    free = [str(host) for host in network.hosts() if str(host) not in taken and host.packed[-1] >= 20]
    return random.choice(free) if free else str(network.network_address + 200)


def _simulate_new_device(conn, near_ip: str | None) -> tuple[int, int]:
    """Add an unrecognized smart-plug-style device in the same /24 as the
    household's other devices and raise the same alert a real scan would."""
    ip = _demo_free_ip(conn, near_ip)
    # 24:0A:C4 is an Espressif OUI, the chip inside many cheap smart plugs and bulbs.
    mac = "24:0A:C4:" + ":".join(f"{random.randint(0, 255):02X}" for _ in range(3))
    info = {
        "mac": mac,
        "ip": ip,
        "hostname": None,
        "vendor": "Espressif",
        "model": None,
        "device_type": "iot_device",
        "confidence": 0.62,
    }
    device_id = models.upsert_device(
        conn,
        mac=mac,
        ip=ip,
        hostname=None,
        vendor="Espressif",
        device_type="iot_device",
        confidence=0.62,
        discovery_sources=["demo"],
    )
    alert_id = create_new_device_alert(
        conn, device_id, info, note="(Simulated for demonstration.)"
    )
    return alert_id, device_id
