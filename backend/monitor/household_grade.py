"""Fair, explainable household security grade.

The grade is a 0-100 score built from six components. Every component reports
its points, its maximum, a status and a plain-English reason, and the points
always add up to the score.

    devices_reviewed  30  30 * (1 - pending / devices). Authorized and blocked
                          devices both count as reviewed. No devices: full points.
    threat_alerts     25  25 - penalty. Open critical alerts cost 12 each; open
                          warning alerts cost 3 each, capped at 10 in total, so a
                          flood of warnings can never outweigh one real threat.
    exposure_findings 15  15 - penalty. Open critical findings cost 6 each, warning
                          findings 2 each (capped at 8 in total). Info is free.
    vulnerabilities   10  10 - 3 per device whose maker has actively exploited
                          vulnerabilities in the CISA catalog (never for a demo
                          sample catalog, an empty catalog or chip makers).
    dns_filtering     12  12 when DNS filtering is enabled and answering (the
                          proxy is running or logged a query in the last 15
                          minutes); 4 when enabled but silent; 0 when off.
    blocklists         8  4 when a blocklist is loaded, plus 4 when it was
                          successfully updated within the last 14 days.

Blocked devices (is_authorized == 2) never cost points: their alerts, findings
and vulnerability matches are ignored, so blocking an intruder can only raise
the grade. A reviewed device whose health status (``trust.status``, if present)
is ``needs_attention`` costs 2 more devices_reviewed points (cap 6), unless one
of its alerts or findings is already counted elsewhere. Device trust scores are
otherwise not used. A loaded real CISA catalog older than 30 days costs 2
vulnerabilities points; a missing catalog is "unknown" and free.

``deductions`` is the flat list of lost points, one entry per component that is
below its maximum: ``{label, points (negative), count}``.

Never counted as threat alerts: info alerts, simulated/demo alerts (text
containing "Simulated"), "New device connected" alerts (a request to review the
device, scored under devices_reviewed), and blocked-DNS alerts for known
ad/tracker domains. Ad and tracker blocks never lower the grade, and block
counts are never read.

State and letter: ``getting_started`` (letter None) while no device has been
reviewed and there are no open threat alerts or findings; otherwise ``graded``
with A+ = 97+, A >= 90, B >= 80, C >= 70, D >= 60, else F.
"""
from __future__ import annotations

from datetime import datetime, timezone

from backend import config, services
from backend.db import models
from backend.insights import device_display_name
from backend.insights.trackers import match_tracker
from backend.insights.vulnerabilities import check_household

MAX_POINTS = {
    "devices_reviewed": 30,
    "threat_alerts": 25,
    "exposure_findings": 15,
    "vulnerabilities": 10,
    "dns_filtering": 12,
    "blocklists": 8,
}
CRITICAL_ALERT_COST = 12
WARNING_ALERT_COST = 3
WARNING_ALERT_CAP = 10
CRITICAL_FINDING_COST = 6
WARNING_FINDING_COST = 2
WARNING_FINDING_CAP = 8
VULNERABLE_DEVICE_COST = 3
DNS_RECENT_MINUTES = 15
KEV_STALE_DAYS = 30
STALE_KEV_COST = 2
ATTENTION_DEVICE_COST = 2
ATTENTION_DEVICE_CAP = 6
BLOCKLIST_FRESH_DAYS = 14
MAX_ACTIONS = 8
# Findings that only mean "review this device"; counted under devices_reviewed.
REVIEW_FINDING_KEYS = {"pending-authorization", "unknown-device"}
ACTION_SCREENS = ("devices", "alerts", "findings", "vulnerabilities", "dns", "blocklists", "settings")


def is_threat_alert(alert: dict) -> bool:
    """True for an open alert that signals a real threat (critical or warning)."""
    if alert.get("severity") not in ("critical", "warning"):
        return False
    title = alert.get("title") or ""
    text = f"{title} {alert.get('description') or ''}"
    if "simulated" in text.lower():
        return False
    if title.startswith("New device connected"):
        return False
    if title.startswith("Blocked DNS request:"):
        domain = title.split(":", 1)[1].strip()
        if match_tracker(domain) is not None:
            return False
    return True


def _alert_penalty(critical: int, warning: int) -> int:
    return min(MAX_POINTS["threat_alerts"], critical * CRITICAL_ALERT_COST + min(WARNING_ALERT_CAP, warning * WARNING_ALERT_COST))


def _finding_penalty(critical: int, warning: int) -> int:
    return min(MAX_POINTS["exposure_findings"], critical * CRITICAL_FINDING_COST + min(WARNING_FINDING_CAP, warning * WARNING_FINDING_COST))


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _component(key: str, label: str, points: int, status: str, reason: str) -> dict:
    return {
        "key": key,
        "label": label,
        "points": max(0, min(MAX_POINTS[key], int(points))),
        "max_points": MAX_POINTS[key],
        "status": status,
        "reason": reason,
    }


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _dns_answering(conn) -> bool:
    if services.dns_proxy is not None:
        return True
    row = conn.execute(
        """SELECT 1 FROM traffic_logs
           WHERE julianday(created_at) >= julianday('now', ?) LIMIT 1""",
        (f"-{DNS_RECENT_MINUTES} minutes",),
    ).fetchone()
    return row is not None


def _blocklist_fresh(conn) -> bool:
    row = conn.execute("SELECT MAX(updated_at) FROM blocklist_metadata WHERE status = 'ok'").fetchone()
    updated = _parse_time(row[0] if row else None)
    if updated is None:
        return False
    return (datetime.now(timezone.utc) - updated).days < BLOCKLIST_FRESH_DAYS


def _letter(score: int) -> str:
    for floor, letter in ((97, "A+"), (90, "A"), (80, "B"), (70, "C"), (60, "D")):
        if score >= floor:
            return letter
    return "F"


def household_grade(conn) -> dict:
    devices = models.list_devices(conn)
    total = len(devices)
    pending = [d for d in devices if int(d.get("is_authorized") or 0) == 0]
    blocked_ids = {d["id"] for d in devices if int(d.get("is_authorized") or 0) == 2}
    reviewed = total - len(pending)

    # --- counted alerts and findings (blocked devices excluded)
    alerts = [
        a for a in models.list_alerts(conn, unresolved_only=True)
        if is_threat_alert(a) and a.get("device_id") not in blocked_ids
    ]
    findings = [
        f for f in models.list_findings(conn, unresolved_only=True)
        if f.get("finding_key") not in REVIEW_FINDING_KEYS and f.get("device_id") not in blocked_ids
    ]
    busy = {a.get("device_id") for a in alerts} | {f.get("device_id") for f in findings}
    attention = [
        d for d in devices
        if int(d.get("is_authorized") or 0) == 1 and d["id"] not in busy
        and ((d.get("trust") or {}).get("status") or d.get("trust_status")) == "needs_attention"
    ]
    attention_cost = min(ATTENTION_DEVICE_CAP, len(attention) * ATTENTION_DEVICE_COST)

    # --- devices reviewed
    if total == 0:
        dev_points, dev_status = MAX_POINTS["devices_reviewed"], "unknown"
        dev_reason = "No devices have been discovered yet."
    else:
        dev_points = round(MAX_POINTS["devices_reviewed"] * reviewed / total)
        dev_points -= attention_cost
        if attention_cost:
            dev_status = "attention"
            dev_reason = f"{_plural(attention_cost // ATTENTION_DEVICE_COST, 'device')} flagged as needing attention."
            if pending:
                dev_reason = f"{len(pending)} of {_plural(total, 'device')} still waiting for your review; " + dev_reason
        elif not pending:
            dev_status, dev_reason = "good", f"All {_plural(total, 'device')} reviewed."
        else:
            dev_status = "attention" if len(pending) * 2 > total else "ok"
            dev_reason = f"{len(pending)} of {_plural(total, 'device')} still waiting for your review."

    # --- threat alerts
    crit_alerts = [a for a in alerts if a["severity"] == "critical"]
    warn_alerts = [a for a in alerts if a["severity"] == "warning"]
    alert_penalty = _alert_penalty(len(crit_alerts), len(warn_alerts))
    if not alerts:
        al_status, al_reason = "good", "No open threat alerts."
    else:
        al_status = "attention" if crit_alerts else "ok"
        parts = []
        if crit_alerts:
            parts.append(_plural(len(crit_alerts), "critical alert"))
        if warn_alerts:
            parts.append(_plural(len(warn_alerts), "warning alert"))
        al_reason = f"{' and '.join(parts)} open."

    # --- exposure findings
    crit_f = [f for f in findings if f["severity"] == "critical"]
    warn_f = [f for f in findings if f["severity"] == "warning"]
    finding_penalty = _finding_penalty(len(crit_f), len(warn_f))
    if not (crit_f or warn_f):
        f_status, f_reason = "good", "No open exposure findings."
    else:
        f_status = "attention" if crit_f else "ok"
        parts = []
        if crit_f:
            parts.append(_plural(len(crit_f), "critical exposure finding"))
        if warn_f:
            parts.append(_plural(len(warn_f), "warning exposure finding"))
        f_reason = f"{' and '.join(parts)} open."

    # --- known exploited vulnerabilities
    kev = check_household(conn)
    vulnerable: list[dict] = []
    if kev.get("status") != "ok":
        v_points, v_status = MAX_POINTS["vulnerabilities"], "unknown"
        v_reason = "The CISA catalog hasn't been downloaded yet, so devices can't be checked."
    elif kev.get("catalog_is_sample"):
        v_points, v_status = MAX_POINTS["vulnerabilities"], "unknown"
        v_reason = "Only a demo sample of the CISA catalog is loaded, so it isn't counted."
    else:
        vulnerable = [
            d for d in kev["devices"]
            if d["status"] == "catalog_matches" and d["kev_count"] > 0 and d["device_id"] not in blocked_ids
        ]
        updated = _parse_time(kev.get("catalog_updated_at"))
        stale = updated is not None and (datetime.now(timezone.utc) - updated).days > KEV_STALE_DAYS
        v_points = MAX_POINTS["vulnerabilities"] - min(
            MAX_POINTS["vulnerabilities"],
            len(vulnerable) * VULNERABLE_DEVICE_COST + (STALE_KEV_COST if stale else 0),
        )
        if vulnerable:
            v_status = "attention" if len(vulnerable) > 1 else "ok"
            v_reason = (
                f"{_plural(len(vulnerable), 'device')} from makers with actively exploited "
                "vulnerabilities; keep their software updated."
            )
        elif stale:
            v_status, v_reason = "ok", "The CISA catalog hasn't been updated in over 30 days."
        else:
            v_status, v_reason = "good", "No devices match actively exploited vulnerabilities."

    # --- DNS filtering
    if not config.DNS_ENABLED:
        dns_points, dns_status = 0, "attention"
        dns_reason = "DNS filtering is turned off, so nothing is blocking bad domains."
    elif _dns_answering(conn):
        dns_points, dns_status = MAX_POINTS["dns_filtering"], "good"
        dns_reason = "DNS filtering is on and answering."
    else:
        dns_points, dns_status = 4, "ok"
        dns_reason = "DNS filtering is on but hasn't answered a query recently; point your router at Home Radar."

    # --- blocklists
    loaded = services.blocklists.count > 0
    fresh = loaded and _blocklist_fresh(conn)
    if not loaded:
        bl_points, bl_status = 0, "attention"
        bl_reason = "No blocklist is loaded yet."
    elif not fresh:
        bl_points, bl_status = 4, "ok"
        bl_reason = "The blocklist is loaded but hasn't been updated in over 14 days."
    else:
        bl_points, bl_status = 8, "good"
        bl_reason = "A blocklist is loaded and up to date."

    components = [
        _component("devices_reviewed", "Devices reviewed", dev_points, dev_status, dev_reason),
        _component("threat_alerts", "Open threat alerts", MAX_POINTS["threat_alerts"] - alert_penalty, al_status, al_reason),
        _component("exposure_findings", "Exposure findings", MAX_POINTS["exposure_findings"] - finding_penalty, f_status, f_reason),
        _component("vulnerabilities", "Known exploited vulnerabilities", v_points, v_status, v_reason),
        _component("dns_filtering", "DNS filtering", dns_points, dns_status, dns_reason),
        _component("blocklists", "Blocklists", bl_points, bl_status, bl_reason),
    ]
    score = sum(c["points"] for c in components)

    getting_started = reviewed == 0 and not alerts and not findings
    if getting_started:
        state, letter, headline = "getting_started", None, "Getting started: review your devices"
    else:
        state, letter = "graded", _letter(score)
        headline = {
            "A+": "Your household is well protected",
            "A": "Your household is well protected",
            "B": "Your household is in good shape",
            "C": "A few things need attention",
            "D": "Several things need attention",
            "F": "Your household needs attention now",
        }[letter]

    actions = _actions(
        devices, pending, crit_alerts, warn_alerts, crit_f, warn_f, vulnerable,
        dns_points, bl_points, loaded, fresh,
    )
    return {
        "state": state,
        "letter": letter,
        "score": score,
        "headline": headline,
        "components": components,
        "deductions": _deductions(components, len(pending), len(alerts), len(findings), len(vulnerable)),
        "actions": actions,
        "alert_penalty": alert_penalty,
    }


def _deductions(components, pending, alerts, findings, vulnerable) -> list[dict]:
    counts = {
        "devices_reviewed": pending, "threat_alerts": alerts, "exposure_findings": findings,
        "vulnerabilities": vulnerable, "dns_filtering": 1, "blocklists": 1,
    }
    return [
        {"label": c["label"], "points": c["points"] - c["max_points"], "count": counts[c["key"]]}
        for c in components if c["points"] < c["max_points"]
    ]


def _actions(devices, pending, crit_alerts, warn_alerts, crit_f, warn_f, vulnerable,
             dns_points, bl_points, loaded, fresh) -> list[dict]:
    actions: list[dict] = []

    def add(action_id, title, detail, gain, screen, device_id=None):
        if gain > 0:
            actions.append({
                "id": action_id, "title": title, "detail": detail, "points_gain": int(gain),
                "target": {"screen": screen, "device_id": device_id},
            })

    if devices and pending:
        gain = max(1, round(MAX_POINTS["devices_reviewed"] / len(devices)))
        for device in pending:
            name = device.get("display_name") or device_display_name(device)
            add(f"review-device-{device['id']}", f"Review {name}",
                "Authorize it if it's yours, or block it if you don't recognize it.",
                gain, "devices", device["id"])

    n_crit, n_warn = len(crit_alerts), len(warn_alerts)
    if crit_alerts:
        gain = _alert_penalty(n_crit, n_warn) - _alert_penalty(n_crit - 1, n_warn)
        first = crit_alerts[0]
        add("resolve-critical-alert", "Resolve critical alert",
            f"{first['title']}: investigate, then mark it resolved.", gain, "alerts", first.get("device_id"))
    if warn_alerts:
        gain = _alert_penalty(n_crit, n_warn) - _alert_penalty(n_crit, 0)
        add("resolve-warning-alerts", f"Review {_plural(n_warn, 'warning alert')}",
            "Check each warning and resolve the ones that are expected.", gain, "alerts")
    if crit_f:
        gain = _finding_penalty(len(crit_f), len(warn_f)) - _finding_penalty(len(crit_f) - 1, len(warn_f))
        first_f = crit_f[0]
        add("fix-critical-finding", "Fix critical exposure finding",
            f"{first_f['title']}: {first_f['recommendation']}", gain, "findings", first_f.get("device_id"))
    if warn_f:
        gain = _finding_penalty(len(crit_f), len(warn_f)) - _finding_penalty(len(crit_f), 0)
        add("fix-warning-findings", f"Fix {_plural(len(warn_f), 'exposure warning')}",
            "Follow the recommendation on each finding.", gain, "findings")
    for item in vulnerable:
        add(f"update-device-{item['device_id']}", f"Update {item['name']}",
            "Its maker has actively exploited vulnerabilities; install the latest software updates.",
            VULNERABLE_DEVICE_COST, "vulnerabilities", item["device_id"])
    if not config.DNS_ENABLED:
        add("enable-dns", "Turn on DNS filtering", "Enable DNS filtering so bad domains are blocked.",
            MAX_POINTS["dns_filtering"] - dns_points, "settings")
    elif dns_points < MAX_POINTS["dns_filtering"]:
        add("point-dns", "Point your devices at Home Radar",
            "DNS filtering is on but no queries are arriving; set your router's DNS to this appliance.",
            MAX_POINTS["dns_filtering"] - dns_points, "dns")
    if not loaded:
        add("download-blocklists", "Download blocklists", "Load a blocklist so known bad domains are blocked.",
            MAX_POINTS["blocklists"] - bl_points, "blocklists")
    elif not fresh:
        add("update-blocklists", "Update blocklists", "The blocklist is over 14 days old.",
            MAX_POINTS["blocklists"] - bl_points, "blocklists")

    actions.sort(key=lambda a: -a["points_gain"])
    return actions[:MAX_ACTIONS]


def summary(grade: dict) -> dict:
    return {k: grade[k] for k in ("state", "letter", "score", "headline")}
