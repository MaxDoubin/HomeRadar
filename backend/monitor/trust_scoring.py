"""Explainable trust scoring from identity, authorization, alerts, and behavior."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from backend.db import models
from backend.db.blockstats import THREAT, classify_block
from backend.db.timeutil import cutoff_iso
from backend.monitor import habits
from backend.monitor.anomaly_detection import analyze_device


@dataclass(frozen=True)
class TrustResult:
    score: int
    reasons: list[str]
    factors: dict[str, int]
    # Full ordered breakdown including the explicit starting point; score is
    # clamp(sum(points)). Each item: label, points, kind, detail, action.
    factor_list: list[dict] = field(default_factory=list)
    computed_at: str = ""
    status: str = "unreviewed"
    identification: dict = field(default_factory=dict)
    status_action: str | None = None


BASE_SCORE = 100
REVIEW_ACTION = "Review this device and tap Trust if it is yours"
_SIMULATED = "%Simulated for demonstration%"


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many.format(n=n)


def score_device(conn, device: dict) -> TrustResult:
    """Device HEALTH: starts at 100, deducts only for evidenced, fixable issues.

    Status (trusted/blocked/...) and identification are reported separately and
    never change the number.
    """
    device_id = device["id"]
    authorization = int(device.get("is_authorized") or 0)
    deductions: list[dict] = []

    def deduct(label: str, points: int, detail: str, action: str | None) -> None:
        deductions.append(
            {"label": label, "points": -abs(points), "kind": "deduction",
             "detail": detail, "action": action}
        )

    # Only threat blocks count. Ad/tracker blocks and policy blocks (bedtime,
    # paused internet, custom list, quarantine, bypass) are not compromise evidence,
    # so they also do not count toward "broad network activity".
    blocked = hits = 0
    active_domains: set[str] = set()
    for row in conn.execute(
        """SELECT domain, block_category,
                  COALESCE(SUM(was_blocked), 0) AS blocked,
                  COUNT(*) - COALESCE(SUM(was_blocked), 0) AS allowed,
                  COALESCE(SUM(CASE WHEN COALESCE(was_blocked, 0) = 0
                                    AND threat_level IN ('warning', 'critical')
                               THEN 1 ELSE 0 END), 0) AS hits
           FROM traffic_logs
           WHERE device_id = ? AND created_at >= ?
           GROUP BY domain, block_category""",
        (device_id, cutoff_iso(hours=24)),
    ).fetchall():
        is_threat = classify_block(row["block_category"], row["domain"]) == THREAT
        if int(row["allowed"]) > 0 or (is_threat and int(row["blocked"]) > 0):
            if row["domain"] is not None:
                active_domains.add(row["domain"])
        if is_threat:
            blocked += int(row["blocked"])
            hits += int(row["hits"])
    variance = len(active_domains)
    if blocked:
        deduct(
            f"Blocked from known malware sites {blocked} "
            + _plural(blocked, "time", "times"),
            min(25, blocked * 3),
            f"In the last 24 hours this device tried to reach known malicious sites {blocked} "
            + _plural(blocked, "time; Home Radar stopped it.", "times; Home Radar stopped each attempt."),
            "Check what is running on this device and scan it for malware.",
        )
    if hits:
        deduct(
            f"Contacted flagged sites {hits} " + _plural(hits, "time", "times"),
            min(35, hits * 7),
            f"Threat intelligence flagged {hits} " + _plural(hits, "lookup", "lookups")
            + " from this device in the last 24 hours.",
            "Check recent activity on this device and consider blocking it until it is clean.",
        )
    if variance > 150:
        deduct(
            "Unusually broad network activity", 10,
            f"This device contacted {variance} different domains in 24 hours.",
            "Check for unfamiliar apps or browser extensions.",
        )

    alert_rows = conn.execute(
        """SELECT severity, title FROM alerts
           WHERE device_id = ? AND is_resolved = 0
             AND severity IN ('warning', 'critical')
             AND title <> 'New device connected'
             AND description NOT LIKE ?""",
        (device_id, _SIMULATED),
    ).fetchall()
    habit_prefix = habits.ALERT_TITLE_PREFIX
    alert_count = sum(1 for r in alert_rows if not r["title"].startswith(habit_prefix))
    habit_open = sum(1 for r in alert_rows if r["title"].startswith(habit_prefix))
    if alert_count:
        deduct(
            "Open security alert" + ("" if alert_count == 1 else f"s ({alert_count})"),
            min(30, alert_count * 10),
            f"{alert_count} unresolved " + _plural(alert_count, "alert", "alerts")
            + " about this device.",
            "Open the alerts, follow the advice, then mark them resolved.",
        )
    if habit_open:
        deduct(
            "Out-of-character activity", 10,
            "This device is behaving differently from its usual daily pattern.",
            "Confirm the activity is expected, then resolve the alert.",
        )

    findings = conn.execute(
        """SELECT severity, title, recommendation FROM exposure_findings
           WHERE device_id = ? AND is_resolved = 0 AND severity IN ('critical', 'warning')
           ORDER BY CASE severity WHEN 'critical' THEN 0 ELSE 1 END, id""",
        (device_id,),
    ).fetchall()
    critical_findings = sum(1 for f in findings if f["severity"] == "critical")
    if findings:
        penalty = sum(12 if f["severity"] == "critical" else 5 for f in findings)
        titles = [f["title"] for f in findings]
        first = titles[0]
        if first[1:2].islower():  # "Telnet ..." reads on in lower case; "SMB ..." stays
            first = first[:1].lower() + first[1:]
        deduct(
            f"Network exposure: {first}"
            if len(findings) == 1 else f"Network exposure: {len(findings)} open issues",
            min(25, penalty),
            "; ".join(titles) + ".",
            findings[0]["recommendation"],
        )

    open_real_alerts = alert_count + habit_open
    if authorization == 2:
        status = "blocked"
    elif open_real_alerts or critical_findings:
        status = "needs_attention"
    elif authorization == 1:
        status = "trusted"
    else:
        status = "unreviewed"
    status_action = REVIEW_ACTION if status == "unreviewed" else None

    base: dict = {
        "label": "Starting point",
        "points": BASE_SCORE,
        "kind": "base",
        "detail": "Every device starts at full health; points come off only for specific, fixable problems.",
        "action": status_action,
    }
    # Starting point first, then the biggest deductions first (stable for ties).
    factor_list = [base] + sorted(deductions, key=lambda item: item["points"])
    score = max(0, min(100, sum(item["points"] for item in factor_list)))
    factors = {item["label"]: item["points"] for item in factor_list[1:]}
    reasons = [f"{label}: {points:+d}" for label, points in factors.items()]
    return TrustResult(
        score,
        reasons,
        factors,
        factor_list,
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        status,
        models.identification(device),
        status_action,
    )


def refresh_device_trust(conn, device_id: int) -> TrustResult | None:
    """Compute one trust result and persist score, factors and timestamp."""
    device = models.get_device(conn, device_id)
    if device is None:
        return None
    result = score_device(conn, device)
    models.set_trust_score(conn, device_id, result.score, "; ".join(result.reasons))
    conn.execute(
        """UPDATE devices SET trust_factors = ?, trust_computed_at = ?, trust_status = ?
           WHERE id = ?""",
        (json.dumps(result.factor_list), result.computed_at, result.status, device_id),
    )
    return result


def backfill_missing_trust(conn) -> int:
    rows = conn.execute(
        "SELECT id FROM devices WHERE trust_factors IS NULL OR trust_factors IN ('', '[]') OR trust_status IS NULL"
    ).fetchall()
    for row in rows:
        refresh_device_trust(conn, row["id"])
    return len(rows)


def recalculate_all(conn) -> list[dict]:
    updates = []
    for device in models.list_devices(conn):
        anomalies = analyze_device(conn, device["id"])
        result = refresh_device_trust(conn, device["id"]) or score_device(conn, device)
        conn.commit()  # Group F: short per-device write transactions
        updates.append(
            {
                "device_id": device["id"],
                "score": result.score,
                "reasons": result.reasons,
                "factors": result.factors,
                "factor_list": result.factor_list,
                "status": result.status,
                "anomalies": [anomaly.__dict__ for anomaly in anomalies],
            }
        )
    return updates


def household_score(conn) -> dict:
    """Fair household grade (see backend.monitor.household_grade) plus legacy fields."""
    from backend.monitor.household_grade import household_grade

    devices = models.list_devices(conn)
    device_average = (
        round(sum(device["trust_score"] for device in devices) / len(devices)) if devices else 100
    )
    grade = household_grade(conn, devices)
    return {
        "score": grade["score"],
        "device_average": device_average,
        "alert_penalty": grade["alert_penalty"],
        "letter": grade["letter"],
        "state": grade["state"],
        "headline": grade["headline"],
        "grade": grade,
    }
