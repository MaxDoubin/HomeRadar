"""The weekly email in Spanish: nothing left in English, and no name rewritten."""
from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

import pytest

from backend.alerts import email_digest
from backend.alerts.digest_spanish import to_spanish
from backend.db import models
from backend.monitor import anomaly_detection
from backend.timeline import render_weekly_summary_text

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def generator():
    spec = importlib.util.spec_from_file_location("gen_backend_sentences", ROOT / "scripts/gen_backend_sentences.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _untranslated(text: str, devices=()) -> list[str]:
    """Lines with words in them that came out as they went in."""
    pairs = zip(text.split("\n"), to_spanish(text, devices).split("\n"), strict=True)
    return [before for before, after in pairs if before == after and re.search(r"[A-Za-z]", before)]


def _titles_in_source() -> set[str]:
    """Every title written out where an alert is raised: ``title="…"`` or ``ALERT_TITLE``."""
    found = set()
    for path in (ROOT / "backend").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("ALERT_TITLE", "TRIED_TITLE"):
                value = node.value
            elif isinstance(node, ast.Call) and "create_alert" in getattr(node.func, "attr", ""):
                value = next((word.value for word in node.keywords if word.arg == "title"), None)
            else:
                continue
            if isinstance(value, ast.Constant):
                found.add(value.value)
            elif isinstance(value, ast.JoinedStr) and ": " in str(getattr(value.values[0], "value", "")):
                found.add(value.values[0].value)
    return found


def _device(conn, number: int, **known) -> int:
    fields = {"hostname": None, "vendor": None, "device_type": "unknown", **known}
    custom = fields.pop("custom_name", None)
    device_id = models.upsert_device(
        conn, f"24:0A:C4:00:00:{number:02X}", f"192.168.1.{number}",
        fields["hostname"], fields["vendor"], device_type=fields["device_type"],
    )
    if custom:
        conn.execute("UPDATE devices SET custom_name = ? WHERE id = ?", (custom, device_id))
    return device_id


def test_every_line_of_a_busy_week_is_in_spanish(db_path):
    with models.get_conn(db_path) as conn:
        sensor = _device(conn, 21, vendor="Espressif Inc.", device_type="iot_device")
        _device(conn, 22, vendor="Espressif Inc.", device_type="iot_device")
        _device(conn, 23, custom_name="Kids smart device", device_type="tablet")
        _device(conn, 24, hostname="office-4f", device_type="printer")
        models.create_alert(conn, sensor, "warning", "Suspicious connection: 203.0.113.9", "Something happened")
        for _ in range(3):
            models.log_traffic(conn, device_id=sensor, dest_ip="203.0.113.9", was_blocked=True, threat_level="critical")
        subject, body = email_digest._compose(conn)
        devices = [dict(row) for row in conn.execute("SELECT * FROM devices")]
        spanish_subject, spanish = email_digest.build_digest(conn, "es")

    assert _untranslated(subject) == [] and _untranslated(body, devices) == []
    assert "resumen semanal de Home Radar" in spanish_subject
    assert "- [ADVERTENCIA] Conexión sospechosa (Dispositivo inteligente Espressif)" in spanish
    assert "- Kids smart device" in spanish
    assert "- office-4f (impresora)" in spanish
    assert "Se conectaron 4 dispositivos nuevos a tu red" in spanish
    assert "smart device" not in spanish.replace("Kids smart device", "")


@pytest.mark.parametrize("amount", [0, 1, 2, 1500])
def test_the_week_in_every_quantity(db_path, amount):
    """Each highlight, headline and row of numbers, in the singular and the plural."""
    from backend import timeline

    names = ("new_devices", "approvals", "blocks", "alerts_raised", "alerts_resolved", "threats_stopped",
             "trackers_blocked", "protection_changes", "pauses", "score_changes")
    period = {"start": "2026-09-01T00:00:00+00:00", "end": "2026-09-08T00:00:00+00:00"}
    with models.get_conn(db_path) as conn:
        _device(conn, 21, vendor="Espressif Inc.", device_type="iot_device")
        found = [timeline._highlights(conn, {**dict.fromkeys(names, 0), name: amount}, period["start"], period["end"])[0]
                 for name in names]
        lines = [line for some in found for line in some]
    for joined, threats, alerts in [(amount, amount, amount), (amount, 0, amount), (amount, 0, 0), (0, 0, amount), (0, amount, 0)]:
        counts = {**dict.fromkeys(names, amount), "new_devices": joined, "threats_stopped": threats, "alerts_raised": alerts}
        text = render_weekly_summary_text({
            "period": period, "counts": counts, "highlights": lines, "headline": timeline._headline(counts),
        })
        assert _untranslated(text) == []


def test_every_alert_the_appliance_raises_has_a_spanish_title(generator, db_path):
    with models.get_conn(db_path) as conn:
        for write in (generator._alerts, generator._habits, generator._internet_health):
            list(write(conn))
        conn.execute("UPDATE alerts SET created_at = strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')")
        titles = {row[0] for row in conn.execute("SELECT DISTINCT title FROM alerts")} | _titles_in_source()
        titles |= {title for title, _ in anomaly_detection._METRIC_TEXT.values()}
        devices = [dict(row) for row in conn.execute("SELECT * FROM devices")]
    assert len(titles) >= 14
    left = [title for title in titles if _untranslated(f"- [INFO] {title.split(': ')[0]}", devices)
            or title.split(": ")[0] in to_spanish(f"- [INFO] {title.split(': ')[0]}", devices)]
    assert left == []


def test_a_chosen_name_is_never_translated_and_a_description_always_is():
    camera = {"device_type": "camera", "vendor": "Hangzhou Ezviz"}
    chosen = {"custom_name": "Ring camera", "device_type": "iot_device"}
    ring = {"device_type": "camera", "vendor": "Ring LLC"}
    assert to_spanish("- [INFO] New device connected (Ring camera)", [chosen]) == "- [INFORMACIÓN] Se conectó un dispositivo nuevo (Ring camera)"
    # Two devices with the same words, one of them chosen: they stay a name.
    assert "(Ring camera)" in to_spanish("- [INFO] New device connected (Ring camera)", [chosen, ring])
    assert "(Cámara" in to_spanish(f"- [INFO] New device connected ({email_digest.device_display_name(camera)})", [camera])
    assert to_spanish("- [INFO] A line from a newer version") == "- [INFORMACIÓN] A line from a newer version"


def test_a_device_cannot_write_lines_into_the_email(db_path):
    with models.get_conn(db_path) as conn:
        device = _device(conn, 21, hostname="tv\n- [CRITICAL] Call this number")
        models.create_alert(conn, device, "info", "New device connected", None)
        for language in ("en", "es"):
            _, body = email_digest.build_digest(conn, language)
            assert not [line for line in body.split("\n") if line.startswith(("- [CRITICAL]", "- [AMENAZA]"))]


def test_the_email_names_devices_and_leaves_addresses_out(db_path):
    with models.get_conn(db_path) as conn:
        device = _device(conn, 21, hostname="kitchen-cam", device_type="camera")
        models.create_alert(conn, device, "warning", "Blocked a dangerous website: private.example", "192.168.1.21 asked for it")
        _, body = email_digest.build_digest(conn)
    assert "- kitchen-cam (camera)" in body
    assert "- [WARNING] Blocked a dangerous website (kitchen-cam)" in body
    assert "private.example" not in body and "192.168.1.21" not in body


def test_the_chosen_language_is_used_by_preview_send_and_test(client, auth_headers, db_path, monkeypatch):
    sent = []
    monkeypatch.setattr(email_digest, "deliver", lambda _cfg, message: sent.append(message))
    monkeypatch.setattr("backend.api.email_routes.deliver", lambda _cfg, message: sent.append(message))
    client.put("/settings/email", headers=auth_headers,
               json={"host": "mail.example.com", "from": "radar@example.com", "to": "family@example.com"})
    client.patch("/settings", headers=auth_headers, json={"digest_email": "family@example.com"})
    assert client.get("/settings").json()["digest_language"] == ""
    assert client.get("/digest/preview").json()["language"] == "en"
    assert "Puntuación de seguridad" in client.get("/digest/preview?language=es").json()["body"]
    assert client.get("/digest/preview?language=fr").status_code == 422

    assert client.patch("/settings", headers=auth_headers, json={"digest_language": "fr"}).status_code == 422
    assert client.patch("/settings", headers=auth_headers, json={"digest_language": "es"}).json()["digest_language"] == "es"
    assert client.get("/digest/preview").json()["language"] == "es"
    assert client.post("/digest/send", headers=auth_headers).status_code == 200
    assert client.post("/digest/send?language=en", headers=auth_headers).status_code == 200
    assert client.post("/settings/email/test", headers=auth_headers).json()["ok"] is True
    with models.get_conn(db_path) as conn:
        email_digest.send_digest(conn)  # as the weekly schedule calls it
    subjects = [message["Subject"] for message in sent]
    assert "resumen semanal" in subjects[0] and "digest" in subjects[1]
    assert subjects[2] == "Correo de prueba de Home Radar"
    assert "resumen semanal" in subjects[3]


def test_setup_keeps_the_language_the_family_was_reading(client, auth_headers):
    body = {"household_name": "Casa", "digest_email": "family@example.com", "dns_upstream": "1.1.1.1", "digest_language": "es"}
    assert client.post("/setup", headers=auth_headers, json=body).status_code == 200
    assert client.get("/settings").json()["digest_language"] == "es"
