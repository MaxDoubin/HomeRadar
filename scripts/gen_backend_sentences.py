#!/usr/bin/env python3
"""Collect the English sentences the backend writes, for the translation tests.

The dashboard translates backend text by recognising it (frontend/src/lib/backendText.js),
so a sentence the dictionaries don't know quietly stays in English on a Spanish screen.
This script writes one sample of every sentence the backend can show to
frontend/src/i18n/backend-sentences.json, where

* tests/test_backend_copy.py checks the file is current and that no prose in backend/
  is missing from it, and
* frontend/src/lib/backendSentences.test.js checks that each sentence has a Spanish
  rendering and that no dictionary entry is left over.

Sentences come from two places: the real functions, run with sample data in a temporary
database, and the refusals and event notes read from the source, with each value in an
f-string replaced by a sample from ``SAMPLES``. A file in backend/features/ brings its own
samples, functions and exceptions (``SENTENCES = SentenceNotes(...)``). Beside them the file keeps the devices
of that sample home, because the dashboard needs them to tell a description the backend
made up ("Espressif smart device") from a name somebody chose. After adding or rewording a sentence, run

    python3 scripts/gen_backend_sentences.py          # rewrite the file
    python3 scripts/gen_backend_sentences.py --check  # exit 1 if it is stale

and add what the tests ask for: a sample here, and the Spanish in
frontend/src/i18n/es/backend-*.js.
"""
from __future__ import annotations

import ast
import importlib
import itertools
import json
import logging
import pkgutil
import re
import smtplib
import socket
import ssl
import sys
import tempfile
import urllib.error
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from email.message import Message
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
OUT = ROOT / "frontend" / "src" / "i18n" / "backend-sentences.json"
sys.path.insert(0, str(ROOT))

NOW = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc)
# Names a family might really use. They must survive translation untouched.
PHONE, CAMERA = "Ana's iPhone", "Garage camera"
SITE, ADDRESS = "bad.example", "203.0.113.9"


# ------------------------------------------------------------- real functions

def _device(conn, number: int, hostname: str | None = PHONE, vendor: str | None = None, kind: str = "unknown") -> int:
    from backend.db import models

    return models.upsert_device(
        conn, mac=f"A8:BB:CC:DD:EE:{number:02d}", ip=f"192.168.1.{number}", hostname=hostname, vendor=vendor,
        device_type=kind,
    )


def _alerts(conn) -> Iterator[str]:
    """New-device alerts in every shape, and the Wi-Fi disconnect warning."""
    from backend import quarantine
    from backend.discovery import scan_runner
    from backend.monitor.traffic_analyzer import deauth_description

    host = {"ip": "192.168.1.20", "mac": "aa:bb:cc:dd:ee:ff"}
    hidden = {**host, "mac_randomized": True}
    arrivals: list[tuple[dict, str | None]] = [
        ({**host, "hostname": PHONE}, None),
        ({**host, "vendor": "Espressif", "device_type": "iot_device", "confidence": 0.62}, None),
        ({**host, "device_type": "nas"}, None),
        ({**hidden, "device_type": "phone", "confidence": 0.8}, PHONE),
        (hidden, None),
    ]
    # A device whose address another one has taken since is named without an address.
    arrivals += [({**arrivals[number][0], "ip": None}, None) for number in (0, 1, 2)]
    device_id = _device(conn, 40, None, "Espressif", "iot_device")
    for count in (1, 3):
        scan_runner.create_first_scan_summary(conn, [host] * count)
    for mode in quarantine.MODES:
        with mock.patch.object(quarantine, "get_mode", return_value=mode), \
                mock.patch.object(quarantine, "is_quarantined", return_value=mode != "off"):
            for info, hint in arrivals:
                scan_runner.create_new_device_alert(conn, device_id, info, rotation_hint=hint)
            scan_runner.create_flood_alert(conn)
            conn.execute("UPDATE alerts SET is_resolved = 1")  # so that the next mode raises it again
    for alert in conn.execute("SELECT title, description FROM alerts").fetchall():
        yield from (alert["title"], alert["description"])
    yield deauth_description(34, 40, True)
    yield deauth_description(34, 40, False)


def _timeline(conn) -> Iterator[str]:
    """One entry of every kind, for a named device and for one without a name."""
    from backend import family, quarantine, timeline
    from backend.activity import record_event
    from backend.api.settings_routes import _PROTECTION_SETTINGS
    from backend.db import models
    from backend.dns import categories
    from backend.insights import demo_household
    from backend.insights.naming import PRIVATE_VENDOR

    for mode in reversed(quarantine.MODES):
        quarantine.set_mode(conn, mode)
    quarantine.set_mode(conn, "block")
    named, waiting = _device(conn, 1), _device(conn, 2, CAMERA)
    for state in (1, 2, 0):
        models.set_device_authorization(conn, named, state)
    record_event(conn, "authorization_changed", "authorized")
    for number, vendor in ((3, "Nintendo"), (4, PRIVATE_VENDOR)):
        models.set_device_authorization(conn, _device(conn, number, None, vendor), 1)
    for enabled in (False, True):
        models.set_device_policy(conn, named, internet_enabled=enabled)
    models.set_device_policy(conn, named, blocked_domains=["example.com"])
    record_event(conn, "protection_changed", "")
    models.set_device_custom_name(conn, named, "Tablet")
    models.set_device_custom_name(conn, named, None)
    for duration in family.DURATIONS:
        record_event(conn, "device_paused", "Paused", device_id=named, meta={"duration": duration})
        # As the first versions stored it, codes and all.
        record_event(conn, "person_paused", f"Paused internet for Ana ({duration})")
    record_event(conn, "device_paused", "Paused", device_id=named)
    record_event(conn, "device_resumed", "Internet turned back on", device_id=named)
    for old in ("for a while", "always"):
        for whom in ("the whole household", "one device", PHONE):
            record_event(conn, "protection_changed", f"example.com is now {old} allowed for {whom}")
    conn.execute("INSERT OR REPLACE INTO device_quarantine (device_id, quarantined_at) VALUES (?, ?)",
                 (waiting, NOW.isoformat()))
    record_event(conn, "device_quarantined", quarantine.WAITING_REASON, device_id=waiting)
    quarantine.start_guest_pass(conn, waiting, 1)
    quarantine.end_guest_pass(conn, waiting)
    quarantine.start_guest_pass(conn, waiting, 24, now=NOW)
    quarantine.expire_guest_passes(conn, now=NOW + timedelta(days=2))
    quarantine.on_authorization_changed(conn, waiting, 1)
    models.resolve_alert(conn, models.create_alert(conn, named, "warning", "New device connected", ""))
    record_event(conn, "alert_resolved", "")
    for score, reason in ((90, ""), (60, "Open security alert: -10"), (95, ""), (80, "Network exposure: rTSP video service exposed: -5"),
                          (60, "Network exposure: 2 open issues: -9; Open security alerts (3): -1"), (70, "Out-of-character activity: -8")):
        conn.execute("INSERT INTO trust_scores (device_id, score, reason, created_at) VALUES (?, ?, ?, ?)",
                     (named, score, reason, NOW.isoformat()))
    for device_id, count in ((named, 1), (waiting, 4), (None, 1), (None, 2)):
        for _ in range(count):
            hour = NOW - timedelta(hours=count)
            conn.execute("INSERT INTO traffic_logs (device_id, domain, was_blocked, block_category, created_at)"
                         " VALUES (?, ?, 1, ?, ?)", (device_id, SITE, categories.THREAT, hour.isoformat()))
    for label in _PROTECTION_SETTINGS.values():
        yield from (label("true"), label("false"))
    # Devices of their own: the demo gives its devices a past and replaces what was noted about them.
    phones = {"laptop": _device(conn, 5), "tablet": _device(conn, 6, CAMERA)}
    demo_household._seed_timeline(conn, phones, NOW)
    for item in timeline.get_timeline(conn, limit=timeline.MAX_LIMIT)["items"]:
        yield from (item["title"], item["detail"])


def _weekly_summary(conn) -> Iterator[str]:
    """The week in every combination of nothing, one and several."""
    from backend import timeline
    from backend.dns import categories
    from backend.insights import device_display_name

    yield device_display_name(None)
    first, *plugs = _device(conn, 1), _device(conn, 2, None, "Espressif", "iot_device"), _device(conn, 3, None, "Espressif", "iot_device")
    recent = (NOW - timedelta(days=1)).isoformat()
    conn.executemany("INSERT INTO traffic_logs (device_id, domain, was_blocked, block_category, created_at)"
                     " VALUES (?, ?, 1, ?, ?)", [(first, SITE, categories.THREAT, recent)] * 2)
    conn.execute("DELETE FROM events")
    conn.execute("INSERT INTO events (device_id, event_type, detail, created_at) VALUES (?, 'new_device', '', ?)",
                 (first, recent))
    for open_alerts, n in ((0, 0), (0, 1), (1, 1), (0, 3), (1, 3), (2, 3)):
        conn.execute("DELETE FROM alerts")
        conn.executemany(
            "INSERT INTO alerts (severity, title, is_resolved, created_at) VALUES ('info', 'x', ?, ?)",
            [(int(i >= open_alerts), recent) for i in range(n)],
        )
        counts = dict.fromkeys(timeline._COUNT_KEYS, n)
        yield from timeline._highlights(conn, counts, "2026-06-01", "2026-06-15")[0]
        without_threats = {**counts, "threats_stopped": 0}
        for name in ("alerts_raised", "blocks", "score_changes", "trackers_blocked", "protection_changes", "pauses"):
            yield from timeline._highlights(conn, {**dict.fromkeys(counts, 0), name: n}, "2026-06-01", "2026-06-15")[0]
        for shape in (counts, {**counts, "new_devices": 0}, without_threats,
                      {**without_threats, "new_devices": 0}, {**without_threats, "alerts_raised": 0}):
            yield timeline._headline(shape)
    conn.executemany("INSERT INTO events (device_id, event_type, detail, created_at) VALUES (?, 'new_device', '', ?)",
                     [(plug, recent) for plug in plugs])
    for n in (3, 9):  # two of one kind, and more than are named
        yield from timeline._highlights(conn, {**dict.fromkeys(counts, 0), "new_devices": n}, "2026-06-01", "2026-06-15")[0]
    conn.execute("DELETE FROM events")
    for n in (1, 2, 5):
        yield from timeline._highlights(conn, {**dict.fromkeys(counts, 0), "new_devices": n}, "2026-06-01", "2026-06-15")[0]


def _trust(conn) -> Iterator[str]:
    """Every reason a device can lose points, once and several times."""
    from backend.db import models
    from backend.dns import categories
    from backend.monitor import habits
    from backend.monitor.exposure_audit import PORT_RULES, audit_device
    from backend.monitor.trust_scoring import score_device

    stamp = datetime.now(timezone.utc).isoformat()
    for number, times in ((1, 1), (2, 3)):
        device_id = _device(conn, number)
        for i in range(times):
            conn.execute(
                "INSERT INTO traffic_logs (device_id, domain, was_blocked, block_category, threat_level, created_at)"
                " VALUES (?, ?, 1, ?, NULL, ?), (?, ?, 0, ?, 'critical', ?)",
                (device_id, SITE, categories.THREAT, stamp, device_id, SITE, categories.THREAT, stamp),
            )
            models.create_alert(conn, device_id, "warning", f"Suspicious connection: 203.0.113.{i}", "")
        models.create_alert(conn, device_id, "warning", f"{habits.ALERT_TITLE_PREFIX}{PHONE}", "")
        conn.executemany(
            "INSERT INTO traffic_logs (device_id, domain, was_blocked, created_at) VALUES (?, ?, 0, ?)",
            [(device_id, f"site{i}.example", stamp) for i in range(160)],
        )
        ports = sorted(PORT_RULES)[:times]
        audit_device(conn, {"id": device_id, "open_ports": ports, "device_type": "tv", "is_authorized": 1})
        device = models.get_device(conn, device_id)
        assert device is not None
        result = score_device(conn, device)
        yield from result.reasons
        for factor in result.factor_list:
            yield from (factor["label"], factor["detail"], factor["action"] or "")


def _habits(conn) -> Iterator[str]:
    from backend.db import models
    from backend.monitor import anomaly_detection, habits

    def hour(at: int, **values) -> habits.HourBucket:
        return habits.HourBucket(datetime(2026, 6, 14, at, tzinfo=timezone.utc), tz=timezone.utc, **values)

    cases = [
        (hour(3, real_bytes=48_000_000, new_domains=4), hour(3, real_bytes=12_000)),
        (hour(12, real_bytes=1_200_000_000, blocked=7), hour(12, real_bytes=100_000_000)),
        (hour(0, queries=300), hour(0, queries=60)),
        (hour(15, queries=40), hour(15)),
    ]
    for device in ({"custom_name": CAMERA}, {}):
        for target, usual in cases:
            reasons = habits.explain(target, [usual])
            yield habits.describe(device, habits.HabitResult(target.start, 0.91, reasons))
            for reason in reasons:
                yield habits.describe(device, habits.HabitResult(target.start, 0.91, [reason]))
    camera = models.get_device(conn, _device(conn, 7, CAMERA))
    assert camera is not None
    start = NOW - timedelta(hours=9)
    habits.record_result(conn, camera, habits.HabitResult(start, 0.1, []))
    yield conn.execute("SELECT last_explanation FROM device_habits").fetchone()[0]
    habits.record_result(conn, camera, habits.HabitResult(start, 0.9, ["contacted 9 websites it has never used before"]))
    yield conn.execute("SELECT title FROM alerts").fetchone()[0]
    for metric, (title, _noun) in anomaly_detection._METRIC_TEXT.items():
        yield title
        yield anomaly_detection._describe(anomaly_detection.Anomaly(metric, 420, 70, 5.0))


def _internet_health(conn) -> Iterator[str]:
    from backend.monitor import internet_health as health

    yield health.current_status(conn)["headline"]
    conn.execute("INSERT INTO health_samples (created_at, gateway_ok, dns_ok, https_ok) VALUES (?, 1, 0, 0)",
                 (NOW.isoformat(),))
    yield health.current_status(conn)["headline"]  # a new home without internet
    conn.execute("UPDATE health_samples SET dns_ok = 1, https_ok = 1")
    yield health.current_status(conn)["headline"]
    # Local time, so the sentence reads the same whatever zone this runs in.
    for start_hour, minutes in ((9, 0), (13, 1), (15, 12), (0, 60), (12, 65), (21, 121)):
        start = datetime(2026, 1, 15, start_hour, 5).astimezone()
        end = start + timedelta(minutes=minutes)
        for kind in ("outage", "slowdown"):
            row = {"kind": kind, "started_at": start.isoformat(), "ended_at": end.isoformat()}
            yield health.outage_summary(row)
            if kind == "outage":
                yield health.outage_summary({**row, "ended_at": None}, now=end)
    for cause in ("gateway", "isp", "dns", "other"):
        for kind in ("outage", "slowdown"):
            conn.execute("DELETE FROM health_outages")
            conn.execute("INSERT INTO health_outages (kind, cause, started_at) VALUES (?, ?, ?)",
                         (kind, cause, datetime(2026, 1, 15, 9, 5).astimezone().isoformat()))
            yield health.current_status(conn)["headline"]
            health._close(conn, health._open_row(conn, kind), datetime(2026, 1, 15, 9, 45).astimezone(), alert=True)
    conn.execute("UPDATE health_samples SET dns_ok = 0")
    yield health.current_status(conn)["headline"]
    yield from health.CAUSE_TEXT.values()
    for alert in conn.execute("SELECT title, description FROM alerts").fetchall():
        yield from (alert["title"], alert["description"])


def _checks(conn) -> Iterator[str]:
    """Exposed services, the router checkup and the vulnerability catalog."""
    from backend.api import router_checkup_routes
    from backend.insights import vulnerabilities
    from backend.monitor import exposure_audit, router_checkup

    risky = {"open_ports": list(exposure_audit.PORT_RULES), "device_type": "unknown",
             "fingerprint_confidence": 0.3, "is_authorized": 0}
    for finding in exposure_audit.assess_device(risky):
        yield from (finding.title, finding.description, finding.recommendation, *finding.evidence)

    admin = {"http": True, "https": False, "http_redirects_to_https": False, "title": "ARCHER AX50 login"}
    mapping = {"protocol": "TCP", "external_port": 8080, "internal_port": 80, "internal_ip": "192.168.1.30",
               "device": {"display_name": CAMERA}, "description": "", "risk": "critical"}
    router, quiet = "192.168.1.1", {"enabled": False, "mappings": []}
    upnp = {"enabled": True, "mappings": [mapping]}
    findings = router_checkup.build_findings(admin, upnp, router)
    for found in findings:
        # The one evidence line that is only ports and addresses has no words to translate.
        evidence = [line for line in found["evidence"] if "->" not in line]
        yield from (found["title"], found["description"], found["recommendation"], *evidence)
    calm = [found for found in findings if found["severity"] != "critical"]
    yield from (router_checkup.DEMO_SUMMARY, router_checkup.SILENT_SUMMARY)
    yield router_checkup._summary([], None, quiet)
    several = {"enabled": True, "mappings": [mapping, mapping]}
    for some in (calm[:1], findings[:1]):
        yield router_checkup._summary(some, router, quiet)
        yield router_checkup._summary(some, router, upnp)
    for some, ports in (([], quiet), (calm, quiet), (calm, upnp), (findings, quiet), (findings, upnp),
                        (calm, several), (findings, several)):
        yield router_checkup._summary(some, router, ports)
    with mock.patch.object(router_checkup_routes, "get_conn", mock.MagicMock()), \
            mock.patch.object(router_checkup, "last_report", return_value=None):
        yield router_checkup_routes.get_router_checkup()["summary"]

    yield vulnerabilities.check_household(conn, [])["message"]
    makers = [(None, "router"), ("Espressif", "router"), ("Nobody Knows Ltd", "router"), ("NETGEAR", "tablet")]
    makers += [("NETGEAR", kind) for kind in ("router", "camera", "nas", "smart_tv", "printer")]
    for vendor, kind in makers:
        for sample in (False, True):
            entry = vulnerabilities._device_entry({"id": 1, "vendor": vendor, "device_type": kind}, {}, sample)
            yield entry["advice"]


def _bedtimes(_conn) -> Iterator[str]:
    from backend.insights.bedtime import device_bedtime

    device = {"id": 1, "hostname": PHONE}
    night = {"block_start": "21:00", "block_end": "07:00"}
    policies: list[dict] = [
        {"internet_enabled": False}, {"block_start": "9pm", "block_end": "7am"},
        {"block_start": "21:00", "block_end": "21:00"}, night, {"block_start": "13:30", "block_end": "01:15"},
    ]
    for policy in policies:
        for clock in (12, 23):
            entry = device_bedtime(policy, device, NOW.replace(hour=clock))
            if entry:
                yield entry["summary"]


def _outside_connections(conn) -> Iterator[str]:
    from backend import config, privacy
    from backend.db import models
    from backend.dns import category_lists
    from backend.insights import trackers

    mailbox = "home@example.com"
    # The weekly email switched on, set up but off, and not set up at all; the lists updated by
    # themselves, downloaded once, and never downloaded.
    for smtp_host, weekly, probe, blocked, updates, downloads in (
        ("smtp.example.com", "true", "https://example.com/", True, True, True),
        ("smtp.example.com", "false", "", True, False, True), ("", "false", "", True, False, False), ("", "false", "", False, False, True),
    ):
        models.set_settings(conn, {
            "digest_enabled": weekly, category_lists.SETTING_KEY: json.dumps(dict.fromkeys(category_lists.SOURCES, blocked)),
        })
        with mock.patch.multiple(config, SMTP_HOST=smtp_host, SMTP_FROM=mailbox, SMTP_TO=mailbox, HEALTH_HTTPS_PROBE_URL=probe,
                                 BLOCKLIST_AUTO_UPDATE=updates, LIST_DOWNLOADS=downloads,
                                 BLOCKLIST_URLS=["https://lists.example/hosts"], DNS_UPSTREAMS=["1.1.1.1"]):
            report = privacy.build_connections(conn)
        for item in report["connections"]:
            yield from (item["name"], item["purpose"], item["data_sent"], item["how_to_disable"])
            yield item["destination"] if " " in item["destination"] else ""
        yield from report["never_sent"]
        yield report["summary"]["text"]
    yield from (trackers.ADVERTISING, trackers.ANALYTICS, trackers.TELEMETRY, trackers.TV_VIEWING,
                trackers.SOCIAL, trackers.NEEDED_FOR_APP)


def _protection(_conn) -> Iterator[str]:
    """The Protection page: its headline, the setup steps and every self-test result."""
    from dnslib import RCODE

    from backend import config, protection
    from backend.api import protection_routes

    yield from protection_routes._HELD_EXPLANATIONS.values()  # why allowing a website would not help
    here, away = {"coverage": "covered"}, {"coverage": "not_covered"}
    homes = [[], [here], [here] * 7, [away], [away] * 7, [here] + [away] * 6, [here] * 3 + [away] * 4]
    for enabled, listening in ((True, True), (True, False), (False, False)):
        with mock.patch.object(config, "DNS_ENABLED", enabled):
            for home in homes:
                yield protection.summarize(home, {"listening": listening})[1]
    for address in ("192.168.1.50", None):
        with mock.patch.object(protection, "lan_ipv4", return_value=address), \
                mock.patch.object(config, "DNS_PORT", 5353):
            data = protection.setup_data()
        yield from (data["port_note"], *data["router_steps"], *itertools.chain(*data["os_steps"].values()))
        for router in ("192.168.1.1", None):  # the rescue card
            yield from itertools.chain(*protection.undo_steps(address or protection.NO_ADDRESS, router).values())
        for note in data["isp_notes"]:
            yield from (note["title"], note["note"], *note["alternatives"])

    class Lists:
        def __init__(self, names):
            self.names = names

        def sample_domains(self, _limit):
            return self.names

    reply = protection.SelfTestReply
    fine = reply(RCODE.NOERROR, (ADDRESS,), False)
    blocked, gone = reply(RCODE.NXDOMAIN, (), True), reply(RCODE.NXDOMAIN, (), False)
    with mock.patch.object(config, "DNS_ENABLED", False):
        yield protection._run_self_test(Lists([]), None)["summary"]
    for normal in (fine, blocked, gone, TimeoutError(), ConnectionRefusedError()):
        # `picked`: the listed names today's settings really block.
        for listed, picked in ((blocked, [SITE]), (gone, [SITE]), (fine, [SITE]), (TimeoutError(), [SITE]), (None, []), (None, None)):
            with mock.patch.object(config, "DNS_ENABLED", True), \
                    mock.patch.object(protection, "pick_blocked_names", return_value=picked), \
                    mock.patch.object(protection, "query_dns", side_effect=[normal, listed]):
                result = protection._run_self_test(Lists([] if picked is None else [SITE]), None)
            yield from (result["summary"], result["allowed_test"]["detail"], result["blocked_test"]["detail"])
    # A new home without internet: the filter runs, but has no lists and nobody to ask.
    with mock.patch.object(config, "DNS_ENABLED", True), \
            mock.patch.object(protection, "query_dns", side_effect=TimeoutError()), \
            mock.patch.object(protection, "_filter_is_running", return_value=True):
        yield protection._run_self_test(Lists([]), None)["summary"]


def _address(_conn) -> Iterator[str]:
    """What is said when this computer's own address changes, or a Mac holds Home Radar back."""
    from backend import protection
    from backend.monitor import address_guard, lan_access

    old, new = "192.168.1.50", "192.168.1.60"
    yield address_guard.ALERT_TITLE
    for changes in ({}, {"other_connection": True}, {"other_network": True}, {"used": False}):
        yield address_guard.alert_text(old, new, **changes)
    yield protection.moved_headline({"expected": old, "address": new})
    yield from (lan_access.BEGAN, lan_access.HOW_TO_END_IT, lan_access.ENDED)
    yield from (protection.HELD_BACK_HEADLINE, protection.HELD_BACK_IN_USE_HEADLINE)
    yield from (protection.NO_NETWORK_HEADLINE, protection.WAITING_HEADLINE, protection.OVERDUE_HEADLINE)


def _what_to_block(conn) -> Iterator[str]:
    """The timeline after someone changes which kinds of websites are blocked."""
    from backend import timeline
    from backend.api.category_routes import record_choice
    from backend.dns import category_lists

    for who in ("everyone at home", "one device", "Ana", PHONE):
        for mode in ("on", "off", None):
            for category in category_lists.ORDER:
                record_choice(conn, [category], who, mode)
        record_choice(conn, category_lists.ORDER[:2], who, None)
    for item in timeline.get_timeline(conn, limit=timeline.MAX_LIMIT)["items"]:
        yield from (item["title"], item["detail"])


# Services of the help list whose Spanish line keeps an English name in it, or is only that name.
# tests/test_essential_help.py checks that they have one.
NAMED_IN_ENGLISH = {
    "National Domestic Violence Hotline", "love is respect (dating abuse, for teens)", "The Trevor Project",
    "Nevada 211", "AT&T Wi-Fi calling",
}


def _always_reachable(_conn) -> Iterator[str]:
    """The help that is always reachable: its groups, its services and how to reach each one."""
    from backend.dns import essential

    yield from (label for _, label in essential.GROUPS)
    for service in essential.SERVICES:
        yield from {service.name} - NAMED_IN_ENGLISH
        yield from filter(None, (service.contact, service.spanish, service.note))


def _blocklists(_conn) -> Iterator[str]:
    from backend.dns import blocklists

    url = "https://lists.example/hosts"
    refused = urllib.error.HTTPError(url, 503, "down", Message(), None)
    for problem in (refused, ValueError("x"), OSError("x")):
        yield blocklists.friendly_update_error(url, problem)
    ok, failed = (blocklists.UpdateResult(url, 9, status) for status in ("ok", "error"))
    for results in ([ok], [failed], [ok, failed]):
        yield blocklists.summarize_update(results, 81234)["message"]


def _email(_conn) -> Iterator[str]:
    from backend.alerts.email_digest import friendly_error
    from backend.alerts.smtp_settings import SmtpSettings

    ready = SmtpSettings(host="smtp.example.com", from_addr="home@example.com", to="ana@example.com")
    problems: list[Exception] = [
        smtplib.SMTPAuthenticationError(535, b""), ssl.SSLError(), socket.gaierror(),
        smtplib.SMTPRecipientsRefused({}), smtplib.SMTPNotSupportedError(), smtplib.SMTPServerDisconnected(),
        TimeoutError(), ConnectionRefusedError(), smtplib.SMTPException(), RuntimeError(),
    ]
    for problem in problems:
        yield friendly_error(problem, ready)
        yield f"Weekly digest could not be sent: {friendly_error(problem, ready)}"
    restored = SmtpSettings(host="h", from_addr="a@b.c", to="a@b.c", username="ana", password_lost=True)
    for settings in (SmtpSettings(), SmtpSettings(host="h"), SmtpSettings(host="h", from_addr="a@b.c"), restored):
        yield settings.missing() or ""


def _this_computer(conn) -> Iterator[str]:
    from backend import maintenance
    from backend.monitor import blocklist_status as status

    low_disk = mock.Mock(free=1, total=100, used=99)
    missing, present = mock.Mock(**{"exists.return_value": False}), mock.Mock(**{"exists.return_value": True})
    for path, state in ((missing, status.FAILED), (present, status.FAILED), (present, status.NEVER_DOWNLOADED)):
        with mock.patch.object(maintenance, "_cached_quick_check", return_value="malformed"), \
                mock.patch.object(maintenance.shutil, "disk_usage", return_value=low_disk), \
                mock.patch.multiple(maintenance.config, DNS_ENABLED=True, BLOCKLIST_PATH=path), \
                mock.patch.object(status, "blocklist_status", return_value={"state": state}):
            yield from maintenance.health_report(conn)["warnings"]


REAL_FUNCTIONS = (
    _alerts, _timeline, _weekly_summary, _trust, _habits, _internet_health, _checks, _bedtimes,
    _outside_connections, _protection, _address, _what_to_block, _always_reachable, _blocklists, _email, _this_computer,
)


def _notes() -> dict[str, Any]:
    """{feature: its SentenceNotes}"""
    from backend import features

    return features.sentence_notes()


def internal() -> dict[str, str]:
    """INTERNAL, with what the feature files add."""
    return INTERNAL | {text: why for notes in _notes().values() for text, why in notes.internal.items()}


def from_real_functions() -> tuple[set[str], list[dict[str, Any]]]:
    """(sentences, the devices they are about, as the API sends them beside the text)."""
    from backend.db import models
    from backend.insights.naming import identities

    found: set[str] = set()
    devices: dict[str, dict[str, Any]] = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        collectors = [(function.__name__, function) for function in REAL_FUNCTIONS]
        collectors += [(f"feature-{name}", notes.collect) for name, notes in _notes().items() if notes.collect]
        for name, collect in collectors:
            path = str(Path(folder) / f"{name}.db")
            models.init_db(path)
            with models.get_conn(path) as conn:
                found.update(collect(conn))
                ids = [row["id"] for row in conn.execute("SELECT id FROM devices")]
                devices.update((known["display_name"], known) for known in identities(conn, ids).values())
    return found, [devices[name] for name in sorted(devices)]


# --------------------------------------------------------- form validation

def from_form_rules() -> set[str]:
    """What the API answers when a value breaks a rule of any request form."""
    from pydantic import TypeAdapter, ValidationError

    import backend.api

    modules = [importlib.import_module(f"backend.api.{info.name}") for info in pkgutil.iter_modules(backend.api.__path__)]
    # The combined router holds the others, not routes of its own; theirs are listed module by module.
    routes = [route for module in modules if hasattr(module, "router") for route in module.router.routes
              if hasattr(route, "dependant")]
    found: set[str] = set()
    for param in (param for route in routes for param in route.dependant.body_params):
        form = TypeAdapter(param.field_info.annotation)
        schema = form.json_schema()
        wrong = [{name: value} for name, rule in schema.get("properties", {}).items()
                 for value in _breaking(rule, schema.get("$defs", {}))]
        for values in [{}, *wrong]:
            try:
                form.validate_python(values)
            except ValidationError as problem:
                found.update(str(error["msg"]) for error in problem.errors())
    return {message.removeprefix("Value error, ") for message in found}


def _breaking(rule: dict[str, Any], definitions: dict[str, Any]) -> list[Any]:
    """Values that break each limit in one property's JSON schema."""
    if "$ref" in rule:
        rule = definitions[rule["$ref"].rsplit("/", 1)[-1]]
    if "anyOf" in rule:
        return [value for option in rule["anyOf"] for value in _breaking(option, definitions)]
    bad: list[Any] = []
    if "maximum" in rule:
        bad.append(rule["maximum"] + 1)
    if "minimum" in rule:
        bad.append(rule["minimum"] - 1)
    if "maxLength" in rule:
        bad.append("x" * (rule["maxLength"] + 1))
    if "minLength" in rule:
        bad.append("")
    if "enum" in rule or "const" in rule or "pattern" in rule or rule.get("type") in ("integer", "boolean"):
        bad.append("?")
    if rule.get("type") == "string":
        bad.append(5)
    return bad


# ------------------------------------------------- refusals and event notes

# Calls whose text ends up on screen: {name: (positions, keyword names)}.
SINKS: dict[str, tuple[tuple[int, ...], tuple[str, ...]]] = {
    "HTTPException": ((1,), ("detail",)),
    "ValueError": ((0,), ()),
    "LookupError": ((0,), ()),
    "DeleteRefused": ((1,), ()),
    "UnsafeListError": ((1,), ()),
    "CannotConfirm": ((0,), ()),
    "RuntimeError": ((0,), ()),
    "EmailSendError": ((0,), ()),
    "UpdateResult": ((4,), ("friendly_error",)),
    "record_event": ((2,), ("detail",)),
    "_record_allowlist_change": ((0,), ()),
    "error_body": ((1,), ()),
    "create_alert": ((3, 4), ("title", "description")),
    "create_alert_once": ((3, 4), ("title", "description")),
}

# Files not read for sentences, and why.
NOT_READ = {
    "backend/features/__init__.py": "what stops a program that has a mistake in a feature file",
    "backend/discovery/classifier_data.py": "checks its own tables when the program starts",
    "backend/monitor/household_grade.py": "the dashboard words the grade itself, from each action's id and numbers",
    "backend/timeline.py": "every entry is collected by running it, in _timeline() and _weekly_summary()",
    "backend/monitor/threat_intel.py": "raw facts from the reputation service, kept with the log entry",
}

# Answer fields and variables that hold a sentence for the family.
SHOWN_AS = {"detail", "message", "explanation", "status_action"}

# What stands in for each value inside a sentence, by the expression that produces it.
SAMPLES: dict[str, tuple[str, ...]] = {
    "message": ("Login was rejected",),
    "field": ("block_canaries",),
    "', '.join(sorted(unknown))": ("speed",),
    "fake_ip": (ADDRESS,),
    "destination_ip": (ADDRESS,),
    "source": ("192.168.1.20", "A device on your network", "a device on your network"),
    "source_ip": ("192.168.1.20",),
    "MALICIOUS_ATTEMPTS": ("3",),
    "deauth_description(34, 34, True)": ("",),
    "query.domain": (SITE,),
    "who": (PHONE, "192.168.1.20"),
    "device_id": ("12",),
    "MAX_DEVICE_NAME": ("64",),
    "item[:60]": ("bad site",),
    "host[:60]": ("my nas",),
    "host[:120]": ("988lifeline.org",),
    "domain": ("988lifeline.org",),
    "site": (SITE,),
    "address[:60]": ("10.0.0",),
    "part": ("dns.example",),
    "what": ("Timezone", "Email address", "Household name"),
    "_MAX_CUSTOM_DNS_ENTRIES": ("500",),
    "prefix": ("school", "weekend"),
    "body.name": ("Ana",),
    "body.role": ("kid", "teen", "adult", "guest"),
    "person['name']": ("Ana",),
    "PAUSE_WORDS[body.duration]": ("for 15 minutes", "for 1 hour", "until tomorrow", "until someone turns it back on"),
    "clean": ("example.com",),
    "how": ("allowed for a while", "always allowed"),
    "_scope_words(body.scope, device)": ("for the whole household", "on one device", f"on {PHONE}"),
    "', '.join(MODES)": ("off, block, guest_limited",),
    "MAX_GUEST_HOURS": ("168",),
    "reputation.source": ("AbuseIPDB",),
    "reputation.confidence": ("91",),
    "value": ("yesterday",),
    "hour": ("3",),
    "', '.join(DURATIONS)": ("15m, 1h",),
    "count": ("3",),
    "noun": ("devices",),
    "description": ("",),
    "note": ("",),
    "device_display_name(device)": (PHONE,),
    "name": ("Den TV",),
    "ip": ("192.168.1.20",),
    "check": ("malformed",),
    "cfg.to": ("ana@example.com",),
    "domain_count": ("81,234",),
    "len(failed)": ("1",),
    "len(results)": ("2",),
    "exc.strerror or exc": ("Permission denied", "Address already in use"),
    "self.address[1]": ("53",),
    "reading.address": ("192.168.1.60",),
}


# Texts an update leaves behind in the database, in the words of the version that wrote
# them. Nothing in backend/ says them any more, but a family still reads them.
WRITTEN_BEFORE = (
    "Phone (private address) joined the network at 192.168.1.20 (aa:bb:cc:dd:ee:ff) and looks like a phone (80% sure)."
    " It uses a private (randomized) Wi-Fi address, which phones and laptops do by default."
    " It may be Ana's iPhone reconnecting with a new private address.",
    "It may be an existing device reconnecting with a new private address.",
    "Your internet was down for 40 minutes at 9:05 AM",
    "Your internet was slow for 12 minutes at 1:15 PM",
    "Your internet was slow for 12 minutes at 9:15 AM",
    "Found 2 thing(s) to look at on your router.",
    "Found 2 thing(s) to look at on your router, including 1 port(s) open to the internet.",
    "Needs attention soon: Found 2 thing(s) to look at on your router.",
    "Needs attention soon: Found 2 thing(s) to look at on your router, including 1 port(s) open to the internet.",
    "Espressif iot device joined the network at 192.168.1.20 (aa:bb:cc:dd:ee:ff) and looks like a iot device.",
    "Home Radar found 3 devices on your network. Review the list and approve the ones you recognize; you will only be"
    " alerted about new devices from now on.",
)

# Sentences written for the log or for whoever calls the API by hand. No screen of the
# dashboard can bring one up, so they stay in English.
INTERNAL = {
    "First seen at 192.168.1.20": "the timeline says it in its own words",
    "First seen": "the timeline says it in its own words",
    "Bedtime starts and ends at the same time, so it never blocks anything. Pick different times, or pause the"
    " device to block it all day.": "the dashboard words this state itself",
    "Quarantine is off by default because a device that is suddenly offline can lock a family out of smart-home or"
    " work equipment. When on, only devices first seen AFTER it is enabled wait for your approval; devices already"
    " on your network, this appliance and your router are never quarantined. Turning it off releases everyone.":
        "the dashboard explains quarantine itself",
    "CISA catalog source URL must not contain credentials": "a configured address, checked before a download",
    "CISA catalog source must use an absolute HTTPS URL": "a configured address, checked before a download",
    "blocklist source URLs must not contain credentials": "a configured address, checked before a download",
    "blocklist sources must use an absolute HTTPS URL": "a configured address, checked before a download",
    "reply to another question": "a stray packet; the self-test reports a filter that is not answering",
    "DNS request contains no question": "a malformed packet, dropped by the DNS server",
    "XML with DOCTYPE/ENTITY declarations is not accepted": "a router's answer, refused by the checkup",
    "an Isolation Forest needs at least two samples": "a check inside the habit model",
    "duration must be one of 15m, 1h": "the request form already refuses other values",
    "fit() must be called before score()": "a check inside the habit model",
    "backup integrity check failed: malformed": "a failed backup is reported by the maintenance log",
    "authorization state must be 0, 1, or 2": "the request form already refuses other values",
    "no local hour 3 in the last two days": "a check inside the demo",
    "no previous digest moment": "cannot happen: every week has a digest day",
    "no upcoming digest moment": "cannot happen: every week has a digest day",
}


class Unsampled(Exception):
    """An f-string value with no entry in SAMPLES."""


def _is_text(node: ast.AST) -> bool:
    return isinstance(node, (ast.JoinedStr, ast.BinOp, ast.IfExp)) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str))


def _wordings(node: ast.AST) -> list[str]:
    """Every sentence an expression can produce, with samples for its values."""
    if isinstance(node, ast.IfExp):  # a branch that only passes text on is collected where it is written
        return [text for branch in (node.body, node.orelse) if _is_text(branch) for text in _wordings(branch)]
    values = {ast.unparse(part.value) for part in ast.walk(node)
              if isinstance(part, ast.FormattedValue) and not _is_text(part.value)}
    values |= {ast.unparse(side) for part in ast.walk(node) if isinstance(part, ast.BinOp)
               for side in (part.left, part.right) if not _is_text(side)}
    values |= {ast.unparse(branch) for part in ast.walk(node) if isinstance(part, ast.IfExp)
               for branch in (part.body, part.orelse) if not _is_text(branch)}
    samples = SAMPLES | {name: words for notes in _notes().values() for name, words in notes.samples.items()}
    missing = sorted(values - samples.keys())
    if missing:
        raise Unsampled("}, {".join(missing))
    names = sorted(values)
    chosen = itertools.product(*(samples[name] for name in names))
    return [text for choice in chosen for text in _filled(node, dict(zip(names, choice, strict=True)))]


def _filled(node: ast.AST, values: dict[str, str]) -> list[str]:
    if isinstance(node, ast.Constant):
        return [str(node.value)]
    if isinstance(node, ast.IfExp):
        return _filled(node.body, values) + _filled(node.orelse, values)
    if isinstance(node, (ast.BinOp, ast.JoinedStr)):
        parts = [node.left, node.right] if isinstance(node, ast.BinOp) else node.values
        return ["".join(words) for words in itertools.product(*(_filled(part, values) for part in parts))]
    if isinstance(node, ast.FormattedValue):
        words = _filled(node.value, values)
        return [repr(word) for word in words] if node.conversion == ord("r") else words
    return [values[ast.unparse(node)]]


def _shown_by(node: ast.AST) -> list[ast.expr]:
    """The parts of one syntax node whose text can reach the screen."""
    if isinstance(node, ast.Dict):
        return [value for key, value in zip(node.keys, node.values, strict=True) if getattr(key, "value", None) in SHOWN_AS]
    if isinstance(node, ast.Assign):
        targets = [getattr(target, "id", "") for target in node.targets]
        targets += [getattr(target.slice, "value", "") for target in node.targets if isinstance(target, ast.Subscript)]
        return [node.value] if SHOWN_AS.intersection(targets) else []
    if not isinstance(node, ast.Call):
        return []
    called = getattr(node.func, "id", getattr(node.func, "attr", ""))
    if called == "append" and "warnings" in ast.unparse(node.func):
        return [*node.args]
    if called == "record_event" and getattr(node.args[1], "value", None) in (*_never_on_the_timeline(), *REWORDED):
        return []
    positions, keywords = SINKS.get(called, ((), ()))
    return [node.args[i] for i in positions if i < len(node.args)] + [
        word.value for word in node.keywords if word.arg in keywords]


# Events whose note is only a marker: the timeline says it in its own words, collected in _timeline().
REWORDED = ("authorization_changed", "device_paused", "device_resumed")


def _never_on_the_timeline() -> tuple[str, ...]:
    from backend.timeline import _NOISE_EVENTS

    return _NOISE_EVENTS


def _either(shown: ast.expr) -> list[ast.expr]:
    """Both texts of ``TRIED if blocked else USING``."""
    if isinstance(shown, ast.IfExp) and any(isinstance(half, ast.Name) for half in (shown.body, shown.orelse)):
        return [*_either(shown.body), *_either(shown.orelse)]
    return [shown]


def from_source() -> tuple[set[str], list[str]]:
    """(sentences written straight into the source, f-string values that need a sample)."""
    found: set[str] = set()
    unsampled: list[str] = []
    for path in sorted(BACKEND.rglob("*.py")):
        name = path.relative_to(ROOT).as_posix()
        if name in NOT_READ:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            for shown in itertools.chain.from_iterable(map(_either, _shown_by(node))):
                if isinstance(shown, ast.Name) and shown.id.isupper():
                    found.add(getattr(importlib.import_module(name[:-3].replace("/", ".")), shown.id))
                elif _is_text(shown):
                    try:
                        found.update(_wordings(shown))
                    except Unsampled as missing:
                        unsampled.append(f"{name}:{shown.lineno}: {{{missing}}}")
    return found, unsampled


# ------------------------------------------------------------------- output

def collect() -> tuple[list[str], list[dict[str, Any]], list[str]]:
    """(every sentence, sorted; the sample home's devices; f-string values that still need a sample)."""
    logging.disable(logging.CRITICAL)
    try:
        importlib.import_module("backend.main")  # first: it fixes the order modules load in
        written, unsampled = from_source()
        told, devices = from_real_functions()
        every = written | told | from_form_rules() | set(WRITTEN_BEFORE)
    finally:
        logging.disable(logging.NOTSET)
    every = {text.strip() for text in every if re.search(r"[A-Za-z]{3}", text)}
    gone = sorted(INTERNAL.keys() - every)
    if gone:
        raise SystemExit("INTERNAL in scripts/gen_backend_sentences.py lists text the backend no longer writes:\n  "
                         + "\n  ".join(gone))
    return sorted(every - internal().keys()), devices, unsampled


def render() -> str:
    sentences, devices, unsampled = collect()
    if unsampled:
        raise SystemExit("Add a sample to SAMPLES in scripts/gen_backend_sentences.py for:\n  "
                         + "\n  ".join(unsampled))
    return json.dumps({"devices": devices, "sentences": sentences}, indent=1, ensure_ascii=False) + "\n"


def main() -> int:
    content = render()
    if "--check" in sys.argv[1:]:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != content:
            print(f"{OUT.relative_to(ROOT)} is stale; run python3 scripts/gen_backend_sentences.py")
            return 1
        print(f"{OUT.relative_to(ROOT)} is up to date")
        return 0
    OUT.write_text(content, encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)} ({len(json.loads(content)['sentences'])} sentences)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
