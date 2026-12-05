"""Explainable trust scoring from identity, authorization, alerts, and behavior."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from backend.db import models
from backend.db.blockstats import THREAT, classify_block
from backend.monitor import habits
from backend.monitor.anomaly_detection import analyze_device


@dataclass(frozen=True)
class TrustResult:
    score: int
    reasons: list[str]
    factors: dict[str, int]
    # Full ordered breakdown including the explicit starting point; score is
    # clamp(sum(points)).
    factor_list: list[dict] = field(default_factory=list)
    computed_at: str = ""


BASE_SCORE = 50


def score_device(conn, device: dict) -> TrustResult:
    factors: dict[str, int] = {}

    if device.get("vendor") and device["vendor"] not in {"Unknown", "Private / randomized MAC"}:
        factors["recognized manufacturer"] = 8
    if device.get("device_type") != "unknown":
        factors["recognized device type"] = 7
    confidence = float(device.get("fingerprint_confidence") or 0)
    if confidence >= 0.75:
        factors["strong fingerprint"] = 5

    authorization = int(device.get("is_authorized") or 0)
    if authorization == 1:
        factors["household authorized"] = 15
    elif authorization == 2:
        factors["household blocked"] = -50

    variance = int(
        conn.execute(
            """SELECT COUNT(DISTINCT domain) FROM traffic_logs
               WHERE device_id = ? AND julianday(created_at) >= julianday('now', '-24 hours')""",
            (device["id"],),
        ).fetchone()[0]
    )
    # Only threat blocks (or unclassified blocks that classify_block deems
    # threats) count. Ad/tracker blocks and policy blocks (bedtime, paused
    # internet, custom list, quarantine, bypass) are not evidence of compromise.
    blocked = threats = 0
    for row in conn.execute(
        """SELECT domain, block_category,
                  COALESCE(SUM(was_blocked), 0) AS blocked,
                  COALESCE(SUM(CASE WHEN threat_level IN ('warning', 'critical') THEN 1 ELSE 0 END), 0)
                      AS threats
           FROM traffic_logs
           WHERE device_id = ? AND julianday(created_at) >= julianday('now', '-24 hours')
           GROUP BY domain, block_category""",
        (device["id"],),
    ).fetchall():
        if classify_block(row["block_category"], row["domain"]) == THREAT:
            blocked += int(row["blocked"])
            threats += int(row["threats"])
    if blocked:
        factors["blocked requests"] = -min(25, blocked * 3)
    if threats:
        factors["threat-intel matches"] = -min(35, threats * 7)
    if variance > 150:
        factors["unusually broad domain activity"] = -10

    alert_count = conn.execute(
        """SELECT COUNT(*) FROM alerts
           WHERE device_id = ? AND is_resolved = 0
             AND severity IN ('warning', 'critical')""",
        (device["id"],),
    ).fetchone()[0]
    if alert_count:
        factors["unresolved alerts"] = -min(20, alert_count * 4)
    if habits.unresolved_habit_alerts(conn, device["id"]):
        factors["out-of-character activity"] = -10
    elif authorization == 1 and not (blocked or threats or alert_count or variance > 150):
        factors["clean recent activity"] = 10

    findings = conn.execute(
        """SELECT severity, COUNT(*) AS count FROM exposure_findings
           WHERE device_id = ? AND is_resolved = 0 GROUP BY severity""",
        (device["id"],),
    ).fetchall()
    finding_penalty = sum(
        {"critical": 12, "warning": 5, "info": 1}.get(row["severity"], 1) * row["count"]
        for row in findings
    )
    if finding_penalty:
        factors["network exposure findings"] = -min(25, finding_penalty)

    factor_list = [{"label": "Starting point", "points": BASE_SCORE}] + [
        {"label": label, "points": points} for label, points in factors.items()
    ]
    score = max(0, min(100, sum(item["points"] for item in factor_list)))
    reasons = [f"{label}: {points:+d}" for label, points in factors.items()]
    return TrustResult(
        score,
        reasons or ["No behavior history yet"],
        factors,
        factor_list,
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


def refresh_device_trust(conn, device_id: int) -> TrustResult | None:
    """Compute one trust result and persist score, factors and timestamp."""
    device = models.get_device(conn, device_id)
    if device is None:
        return None
    result = score_device(conn, device)
    models.set_trust_score(conn, device_id, result.score, "; ".join(result.reasons))
    conn.execute(
        "UPDATE devices SET trust_factors = ?, trust_computed_at = ? WHERE id = ?",
        (json.dumps(result.factor_list), result.computed_at, device_id),
    )
    return result


def backfill_missing_trust(conn) -> int:
    rows = conn.execute(
        "SELECT id FROM devices WHERE trust_factors IS NULL OR trust_factors IN ('', '[]')"
    ).fetchall()
    for row in rows:
        refresh_device_trust(conn, row["id"])
    return len(rows)


def recalculate_all(conn) -> list[dict]:
    updates = []
    for device in models.list_devices(conn):
        anomalies = analyze_device(conn, device["id"])
        result = refresh_device_trust(conn, device["id"]) or score_device(conn, device)
        updates.append(
            {
                "device_id": device["id"],
                "score": result.score,
                "reasons": result.reasons,
                "factors": result.factors,
                "factor_list": result.factor_list,
                "anomalies": [anomaly.__dict__ for anomaly in anomalies],
            }
        )
    return updates


def household_score(conn) -> dict:
    devices = models.list_devices(conn)
    if not devices:
        return {"score": 100, "device_average": 100, "alert_penalty": 0}
    device_average = round(sum(device["trust_score"] for device in devices) / len(devices))
    open_alerts = models.list_alerts(conn, unresolved_only=True)
    severity_weights = {"info": 1, "warning": 4, "critical": 10}
    alert_penalty = min(35, sum(severity_weights.get(alert["severity"], 2) for alert in open_alerts))
    return {
        "score": max(0, min(100, device_average - alert_penalty)),
        "device_average": device_average,
        "alert_penalty": alert_penalty,
    }
