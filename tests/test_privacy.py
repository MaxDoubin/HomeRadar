import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from backend import config, maintenance, privacy, services
from backend.db import models

SECRET = "planted-secret-planted-secret"
SMTP_PASS = "smtp-pass-xyz-123"


def _ts(days_ago=0):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


def _conn(db_path):
    return models.get_conn(db_path)


def _seed(db_path):
    with _conn(db_path) as conn:
        conn.execute(
            "INSERT INTO devices (id, mac, first_seen, last_seen) VALUES (1,'aa:bb:cc:dd:ee:ff',?,?)",
            (_ts(), _ts()),
        )
        for d in (0, 100):
            conn.execute("INSERT INTO traffic_logs (device_id, domain, created_at) VALUES (1,'a.com',?)", (_ts(d),))
            conn.execute("INSERT INTO events (device_id, event_type, created_at) VALUES (1,'new_device',?)", (_ts(d),))
            conn.execute("INSERT INTO alerts (device_id, title, is_resolved, created_at) VALUES (1,'t',1,?)", (_ts(d),))
            conn.execute("INSERT INTO health_samples (created_at, dns_ok) VALUES (?,1)", (_ts(d),))
        conn.execute("INSERT INTO seen_domains VALUES (1,'a.com',?)", (_ts(100),))
        conn.execute("INSERT INTO device_habits (device_id, last_explanation) VALUES (1,'made 40 requests')")
        conn.execute("INSERT INTO habit_flagged_hours VALUES (1,?)", (_ts(3),))
        conn.execute("INSERT INTO health_outages (cause, started_at, ended_at) VALUES ('dns',?,?)", (_ts(400), _ts(399)))
        models.set_settings(conn, {"household_name": "Home", "api_secret_thing": SECRET, "smtp_password": SECRET})


def _count(db_path, table):
    with _conn(db_path) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


ENDPOINTS = [
    ("get", "/privacy/connections", None),
    ("get", "/privacy/retention", None),
    ("put", "/privacy/retention", {"traffic_days": 5}),
    ("patch", "/privacy/retention", {"traffic_days": 5}),
    ("post", "/privacy/delete-history/request", {}),
    ("post", "/privacy/delete-history", {"confirmation_token": "x"}),
    ("get", "/privacy/export", None),
]


@pytest.mark.parametrize("method,path,body", ENDPOINTS)
def test_auth_required(client, method, path, body):
    kwargs = {"json": body} if body is not None else {}
    assert getattr(client, method)(path, **kwargs).status_code in (401, 403)


# ---------------------------------------------------------------- connections
def test_connections_reflect_config(client, auth_headers, monkeypatch, db_path):
    monkeypatch.setattr(config, "BLOCKLIST_AUTO_UPDATE", False)
    # Off means off only once the list is here: a missing one is always fetched once.
    monkeypatch.setattr(services.blocklists, "_domains", {"ads.example"})
    monkeypatch.setattr(config, "BLOCKLIST_URLS", ["https://user:pw@lists.example/a.txt?token=abc"])
    monkeypatch.setattr(config, "ABUSEIPDB_API_KEY", "")
    monkeypatch.setattr(config, "SMTP_HOST", "")
    monkeypatch.setattr(config, "HEALTH_HTTPS_PROBE_ENABLED", False)
    monkeypatch.setattr(config, "DNS_UPSTREAMS", ["9.9.9.9", "8.8.8.8"])
    data = client.get("/privacy/connections", headers=auth_headers).json()
    by_id = {c["id"]: c for c in data["connections"]}
    assert by_id["blocklist-1"]["enabled"] is False
    assert by_id["blocklist-1"]["destination"] == "https://lists.example/a.txt"
    assert by_id["abuseipdb"]["enabled"] is False
    assert by_id["smtp-digest"]["enabled"] is False
    assert by_id["health-https-probe"]["enabled"] is False
    assert by_id["dns-upstream-1"]["destination"].startswith("9.9.9.9")
    assert by_id["dns-upstream-2"]["destination"].startswith("8.8.8.8")
    assert data["never_sent"] and data["summary"]["total"] == len(data["connections"])
    for c in data["connections"]:
        for field in ("id", "name", "kind", "destination", "purpose", "enabled",
                      "last_used_at", "data_sent", "how_to_disable"):
            assert field in c
    text = json.dumps(data)
    assert "pw@" not in text and "token=abc" not in text


def test_connections_enabled_and_last_used(client, auth_headers, monkeypatch, db_path):
    monkeypatch.setattr(config, "BLOCKLIST_AUTO_UPDATE", True)
    monkeypatch.setattr(config, "BLOCKLIST_URLS", ["https://lists.example/a.txt"])
    monkeypatch.setattr(config, "ABUSEIPDB_API_KEY", "abuse-key-secret-9")
    monkeypatch.setattr(config, "SMTP_HOST", "mail.example")
    monkeypatch.setattr(config, "SMTP_PORT", 2525)
    monkeypatch.setattr(config, "SMTP_USERNAME", "smtp-user-zz")
    monkeypatch.setattr(config, "SMTP_PASSWORD", SMTP_PASS)
    with _conn(db_path) as conn:
        conn.execute("INSERT INTO blocklist_metadata (source, domain_count, status, error, updated_at) VALUES ('https://lists.example/a.txt',5,'ok',NULL,'2026-01-01T00:00:00')")
        conn.execute(
            "INSERT INTO threat_cache VALUES ('1.2.3.4','ip',0,0,'abuseipdb',NULL,'2099-01-01','2026-02-02T00:00:00')"
        )
        models.set_settings(conn, {"dns_upstream": "1.0.0.1"})
    data = client.get("/privacy/connections", headers=auth_headers).json()
    by_id = {c["id"]: c for c in data["connections"]}
    assert by_id["blocklist-1"]["enabled"] and by_id["blocklist-1"]["last_used_at"].startswith("2026-01-01")
    assert by_id["abuseipdb"]["enabled"] and by_id["abuseipdb"]["last_used_at"].startswith("2026-02-02")
    assert by_id["smtp-digest"]["destination"] == "mail.example:2525"
    assert "dns-upstream-2" not in by_id and by_id["dns-upstream-1"]["destination"].startswith("1.0.0.1")
    text = json.dumps(data)
    for secret in (SMTP_PASS, "abuse-key-secret-9", "smtp-user-zz"):
        assert secret not in text


def test_every_download_home_radar_makes_is_listed(client, auth_headers, db_path):
    from backend.dns import category_lists

    by_id = {c["id"]: c for c in client.get("/privacy/connections", headers=auth_headers).json()["connections"]}
    listed = {c["destination"] for c in by_id.values()}
    for sources in category_lists.SOURCES.values():
        assert {source.url for source in sources} <= listed
    # The dangerous-site list is always fetched; a category nobody blocks is not.
    assert by_id["category-threat-1"]["enabled"] is True
    assert by_id["category-gambling-1"]["enabled"] is False
    with _conn(db_path) as conn:
        models.set_settings(conn, {"protection_categories": json.dumps({"gambling": True})})
    again = client.get("/privacy/connections", headers=auth_headers).json()["connections"]
    assert {c["id"]: c for c in again}["category-gambling-1"]["enabled"] is True


def test_weekly_email_saved_in_settings_is_reported(client, auth_headers, monkeypatch, db_path):
    monkeypatch.setattr(config, "SMTP_HOST", "")
    never = client.get("/privacy/connections", headers=auth_headers).json()["never_sent"]
    assert any("list of devices" in item for item in never) and any("alerts" in item for item in never)
    with _conn(db_path) as conn:
        models.set_settings(conn, {"smtp_host": "mail.example", "smtp_from": "home@home.example",
                                   "digest_email": "me@home.example",
                                   "digest_last_sent_at": "2026-03-01T08:00:00+00:00"})
    data = client.get("/privacy/connections", headers=auth_headers).json()
    mail = {c["id"]: c for c in data["connections"]}["smtp-digest"]
    assert mail["enabled"] is True and mail["last_used_at"].startswith("2026-03-01")
    # The email names new devices and alerts, so those can't be on the "never" list.
    assert not any("list of devices" in item or "alerts" in item for item in data["never_sent"])


# ------------------------------------------------------------------ retention
def test_forgotten_websites_are_forgotten_everywhere(db_path):
    """The habit check's own list follows "how long to remember which websites"."""
    _seed(db_path)
    with _conn(db_path) as conn:
        conn.execute("INSERT INTO seen_domains VALUES (1,'long-gone.example',?)", (_ts(100),))
        conn.execute("INSERT INTO seen_domains VALUES (1,'last-week.example',?)", (_ts(7),))
        models.set_settings(conn, {"retention_traffic_days": 30})
        maintenance.cleanup_database(conn)
        left = {row[0] for row in conn.execute("SELECT domain FROM seen_domains")}
    assert left == {"a.com", "last-week.example"}  # a.com is still in the history


def test_retention_get_put_bounds(client, auth_headers):
    got = client.get("/privacy/retention", headers=auth_headers).json()
    assert got["traffic_days"] == config.TRAFFIC_RETENTION_DAYS
    assert got["bounds"]["alert_days"] == {"min": 7, "max": 730}
    assert got["defaults"]["health_days"] == config.HEALTH_RETENTION_DAYS
    ok = client.put("/privacy/retention", json={"traffic_days": 10, "alert_days": 30, "health_days": 3},
                    headers=auth_headers)
    assert ok.status_code == 200 and ok.json()["traffic_days"] == 10
    assert client.patch("/privacy/retention", json={"health_days": 5}, headers=auth_headers).json()["health_days"] == 5
    assert client.get("/privacy/retention", headers=auth_headers).json()["alert_days"] == 30
    for bad in ({"traffic_days": 0}, {"traffic_days": 366}, {"alert_days": 6},
                {"alert_days": 731}, {"health_days": 0}, {"health_days": 91}):
        assert client.put("/privacy/retention", json=bad, headers=auth_headers).status_code == 422


def test_maintenance_uses_retention(db_path):
    _seed(db_path)
    with _conn(db_path) as conn:
        models.set_settings(conn, {"retention_traffic_days": 365, "retention_alert_days": 7,
                                   "retention_health_days": 1})
        result = maintenance.cleanup_database(conn)
    assert result["traffic_removed"] == 0
    assert result["alerts_removed"] == 1  # the 100-day-old resolved alert
    assert result["health_removed"] == 2  # 100-day sample + old resolved outage
    assert _count(db_path, "traffic_logs") == 2
    with _conn(db_path) as conn:
        models.set_settings(conn, {"retention_traffic_days": 30})
        result = maintenance.cleanup_database(conn)
    assert result["traffic_removed"] == 1
    assert {"traffic_removed", "alerts_removed", "cache_removed"} <= set(result)


# ---------------------------------------------------------------- delete flow
def _request(client, headers, scope=None):
    body = {"scope": scope} if scope else {}
    r = client.post("/privacy/delete-history/request", json=body, headers=headers)
    assert r.status_code == 200
    return r.json()


def test_delete_default_traffic_only(client, auth_headers, db_path):
    _seed(db_path)
    req = _request(client, auth_headers)
    assert req["will_delete"]["traffic_logs"] == 2 and req["expires_at"]
    r = client.post("/privacy/delete-history", json={"confirmation_token": req["confirmation_token"]},
                    headers=auth_headers)
    assert r.status_code == 200 and r.json()["deleted"] == {
        "traffic_logs": 2, "seen_domains": 1, "device_habits": 1, "habit_flagged_hours": 1,
    }
    # The habit check kept its own copy of the website names; it has to go too.
    assert _count(db_path, "seen_domains") == 0 and _count(db_path, "device_habits") == 0
    assert _count(db_path, "traffic_logs") == 0
    assert _count(db_path, "alerts") == 2 and _count(db_path, "events") == 2
    assert _count(db_path, "devices") == 1
    with _conn(db_path) as conn:
        audit = json.loads(models.get_setting(conn, "last_history_delete"))
        assert audit["deleted"]["traffic_logs"] == 2
        assert models.get_setting(conn, "household_name") == "Home"


def test_delete_scope_selectivity(client, auth_headers, db_path):
    _seed(db_path)
    scope = ["alerts", "health"]
    req = _request(client, auth_headers, scope)
    r = client.post("/privacy/delete-history",
                    json={"confirmation_token": req["confirmation_token"], "scope": scope},
                    headers=auth_headers)
    assert r.status_code == 200
    assert _count(db_path, "alerts") == 0 and _count(db_path, "health_samples") == 0
    assert _count(db_path, "health_outages") == 0
    assert _count(db_path, "traffic_logs") == 2 and _count(db_path, "events") == 2
    with _conn(db_path) as conn:
        assert models.get_setting(conn, "pairing_token")  # never touched


def test_delete_bad_reused_expired_and_mismatched_token(client, auth_headers, db_path):
    _seed(db_path)
    body = lambda t, s=None: {"confirmation_token": t, **({"scope": s} if s else {})}  # noqa: E731
    assert client.post("/privacy/delete-history", json=body("nope"), headers=auth_headers).status_code == 403
    req = _request(client, auth_headers)
    assert client.post("/privacy/delete-history", json=body("wrong"), headers=auth_headers).status_code == 403
    assert client.post("/privacy/delete-history", json=body(req["confirmation_token"], ["events"]),
                       headers=auth_headers).status_code == 400
    assert _count(db_path, "traffic_logs") == 2
    assert client.post("/privacy/delete-history", json=body(req["confirmation_token"]),
                       headers=auth_headers).status_code == 200
    again = client.post("/privacy/delete-history", json=body(req["confirmation_token"]), headers=auth_headers)
    assert again.status_code == 403
    # expired
    req = _request(client, auth_headers)
    with _conn(db_path) as conn:
        stored = json.loads(models.get_setting(conn, privacy.TOKEN_SETTING))
        stored["expires_at"] = _ts(1)
        models.set_settings(conn, {privacy.TOKEN_SETTING: json.dumps(stored)})
    conn_events = _count(db_path, "events")
    r = client.post("/privacy/delete-history", json=body(req["confirmation_token"]), headers=auth_headers)
    assert r.status_code == 400 and "expired" in r.json()["detail"]
    assert _count(db_path, "events") == conn_events
    assert client.post("/privacy/delete-history", json={"confirmation_token": "x", "scope": ["devices"]},
                       headers=auth_headers).status_code == 422


# --------------------------------------------------------------------- export
def test_export_json_excludes_secrets(client, auth_headers, db_path, monkeypatch):
    _seed(db_path)
    monkeypatch.setattr(config, "SMTP_PASSWORD", SMTP_PASS)
    r = client.get("/privacy/export?format=json", headers=auth_headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert len(data["devices"]) == 1 and len(data["traffic_logs"]) == 2
    assert len(data["health_samples"]) == 2 and len(data["alerts"]) == 2
    assert data["settings"]["household_name"] == "Home"
    with _conn(db_path) as conn:
        pairing = models.get_setting(conn, "pairing_token")
    assert pairing
    for secret in (SECRET, SMTP_PASS, pairing):
        assert secret not in r.text
    assert "api_secret_thing" not in data["settings"]


def test_export_csv_zip_excludes_secrets(client, auth_headers, db_path, monkeypatch):
    _seed(db_path)
    monkeypatch.setattr(config, "SMTP_PASSWORD", SMTP_PASS)
    r = client.get("/privacy/export?format=csv", headers=auth_headers)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    assert "attachment" in r.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(archive.namelist())
    assert {"devices.csv", "traffic_logs.csv", "settings.csv", "health_samples.csv"} <= names
    combined = "".join(archive.read(n).decode() for n in names)
    with _conn(db_path) as conn:
        pairing = models.get_setting(conn, "pairing_token")
    for secret in (SECRET, SMTP_PASS, pairing):
        assert secret not in combined
    assert "household_name" in archive.read("settings.csv").decode()
    assert "aa:bb:cc:dd:ee:ff" in archive.read("devices.csv").decode()


def test_export_bad_format(client, auth_headers):
    assert client.get("/privacy/export?format=xml", headers=auth_headers).status_code == 422


def test_csv_export_neutralises_formulas(patched_db):
    import csv as _csv
    import io as _io
    import zipfile as _zip

    from backend import privacy
    from backend.db import get_conn

    with get_conn() as conn:
        conn.execute(
            "INSERT INTO events (event_type, detail, created_at) VALUES (?,?,datetime('now'))",
            ("x", "=HYPERLINK(\"http://evil\")"),
        )
        conn.commit()
        blob = privacy.export_csv_zip(conn)
    with _zip.ZipFile(_io.BytesIO(blob)) as z:
        rows = list(_csv.reader(_io.StringIO(z.read("events.csv").decode())))
    assert any(c.startswith("'=HYPERLINK") for r in rows for c in r)
    assert not any(c.startswith("=") for r in rows for c in r)


def test_secret_like_settings_hidden():
    from backend import privacy

    for key in ("smtp_password", "smtp_pass", "api_key", "auth_header", "pairing_code"):
        assert privacy.is_secret_setting(key)


def test_export_holds_every_table_with_household_data(db_path):
    """"What Home Radar has stored" has to mean all of it; only public lists are left out."""
    public_or_internal = {"cisa_kev", "blocklist_metadata", "threat_cache", "schema_version"}
    with _conn(db_path) as conn:
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        exported = privacy.export_data(conn)
    assert tables - public_or_internal - set(exported) == set()
