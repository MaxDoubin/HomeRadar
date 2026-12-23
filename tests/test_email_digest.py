import ssl

import pytest

from backend import config
from backend.alerts.email_digest import build_digest, send_digest
from backend.db import models


def test_build_digest_with_seeded_device_and_alert(db_path):
    """The email names what happened but carries no website or address: it leaves the
    home and stays in mailboxes. The dashboard has the details."""
    with models.get_conn(db_path) as conn:
        models.upsert_device(
            conn,
            "AA:BB:CC:DD:EE:01",
            "192.168.1.20",
            "kitchen-cam",
            "Acme Corp",
            device_type="camera",
        )
        models.create_alert(
            conn,
            1,
            "warning",
            "Suspicious connection: 6.6.6.6",
            "Something bad happened",
        )
        subject, body = build_digest(conn)

    assert "security score" in subject
    assert config.HOUSEHOLD_NAME in subject or "Home" in subject
    assert "New devices: 1" in body
    assert "kitchen-cam" in body
    assert "camera" in body
    assert "[WARNING] Suspicious connection (kitchen-cam)" in body
    for private in ("192.168.1.20", "AA:BB", "6.6.6.6", "Something bad happened"):
        assert private not in body
    assert "Open Home Radar to see the details." in body


def test_digest_never_names_a_device_by_its_address(db_path):
    """A device that announces nothing used to appear in the summary under its IP address."""
    with models.get_conn(db_path) as conn:
        silent = models.upsert_device(conn, "00:00:5E:DD:EE:02", "192.168.77.2", None, None)
        named = models.upsert_device(conn, "02:00:00:DD:EE:03", "192.168.77.3", "sm-t510", None)
        models.set_device_custom_name(conn, named, "Emma's tablet")
        for device_id, times in ((silent, 3), (named, 1)):
            for _ in range(times):
                models.log_traffic(conn, device_id=device_id, domain="bad.example", was_blocked=True,
                                   block_category="threat")
        _, body = build_digest(conn)
        assert "Most came from Unknown device." in body
        assert "2 new devices joined your network: Emma's tablet, Unknown device." in body
        for _ in range(5):
            models.log_traffic(conn, device_id=named, domain="bad.example", was_blocked=True,
                               block_category="threat")
        _, later = build_digest(conn)
        assert "Most came from Emma's tablet." in later
        spanish = build_digest(conn, "es")
    spanish_text = " ".join(spanish)
    for text in (body, later, spanish_text):
        assert "192.168." not in text and "DD:EE" not in text and "sm-t510" not in text


def test_digest_lists_a_limited_number_of_new_devices(db_path):
    with models.get_conn(db_path) as conn:
        for i in range(45):
            models.upsert_device(conn, f"02:00:00:00:00:{i:02X}", f"192.168.1.{i}", f"d{i}", None)
        _, body = build_digest(conn)
    assert body.count("\n- d") == 20 and "- and 25 more" in body


def test_build_digest_with_nothing_seeded_uses_fallback_text(db_path):
    with models.get_conn(db_path) as conn:
        subject, body = build_digest(conn)

    assert "New devices: 0" in body
    lines = body.splitlines()
    new_devices_idx = lines.index("New devices")
    assert lines[new_devices_idx + 2] == "- None"
    alerts_idx = lines.index("Recent alerts")
    assert lines[alerts_idx + 2] == "- None"
    # Nothing wrong, but DNS filtering and blocklists are off (20 points): 80.
    assert "security score 80" in subject
    assert "Review pending devices and resolve open alerts." in body


def test_send_digest_raises_when_smtp_unconfigured(monkeypatch, db_path):
    monkeypatch.setattr(config, "SMTP_HOST", "")
    monkeypatch.setattr(config, "SMTP_FROM", "")
    monkeypatch.setattr(config, "SMTP_TO", "")
    with models.get_conn(db_path) as conn:
        with pytest.raises(RuntimeError):
            send_digest(conn)


def test_send_digest_raises_when_recipient_missing_even_if_host_and_from_set(
    monkeypatch, db_path
):
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(config, "SMTP_FROM", "alerts@example.com")
    monkeypatch.setattr(config, "SMTP_TO", "")
    with models.get_conn(db_path) as conn:
        with pytest.raises(RuntimeError):
            send_digest(conn, recipient=None)


def _configure_smtp(monkeypatch, **overrides):
    defaults = dict(
        SMTP_HOST="smtp.example.com",
        SMTP_PORT=587,
        SMTP_FROM="alerts@example.com",
        SMTP_TO="owner@example.com",
        SMTP_USERNAME="",
        SMTP_PASSWORD="",
        SMTP_USE_TLS=True,
    )
    defaults.update(overrides)
    for key, value in defaults.items():
        monkeypatch.setattr(config, key, value)


def test_send_digest_full_flow_uses_tls_and_login_when_configured(
    monkeypatch, db_path, smtp_mock
):
    factory, instance = smtp_mock
    _configure_smtp(
        monkeypatch,
        SMTP_USERNAME="smtpuser",
        SMTP_PASSWORD="smtppass",
        SMTP_USE_TLS=True,
    )
    monkeypatch.setattr("backend.alerts.email_digest.smtplib.SMTP", factory)

    with models.get_conn(db_path) as conn:
        result = send_digest(conn)

    assert result["sent"] is True
    assert result["recipient"] == "owner@example.com"

    factory.assert_called_once_with("smtp.example.com", 587, timeout=20)
    instance.starttls.assert_called_once()
    _, starttls_kwargs = instance.starttls.call_args
    assert isinstance(starttls_kwargs["context"], ssl.SSLContext)
    instance.login.assert_called_once_with("smtpuser", "smtppass")
    instance.send_message.assert_called_once()
    (sent_message,) = instance.send_message.call_args[0]
    assert sent_message["From"] == "alerts@example.com"
    assert sent_message["To"] == "owner@example.com"
    assert sent_message["Subject"] == result["subject"]


def test_send_digest_skips_tls_when_disabled(monkeypatch, db_path, smtp_mock):
    factory, instance = smtp_mock
    _configure_smtp(
        monkeypatch,
        SMTP_USERNAME="smtpuser",
        SMTP_PASSWORD="smtppass",
        SMTP_USE_TLS=False,
    )
    monkeypatch.setattr("backend.alerts.email_digest.smtplib.SMTP", factory)

    with models.get_conn(db_path) as conn:
        send_digest(conn)

    instance.starttls.assert_not_called()
    instance.login.assert_called_once_with("smtpuser", "smtppass")
    instance.send_message.assert_called_once()


def test_send_digest_skips_login_when_no_username_configured(
    monkeypatch, db_path, smtp_mock
):
    factory, instance = smtp_mock
    _configure_smtp(monkeypatch, SMTP_USERNAME="", SMTP_PASSWORD="", SMTP_USE_TLS=True)
    monkeypatch.setattr("backend.alerts.email_digest.smtplib.SMTP", factory)

    with models.get_conn(db_path) as conn:
        send_digest(conn)

    instance.starttls.assert_called_once()
    instance.login.assert_not_called()
    instance.send_message.assert_called_once()


def test_send_digest_recipient_falls_back_to_config_smtp_to(
    monkeypatch, db_path, smtp_mock
):
    factory, instance = smtp_mock
    _configure_smtp(monkeypatch, SMTP_TO="fallback@example.com")
    monkeypatch.setattr("backend.alerts.email_digest.smtplib.SMTP", factory)

    with models.get_conn(db_path) as conn:
        result = send_digest(conn, recipient=None)

    assert result["recipient"] == "fallback@example.com"
    (sent_message,) = instance.send_message.call_args[0]
    assert sent_message["To"] == "fallback@example.com"


def test_send_digest_explicit_recipient_overrides_config(monkeypatch, db_path, smtp_mock):
    factory, instance = smtp_mock
    _configure_smtp(monkeypatch, SMTP_TO="fallback@example.com")
    monkeypatch.setattr("backend.alerts.email_digest.smtplib.SMTP", factory)

    with models.get_conn(db_path) as conn:
        result = send_digest(conn, recipient="explicit@example.com")

    assert result["recipient"] == "explicit@example.com"


def test_digest_counts_agree_with_the_weekly_summary_and_the_words_used(db_path):
    """One email said "New devices: 1" on top and another number below, and called bedtime
    blocks "threats and trackers"."""
    from backend import timeline
    from backend.dns import categories

    with models.get_conn(db_path) as conn:
        tv = models.upsert_device(conn, "AA:BB:CC:DD:EE:01", "192.168.1.20", "tv", "Acme", device_type="smart_tv")
        gone = models.upsert_device(conn, "AA:BB:CC:DD:EE:02", "192.168.1.21", "gone", "Acme")
        models.record_event(conn, "new_device", "seen again", device_id=tv)  # same device, twice
        conn.execute("UPDATE events SET device_id = NULL WHERE device_id = ?", (gone,))
        conn.execute("DELETE FROM trust_scores WHERE device_id = ?", (gone,))
        conn.execute("DELETE FROM devices WHERE id = ?", (gone,))
        for category, times in ((categories.THREAT, 1), (categories.ADS_TRACKERS, 2), (categories.POLICY, 4)):
            for _ in range(times):
                models.log_traffic(conn, device_id=tv, domain="x.example", was_blocked=True,
                                   threat_level="warning", block_category=category)
        # A connection the traffic monitor saw is not a website lookup.
        models.log_traffic(conn, device_id=tv, dest_ip="203.0.113.9", bytes_sent=10)
        summary = models.traffic_summary(conn, hours=24)
        assert (summary["queries"], summary["lookups"]) == (8, 7)
        assert timeline.impact_summary(conn)["lookups_checked"]["value"] == 7
        week = timeline.weekly_summary(conn)["counts"]
        _, body = build_digest(conn)

    assert week["new_devices"] == 2
    assert "New devices: 2" in body and "- Others were removed from your list since" in body
    assert body.count("\n- tv\n") == 1 and "smart_tv" not in body
    assert "Dangerous website lookups stopped: 1\n" in body and "Ads and trackers blocked: 2\n" in body
    assert "Website lookups checked: 7\n" in body
    assert (week["threats_stopped"], week["trackers_blocked"]) == (1, 2)


def test_blocking_one_device_twice_is_one_blocked_device(db_path):
    from backend import timeline

    with models.get_conn(db_path) as conn:
        tv = models.upsert_device(conn, "AA:BB:CC:DD:EE:01", "192.168.1.20", "tv", "Acme")
        for state in (1, 2, 1, 2):
            models.set_device_authorization(conn, tv, state)
        summary = timeline.weekly_summary(conn)
    assert (summary["counts"]["approvals"], summary["counts"]["blocks"]) == (1, 1)
    assert "You blocked 1 device." in summary["highlights"]
