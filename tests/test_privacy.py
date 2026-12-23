import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from backend import config, maintenance, privacy, services
from backend.db import models
from backend.insights import demo_household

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
def test_a_sample_that_came_with_the_program_is_not_a_download(client, auth_headers, db_path):
    def cisa():
        items = client.get("/privacy/connections", headers=auth_headers).json()["connections"]
        return next(item for item in items if item["id"] == "cisa-kev")

    with _conn(db_path) as conn:
        demo_household._seed_kev_sample(conn)
    assert cisa()["last_used_at"] is None
    with _conn(db_path) as conn:
        models.set_settings(conn, {"cisa_kev_catalog_is_sample": "false"})  # as a real download does
    assert cisa()["last_used_at"] is not None
    assert "once a week" in cisa()["data_sent"]  # it runs by itself, not only when asked


def test_connections_reflect_config(client, auth_headers, monkeypatch, db_path):
    monkeypatch.setattr(config, "BLOCKLIST_AUTO_UPDATE", False)
    # Off means off only once the list is here: a missing one is always fetched once.
    monkeypatch.setattr(services.blocklists, "_domains", {"ads.example"})
    monkeypatch.setattr(config, "BLOCKLIST_URLS", ["https://user:pw@lists.example/a.txt?token=abc", "https://more.example/b.txt"])
    monkeypatch.setattr(config, "ABUSEIPDB_API_KEY", "")
    monkeypatch.setattr(config, "SMTP_HOST", "")
    monkeypatch.setattr(config, "HEALTH_HTTPS_PROBE_ENABLED", False)
    monkeypatch.setattr(config, "DNS_UPSTREAMS", ["9.9.9.9", "8.8.8.8"])
    data = client.get("/privacy/connections", headers=auth_headers).json()
    by_id = {c["id"]: c for c in data["connections"]}
    # Not fetched any more, but in use: "off" would read as protection being off.
    lists = by_id["blocklists"]
    assert lists["enabled"] is False and lists["state"] == "downloaded"
    # One entry, every address, and no names or passwords from the settings.
    assert lists["destinations"] == ["https://lists.example/a.txt", "https://more.example/b.txt"]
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
    assert by_id["blocklists"]["enabled"] and by_id["blocklists"]["last_used_at"].startswith("2026-01-01")
    assert by_id["abuseipdb"]["enabled"] and by_id["abuseipdb"]["last_used_at"].startswith("2026-02-02")
    assert by_id["smtp-digest"]["destination"] == "mail.example:2525"
    assert "dns-upstream-2" not in by_id and by_id["dns-upstream-1"]["destination"].startswith("1.0.0.1")
    text = json.dumps(data)
    for secret in (SMTP_PASS, "abuse-key-secret-9", "smtp-user-zz"):
        assert secret not in text


def test_every_download_home_radar_makes_is_listed(client, auth_headers, db_path):
    from backend.dns import category_lists

    by_id = {
        c["id"]: c
        for c in client.get("/privacy/connections", headers=auth_headers).json()["connections"]
    }
    listed = {url for c in by_id.values() for url in c.get("destinations", [c["destination"]])}
    names = [c["name"] for c in by_id.values()]
    assert len(names) == len(set(names))  # nobody has to tell two equal entries apart
    for sources in category_lists.SOURCES.values():
        assert {source.url for source in sources} <= listed
    # The dangerous-site list is always fetched; a category nobody blocks is not.
    assert by_id["category-threat"]["state"] == "in_use"
    assert by_id["category-gambling"]["state"] == "off"
    with _conn(db_path) as conn:
        models.set_settings(conn, {"protection_categories": json.dumps({"gambling": True})})
    again = client.get("/privacy/connections", headers=auth_headers).json()["connections"]
    assert {c["id"]: c for c in again}["category-gambling"]["state"] == "in_use"


def test_a_dangerous_list_that_is_here_is_never_called_off(client, auth_headers, monkeypatch):
    """Automatic updates are off by default. The list keeps blocking all the same."""
    monkeypatch.setattr(config, "BLOCKLIST_AUTO_UPDATE", False)
    monkeypatch.setattr(services.categories, "downloaded_count", lambda _category: 0)

    def dangerous():
        found = client.get("/privacy/connections", headers=auth_headers).json()["connections"]
        return {c["id"]: c for c in found}["category-threat"]

    assert dangerous()["state"] == "in_use"  # never fetched: it is about to be, once
    monkeypatch.setattr(services.categories, "downloaded_count", lambda _category: 5)
    assert dangerous()["state"] == "downloaded" and dangerous()["enabled"] is False
    monkeypatch.setattr(config, "BLOCKLIST_AUTO_UPDATE", True)
    assert dangerous()["state"] == "in_use"


def test_weekly_email_saved_in_settings_is_reported(client, auth_headers, monkeypatch, db_path):
    monkeypatch.setattr(config, "SMTP_HOST", "")
    never = client.get("/privacy/connections", headers=auth_headers).json()["never_sent"]
    assert any("list of devices" in item for item in never) and any("alerts" in item for item in never)
    with _conn(db_path) as conn:
        models.set_settings(
            conn,
            {
                "smtp_host": "mail.example",
                "smtp_from": "home@home.example",
                "digest_email": "me@home.example",
                "digest_enabled": "true",
                "digest_last_sent_at": "2026-03-01T08:00:00+00:00",
            },
        )
    data = client.get("/privacy/connections", headers=auth_headers).json()
    mail = {c["id"]: c for c in data["connections"]}["smtp-digest"]
    assert mail["enabled"] is True and mail["last_used_at"].startswith("2026-03-01")
    # The email names new devices and alerts, so those can't be on the "never" list.
    assert not any("list of devices" in item or "alerts" in item for item in data["never_sent"])


def test_the_never_sent_list_holds_for_the_email_itself(client, auth_headers, monkeypatch, db_path):
    """The email names devices and alerts, never the website an alert is about."""
    from backend.alerts.email_digest import build_digest

    monkeypatch.setattr(config, "SMTP_HOST", "")
    with _conn(db_path) as conn:
        device = models.upsert_device(
            conn, "02:00:00:00:00:97", "192.168.1.78", "kids-tablet", None
        )
        models.create_alert(
            conn,
            device_id=device,
            severity="warning",
            title="Blocked a dangerous website: malware.example",
            description="kids-tablet tried to reach malware.example.",
        )
        models.set_settings(
            conn,
            {
                "smtp_host": "mail.example",
                "smtp_from": "a@mail.example",
                "smtp_to": "b@mail.example",
            },
        )
        email = " ".join(build_digest(conn))
    assert "kids-tablet" in email and "malware.example" not in email
    data = client.get("/privacy/connections", headers=auth_headers).json()
    assert "Your traffic history or which websites each device visited" in data["never_sent"]
    assert not any("alerts" in line or "list of devices" in line for line in data["never_sent"])
    mail = {c["id"]: c for c in data["connections"]}["smtp-digest"]
    assert "names of new devices" in mail["data_sent"] and "never names a website" in mail["data_sent"]
    # Mail is set up but the weekly email was never switched on: say exactly that.
    assert mail["enabled"] is False and "weekly summary is switched off" in mail["how_to_disable"]
    with _conn(db_path) as conn:
        models.set_settings(conn, {"digest_enabled": "true"})
    on = client.get("/privacy/connections", headers=auth_headers).json()["connections"]
    mail = {c["id"]: c for c in on}["smtp-digest"]
    assert mail["enabled"] is True and "untick" in mail["how_to_disable"]


def test_the_way_to_switch_the_email_off_works(client, auth_headers, monkeypatch, db_path):
    """Also when the address came from HOMERADAR_SMTP_TO."""
    monkeypatch.setattr(config, "SMTP_HOST", "mail.example")
    monkeypatch.setattr(config, "SMTP_FROM", "a@mail.example")
    monkeypatch.setattr(config, "SMTP_TO", "b@mail.example")

    def email():
        found = client.get("/privacy/connections", headers=auth_headers).json()["connections"]
        return {c["id"]: c for c in found}["smtp-digest"]["enabled"]

    with _conn(db_path) as conn:
        models.set_settings(conn, {"digest_enabled": "true"})
    assert email() is True
    assert (
        client.put(
            "/settings/digest-schedule",
            json={"enabled": False, "day": 0, "time": "08:00"},
            headers=auth_headers,
        ).status_code
        == 200
    )
    assert email() is False
    # Emptying the address in Settings counts as well; the environment does not bring it back.
    with _conn(db_path) as conn:
        models.set_settings(conn, {"digest_enabled": "true", "smtp_to": "", "digest_email": ""})
    assert email() is False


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


def test_forgetting_websites_never_holds_up_the_lookup_log(db_path, monkeypatch):
    """Reading a device's whole history takes seconds; writers must not wait for it."""
    _seed(db_path)
    monkeypatch.setattr(maintenance, "DELETE_BATCH_PAUSE_SECONDS", 0)
    monkeypatch.setattr(maintenance, "DELETE_BATCH_ROWS", 2)
    with _conn(db_path) as conn:
        conn.executemany(
            "INSERT INTO seen_domains VALUES (1,?,?)",
            [(f"gone{n}.example", _ts(100)) for n in range(5)],
        )
        models.set_settings(conn, {"retention_traffic_days": 30})
    reads = []
    with _conn(db_path) as conn:

        def watch(statement):
            if "EXCEPT SELECT domain FROM traffic_logs" in statement or "id > " in statement:
                reads.append(conn.in_transaction)

        conn.set_trace_callback(watch)
        removed = maintenance._forget_old_websites(conn, _ts(30))
        conn.set_trace_callback(None)
        assert conn.in_transaction is False
    assert removed == 5 and reads and not any(reads)  # every read ran without the write lock


def test_forgetting_websites_runs_once_a_day_or_when_the_time_is_shortened(db_path):
    _seed(db_path)

    def forget(days, name):
        with _conn(db_path) as conn:
            conn.execute("INSERT INTO seen_domains VALUES (1,?,?)", (name, _ts(100)))
            conn.commit()
            return maintenance._forget_old_websites(conn, _ts(days))

    assert forget(30, "one.example") == 1
    assert forget(30, "two.example") == 0  # an hour later: nothing new to compare
    assert forget(29, "three.example") == 2  # a day later, or a shorter time chosen
    assert forget(60, "four.example") == 0  # a longer time forgets nothing more


def test_a_website_seen_again_during_the_clean_up_is_kept(db_path, monkeypatch):
    _seed(db_path)
    monkeypatch.setattr(maintenance, "DELETE_BATCH_ROWS", 1)
    with _conn(db_path) as conn:
        conn.executemany(
            "INSERT INTO seen_domains VALUES (1,?,?)",
            [("a-gone.example", _ts(100)), ("b-back.example", _ts(100))],
        )

    def visit(_seconds):  # between two batches the family opens the site again
        with _conn(db_path) as other:
            other.execute(
                "INSERT INTO traffic_logs (device_id, domain, created_at) VALUES (1,'b-back.example',?)",
                (_ts(),),
            )

    monkeypatch.setattr(maintenance.time, "sleep", visit)
    with _conn(db_path) as conn:
        assert maintenance._forget_old_websites(conn, _ts(30)) == 1
        assert "b-back.example" in {
            row[0] for row in conn.execute("SELECT domain FROM seen_domains")
        }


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
    public_or_internal = {"cisa_kev", "blocklist_metadata", "threat_cache", "schema_version", "feature_upgrades"}
    with _conn(db_path) as conn:
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        exported = privacy.export_data(conn)
    assert tables - public_or_internal - set(exported) == set()
