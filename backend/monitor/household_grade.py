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
    dns_filtering     12  From ``backend.protection.protection_status`` (one call per
                          grade, with ``services.dns_proxy``): level ``protected``
                          12, ``partial`` 8, ``unprotected`` 4 (enabled but nothing
                          protected: proxy down, no devices, none using it), ``off`` 0.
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
ad/tracker domains. A blocked domain is a threat only when its logged
``block_category`` is ``threat`` (see ``backend.db.blockstats``); with no log
row, a domain on the tracker table is not a threat. Ad and tracker blocks never
lower the grade, and block counts are never read.

``actions`` are ranked by ``points_gain``. Gains are exact differences of the
component formulas, so applying every action reaches 100. At most 8 are
returned; if more apply, the smallest are merged into one "more improvements"
entry (always last), so the gains still add up. Each carries ``target.screen`` and, when it
concerns a single device, ``target.device_id``. A screen names the subject, and the place is
where it is dealt with: ``dns`` is the Protection page (why filtering is off, router steps),
``blocklists`` is Settings (the "Update now" button).

State and letter: ``getting_started`` (letter None) while no device has been
reviewed and there are no open threat alerts or findings; otherwise ``graded``
with A+ = 97+, A >= 90, B >= 80, C >= 70, D >= 60, else F.
"""
from __future__ import annotations

from datetime import datetime, timezone

from backend import config, protection, services
from backend.db import models
from backend.insights import device_display_name
from backend.db.blockstats import THREAT, classify_block
from backend.monitor import address_guard, lan_access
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
# Points for the dns_filtering component by backend.protection level.
DNS_LEVEL_POINTS = {"protected": 12, "partial": 8, "unprotected": 4, "off": 0}
KEV_STALE_DAYS = 30
STALE_KEV_COST = 2
ATTENTION_DEVICE_COST = 2
ATTENTION_DEVICE_CAP = 6
BLOCKLIST_FRESH_DAYS = 14
MAX_ACTIONS = 8
# Findings that only mean "review this device"; counted under devices_reviewed.
REVIEW_FINDING_KEYS = {"pending-authorization", "unknown-device"}
BLOCKED_DNS_PREFIX = "Blocked DNS request:"
ACTION_SCREENS = ("devices", "alerts", "findings", "vulnerabilities", "dns", "blocklists", "settings")


def is_threat_alert(alert: dict, threat_domains: set[str] | None = None) -> bool:
    """True for an open alert that signals a real threat (critical or warning).

    ``threat_domains`` (from :func:`_threat_domains`) says which blocked domains
    in "Blocked DNS request" alerts were real threats; without it the domain is
    classified from its name alone.
    """
    if alert.get("severity") not in ("critical", "warning"):
        return False
    title = alert.get("title") or ""
    text = f"{title} {alert.get('description') or ''}"
    if "simulated" in text.lower():
        return False
    # A new device is a question, and a changed address a setup problem that the DNS part
    # of the grade already counts. Neither is an attack.
    if title.startswith("New device connected") or title == address_guard.ALERT_TITLE:
        return False
    if title.startswith(BLOCKED_DNS_PREFIX):
        domain = _blocked_domain(title)
        if threat_domains is not None:
            return domain in threat_domains
        return classify_block(None, domain) == THREAT
    return True


def _blocked_domain(title: str) -> str:
    return title.split(":", 1)[1].strip().lower()


def _threat_domains(conn, alerts: list[dict]) -> set[str]:
    """Domains of open "Blocked DNS request" alerts that were real threats.

    Uses the reason recorded in ``traffic_logs.block_category`` (one indexed query
    per 500 domains, none when there are no such alerts). A domain with no log
    row is classified from its name: known trackers are not threats.
    """
    domains = sorted({_blocked_domain(a["title"]) for a in alerts if (a.get("title") or "").startswith(BLOCKED_DNS_PREFIX)})
    threats: set[str] = set()
    seen: set[str] = set()
    for i in range(0, len(domains), 500):
        chunk = domains[i:i + 500]
        marks = ",".join("?" * len(chunk))
        rows = conn.execute(
            f"""SELECT DISTINCT domain, block_category FROM traffic_logs
                WHERE was_blocked = 1 AND domain IN ({marks})""",  # nosec B608 - placeholders only
            chunk,
        ).fetchall()
        for row in rows:
            domain = row["domain"].lower()
            seen.add(domain)
            if classify_block(row["block_category"], domain) == THREAT:
                threats.add(domain)
    threats |= {d for d in domains if d not in seen and classify_block(None, d) == THREAT}
    return threats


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


def household_grade(conn, devices: list[dict] | None = None) -> dict:
    """Compute the grade. Pass ``devices`` when already loaded to save a query."""
    if devices is None:
        devices = models.list_devices(conn)
    total = len(devices)
    pending = [d for d in devices if int(d.get("is_authorized") or 0) == 0]
    blocked_ids = {d["id"] for d in devices if int(d.get("is_authorized") or 0) == 2}
    reviewed = total - len(pending)

    # --- counted alerts and findings (blocked devices excluded)
    open_alerts = [
        dict(row) for row in conn.execute(
            """SELECT id, device_id, severity, title, description FROM alerts
               WHERE is_resolved = 0 AND severity IN ('critical', 'warning')
               ORDER BY created_at DESC"""
        ).fetchall()
    ]
    threat_domains = _threat_domains(conn, open_alerts)
    alerts = [
        a for a in open_alerts
        if is_threat_alert(a, threat_domains) and a.get("device_id") not in blocked_ids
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
        base_points = 0
        dev_points, dev_status = MAX_POINTS["devices_reviewed"], "unknown"
        dev_reason = "No devices have been discovered yet."
    else:
        base_points = round(MAX_POINTS["devices_reviewed"] * reviewed / total)
        dev_points = max(0, base_points - attention_cost)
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
    kev = check_household(conn, devices)
    vulnerable: list[dict] = []
    stale = False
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

    # --- DNS filtering (one protection_status call per grade)
    held_back = lan_access.held_back()
    protection_info = (
        protection.protection_status(conn, services.dns_proxy, past_the_mac=True) if held_back
        else protection.protection_status(conn, services.dns_proxy)
    )
    level = protection_info.get("level") or "off"
    if not config.DNS_ENABLED:
        level = "off"
    dns_points = DNS_LEVEL_POINTS.get(level, 0)
    if level == "off":
        dns_status = "attention"
        dns_reason = "DNS filtering is turned off, so nothing is blocking bad domains."
    elif level == "protected":
        dns_status = "good"
        dns_reason = protection_info.get("headline") or "DNS filtering is on and protecting your devices."
    elif level == "partial":
        dns_status = "ok"
        dns_reason = protection_info.get("headline") or "Some devices are not using Home Radar's DNS filtering yet."
    else:
        dns_status = "ok"
        dns_reason = protection_info.get("headline") or "DNS filtering is on but no device is using it; point your router at Home Radar."

    if held_back and level != "off":  # costs no points, but "protected" would be too much
        dns_status, dns_reason = "ok", protection.HELD_BACK_HEADLINE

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
        pending, attention, base_points, dev_points, crit_alerts, warn_alerts, crit_f, warn_f,
        vulnerable, stale, v_points, dns_points, bl_points, loaded, fresh,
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


def _actions(pending, attention, base_points, dev_points, crit_alerts, warn_alerts, crit_f, warn_f,
             vulnerable, stale, v_points, dns_points, bl_points, loaded, fresh) -> list[dict]:
    """Ranked improvements. Gains are exact: applying every action reaches 100.

    Gains of actions on the same component are differences of the component's
    own penalty function, so they add up to the points the component has lost.
    When more than MAX_ACTIONS apply, the smallest are merged into one entry.
    """
    actions: list[dict] = []

    def add(action_id, title, detail, gain, screen, device_id=None):
        if gain > 0:
            actions.append({
                "id": action_id, "title": title, "detail": detail, "points_gain": int(gain),
                "target": {"screen": screen, "device_id": device_id},
            })

    # devices reviewed: spread the lost points across the pending devices exactly
    if pending:
        lost = MAX_POINTS["devices_reviewed"] - base_points
        share, extra = divmod(lost, len(pending))
        for index, device in enumerate(pending):
            name = device.get("display_name") or device_display_name(device)
            add(f"review-device-{device['id']}", f"Review {name}",
                "Authorize it if it's yours, or block it if you don't recognize it.",
                share + (1 if index < extra else 0), "devices", device["id"])
    if attention:
        gain = min(base_points, len(attention) * ATTENTION_DEVICE_COST, ATTENTION_DEVICE_CAP)
        only = attention[0]["id"] if len(attention) == 1 else None
        add("check-attention-devices", f"Check {_plural(len(attention), 'device')} that need attention",
            "Open each device and follow its health advice.", gain, "devices", only)

    n_crit, n_warn = len(crit_alerts), len(warn_alerts)
    if crit_alerts:
        gain = _alert_penalty(n_crit, n_warn) - _alert_penalty(0, n_warn)
        first = crit_alerts[0]
        add("resolve-critical-alerts", f"Resolve {_plural(n_crit, 'critical alert')}",
            f"{first['title']}: investigate, then mark it resolved.", gain, "alerts",
            first.get("device_id") if n_crit == 1 else None)
    if warn_alerts:
        add("resolve-warning-alerts", f"Review {_plural(n_warn, 'warning alert')}",
            "Check each warning and resolve the ones that are expected.",
            _alert_penalty(0, n_warn), "alerts")
    if crit_f:
        gain = _finding_penalty(len(crit_f), len(warn_f)) - _finding_penalty(0, len(warn_f))
        first_f = crit_f[0]
        add("fix-critical-findings", f"Fix {_plural(len(crit_f), 'critical exposure finding')}",
            f"{first_f['title']}: {first_f['recommendation']}", gain, "findings",
            first_f.get("device_id") if len(crit_f) == 1 else None)
    if warn_f:
        add("fix-warning-findings", f"Fix {_plural(len(warn_f), 'exposure warning')}",
            "Follow the recommendation on each finding.", _finding_penalty(0, len(warn_f)), "findings")

    # vulnerabilities: 3 points per device until the component's 10 are used up
    budget = min(MAX_POINTS["vulnerabilities"], len(vulnerable) * VULNERABLE_DEVICE_COST)
    for item in vulnerable:
        gain = min(VULNERABLE_DEVICE_COST, budget)
        budget -= gain
        add(f"update-device-{item['device_id']}", f"Update {item['name']}",
            "Its maker has actively exploited vulnerabilities; install the latest software updates.",
            gain, "vulnerabilities", item["device_id"])
    if stale:
        add("update-cisa-catalog", "Refresh the CISA catalog",
            "The list of actively exploited vulnerabilities is over 30 days old; update it.",
            MAX_POINTS["vulnerabilities"] - v_points - min(
                MAX_POINTS["vulnerabilities"], len(vulnerable) * VULNERABLE_DEVICE_COST),
            "vulnerabilities")

    if not config.DNS_ENABLED:
        add("enable-dns", "Turn on DNS filtering", "Enable DNS filtering so bad domains are blocked.",
            MAX_POINTS["dns_filtering"] - dns_points, "dns")
    elif dns_points < MAX_POINTS["dns_filtering"] and lan_access.held_back():
        # A router pointed at a Mac that can't answer would leave the home without websites.
        add("free-mac-then-point-dns", "Let Home Radar through on your Mac, then send your devices through it",
            "Your Mac is holding Home Radar back. Follow the steps on the Protection page before you change your router.",
            MAX_POINTS["dns_filtering"] - dns_points, "dns")
    elif dns_points < MAX_POINTS["dns_filtering"]:
        add("point-dns", "Point your devices at Home Radar",
            "Some devices aren't using DNS filtering yet; set your router's DNS to this appliance.",
            MAX_POINTS["dns_filtering"] - dns_points, "dns")
    if not loaded:
        add("download-blocklists", "Download blocklists", "Load a blocklist so known bad domains are blocked.",
            MAX_POINTS["blocklists"] - bl_points, "blocklists")
    elif not fresh:
        add("update-blocklists", "Update blocklists", "The blocklist is over 14 days old.",
            MAX_POINTS["blocklists"] - bl_points, "blocklists")

    actions.sort(key=lambda a: -a["points_gain"])
    if len(actions) > MAX_ACTIONS:
        tail = actions[MAX_ACTIONS - 1:]
        actions = actions[:MAX_ACTIONS - 1]
        actions.append({
            "id": "more-improvements",
            "title": f"{len(tail)} more improvements",
            "detail": "Smaller fixes: " + "; ".join(a["title"] for a in tail[:3]) + ("..." if len(tail) > 3 else ""),
            "points_gain": sum(a["points_gain"] for a in tail),
            "target": {"screen": tail[0]["target"]["screen"], "device_id": None},
        })
    return actions


def summary(grade: dict) -> dict:
    return {k: grade[k] for k in ("state", "letter", "score", "headline")}
