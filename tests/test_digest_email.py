"""Digest email: SMTP settings API, test-send, scheduler, and a real stub server."""
from __future__ import annotations

import smtplib
import base64
import logging
import socket
import socketserver
import ssl
import sys
import threading
import types
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

from backend.alerts import digest_scheduler, smtp_settings
from backend.alerts.email_digest import EmailSendError, build_digest, deliver, send_digest
from backend.db import models

SECRET = "hunter2-s3cret"
UTC = timezone.utc


# --------------------------------------------------------------------------
# Minimal threaded SMTP stub on 127.0.0.1
# --------------------------------------------------------------------------


class _Handler(socketserver.StreamRequestHandler):
    def _send(self, line: str) -> None:
        self.wfile.write(line.encode() + b"\r\n")
        self.wfile.flush()

    def _readline(self) -> str:
        return self.rfile.readline().decode(errors="replace").rstrip("\r\n")

    def _check_auth(self, user: str, password: str) -> None:
        srv = self.server
        srv.auth_attempts.append((user, password))
        if (user, password) == (srv.user, srv.password):
            self._send("235 2.7.0 Authentication successful")
            self.authed = True
        else:
            self._send("535 5.7.8 Authentication credentials invalid")

    def handle(self) -> None:
        self.authed = False
        self._send("220 stub ESMTP")
        mail_from, rcpts = None, []
        while True:
            line = self._readline()
            if not line:
                return
            cmd = line.split(" ", 1)[0].upper()
            if cmd in ("EHLO", "HELO"):
                self.wfile.write(b"250-stub\r\n250 AUTH PLAIN LOGIN\r\n")
                self.wfile.flush()
            elif cmd == "AUTH":
                parts = line.split()
                if parts[1].upper() == "PLAIN":
                    blob = parts[2] if len(parts) > 2 else None
                    if blob is None:
                        self._send("334 ")
                        blob = self._readline()
                    _, user, password = base64.b64decode(blob).decode().split("\x00")
                    self._check_auth(user, password)
                else:
                    self._send("334 VXNlcm5hbWU6")
                    user = base64.b64decode(self._readline()).decode()
                    self._send("334 UGFzc3dvcmQ6")
                    password = base64.b64decode(self._readline()).decode()
                    self._check_auth(user, password)
            elif cmd == "MAIL":
                mail_from = line
                self._send("250 OK")
            elif cmd == "RCPT":
                rcpts.append(line)
                self._send("250 OK")
            elif cmd == "DATA":
                self._send("354 End data with <CR><LF>.<CR><LF>")
                data = []
                while True:
                    row = self._readline()
                    if row == ".":
                        break
                    data.append(row)
                self.server.messages.append(
                    {"from": mail_from, "rcpts": rcpts, "data": "\n".join(data), "authed": self.authed}
                )
                self._send("250 OK queued")
            elif cmd == "QUIT":
                self._send("221 Bye")
                return
            else:
                self._send("250 OK")


class StubSMTP(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, user="mailer", password=SECRET):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.user, self.password = user, password
        self.messages: list[dict] = []
        self.auth_attempts: list[tuple[str, str]] = []
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    @property
    def port(self) -> int:
        return self.server_address[1]


@pytest.fixture
def smtp_stub():
    server = StubSMTP()
    yield server
    server.shutdown()
    server.server_close()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _smtp_body(port: int, **extra) -> dict:
    body = {
        "host": "127.0.0.1",
        "port": port,
        "tls_mode": "none",
        "username": "mailer",
        "password": SECRET,
        "from": "radar@example.com",
        "to": "owner@example.com",
    }
    body.update(extra)
    return body


@pytest.fixture(autouse=True)
def _clean_smtp_env(monkeypatch):
    from backend import config

    for name, value in dict(SMTP_HOST="", SMTP_USERNAME="", SMTP_PASSWORD="", SMTP_FROM="", SMTP_TO="").items():
        monkeypatch.setattr(config, name, value)


# --------------------------------------------------------------------------
# API: settings, secrets, sanitized errors
# --------------------------------------------------------------------------


def test_email_settings_require_token(client):
    assert client.put("/settings/email", json={"host": "x.example.com"}).status_code in (401, 403)
    assert client.post("/settings/email/test", json={}).status_code in (401, 403)
    assert client.put("/settings/digest-schedule", json={"enabled": True}).status_code in (401, 403)


def test_password_never_returned_and_keep_clear_semantics(client, auth_headers, db_path):
    seen: list[str] = []

    def record(resp):
        assert resp.status_code == 200, resp.text
        seen.append(resp.text)
        return resp.json()

    body = record(client.put("/settings/email", json=_smtp_body(2525), headers=auth_headers))
    assert body["password_set"] is True and "password" not in body
    assert body["from"] == "radar@example.com" and body["tls_mode"] == "none"
    record(client.get("/settings/email"))
    # Omitted / null password keeps the old one.
    body = record(client.put("/settings/email", json={"host": "mail.example.com"}, headers=auth_headers))
    assert body["password_set"] is True and body["host"] == "mail.example.com"
    body = record(client.put("/settings/email", json={"password": None}, headers=auth_headers))
    assert body["password_set"] is True
    with models.get_conn(db_path) as conn:
        assert smtp_settings.load(conn).password == SECRET
    record(client.get("/settings"))
    record(client.get("/digest/preview"))
    record(client.get("/settings/digest-schedule"))
    # Empty string clears.
    body = record(client.put("/settings/email", json={"password": ""}, headers=auth_headers))
    assert body["password_set"] is False
    assert all(SECRET not in text for text in seen)


def test_email_settings_validation(client, auth_headers):
    for bad in (
        {"tls_mode": "plain"},
        {"port": 0},
        {"host": "bad host!"},
        {"from": "not-an-address"},
        {"to": "a@b.com\r\nBcc: x@y.com"},
        {"unknown": 1},
    ):
        assert client.put("/settings/email", json=bad, headers=auth_headers).status_code == 422


def test_test_email_sends_through_real_stub(client, auth_headers, smtp_stub):
    client.put("/settings/email", json=_smtp_body(smtp_stub.port), headers=auth_headers)
    resp = client.post("/settings/email/test", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    assert SECRET not in resp.text
    (msg,) = smtp_stub.messages
    assert msg["authed"] is True
    assert "owner@example.com" in msg["rcpts"][0]
    assert "Subject: Home Radar test email" in msg["data"]
    assert smtp_stub.auth_attempts == [("mailer", SECRET)]


def test_test_email_override_is_not_saved(client, auth_headers, smtp_stub, db_path):
    resp = client.post(
        "/settings/email/test", json=_smtp_body(smtp_stub.port), headers=auth_headers
    )
    assert resp.json()["ok"] is True
    assert client.get("/settings/email").json()["host"] == ""
    with models.get_conn(db_path) as conn:
        assert "smtp_password" not in models.get_settings(conn)


def test_test_email_auth_rejected_is_sanitized(client, auth_headers, smtp_stub, caplog):
    caplog.set_level(logging.DEBUG)
    body = _smtp_body(smtp_stub.port, password="wrong-pass-123")
    resp = client.post("/settings/email/test", json=body, headers=auth_headers)
    data = resp.json()
    assert data == {"ok": False, "message": "Login was rejected"}
    assert "wrong-pass-123" not in resp.text + caplog.text
    assert "535" not in resp.text and "Traceback" not in resp.text


def test_test_email_refused_port_is_sanitized(client, auth_headers):
    port = _free_port()
    resp = client.post("/settings/email/test", json=_smtp_body(port), headers=auth_headers)
    assert resp.json() == {"ok": False, "message": f"Couldn't connect to 127.0.0.1:{port}"}


def test_test_email_bad_host_is_sanitized(client, auth_headers, monkeypatch):
    def fail(*args, **kwargs):
        raise socket.gaierror(-2, "Name or service not known (internal-dns-7)")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    resp = client.post(
        "/settings/email/test",
        json=_smtp_body(587, host="mail.example.com"),
        headers=auth_headers,
    )
    data = resp.json()
    assert data["ok"] is False
    assert data["message"] == "Couldn't find mail server mail.example.com"
    assert "internal-dns" not in resp.text


def test_test_email_reports_missing_settings(client, auth_headers):
    resp = client.post("/settings/email/test", headers=auth_headers)
    assert resp.status_code == 200 and resp.json()["ok"] is False


def test_tls_mode_selection_and_handshake_error(monkeypatch, smtp_mock):
    factory, instance = smtp_mock
    ssl_factory = MagicMock(return_value=instance)
    monkeypatch.setattr("smtplib.SMTP", factory)
    monkeypatch.setattr("smtplib.SMTP_SSL", ssl_factory)
    msg = MagicMock()

    def cfg(mode):
        return smtp_settings.SmtpSettings(
            host="mail.example.com", port=465, tls_mode=mode, username="u", password=SECRET,
            from_addr="a@b.com", to="c@d.com",
        )

    deliver(cfg("ssl"), msg)
    ssl_factory.assert_called_once()
    factory.assert_not_called()
    instance.starttls.assert_not_called()
    deliver(cfg("starttls"), msg)
    instance.starttls.assert_called_once()
    instance.starttls.reset_mock()
    deliver(cfg("none"), msg)
    instance.starttls.assert_not_called()

    instance.starttls.side_effect = ssl.SSLError(f"bad cert for {SECRET}")
    with pytest.raises(EmailSendError) as err:
        deliver(cfg("starttls"), msg)
    assert str(err.value) == "TLS handshake failed"
    assert SECRET not in str(err.value)


# --------------------------------------------------------------------------
# Digest body / existing endpoints
# --------------------------------------------------------------------------


def _fake_timeline(monkeypatch):
    fake = types.ModuleType("backend.timeline")
    fake.weekly_summary = lambda conn, now=None: {"headline": "Quiet week", "highlights": []}
    fake.render_weekly_summary_text = lambda s: f"HEADLINE: {s['headline']}"
    monkeypatch.setitem(sys.modules, "backend.timeline", fake)


def test_digest_includes_weekly_summary_when_available(monkeypatch, db_path):
    _fake_timeline(monkeypatch)
    with models.get_conn(db_path) as conn:
        _, body = build_digest(conn)
    assert "HEADLINE: Quiet week" in body
    assert body.index("HEADLINE") < body.index("This week's action")


def test_digest_degrades_without_timeline(monkeypatch, db_path):
    monkeypatch.setitem(sys.modules, "backend.timeline", None)
    with models.get_conn(db_path) as conn:
        _, body = build_digest(conn)
    assert "This week's action" in body and "at a glance" not in body


def test_digest_survives_broken_timeline(monkeypatch, db_path):
    fake = types.ModuleType("backend.timeline")

    def boom(conn, now=None):
        raise ValueError("kaboom")

    fake.weekly_summary = boom
    fake.render_weekly_summary_text = lambda s: ""
    monkeypatch.setitem(sys.modules, "backend.timeline", fake)
    with models.get_conn(db_path) as conn:
        _, body = build_digest(conn)
    assert "This week's action" in body


def test_existing_preview_and_send_endpoints(client, auth_headers, smtp_stub):
    assert client.get("/digest/preview").status_code == 200
    assert client.post("/digest/send", headers=auth_headers).status_code == 503
    client.put("/settings/email", json=_smtp_body(smtp_stub.port), headers=auth_headers)
    resp = client.post("/digest/send", headers=auth_headers)
    assert resp.status_code == 200 and resp.json()["sent"] is True
    assert len(smtp_stub.messages) == 1
    assert SECRET not in resp.text


def test_digest_send_failure_is_friendly_503(client, auth_headers, smtp_stub):
    client.put(
        "/settings/email", json=_smtp_body(smtp_stub.port, password="nope"), headers=auth_headers
    )
    resp = client.post("/digest/send", headers=auth_headers)
    assert resp.status_code == 503
    assert resp.json()["detail"] == "Login was rejected"


# --------------------------------------------------------------------------
# Scheduler
# --------------------------------------------------------------------------


@pytest.fixture
def conn_factory(db_path):
    def make():
        return models.get_conn(db_path)

    with make() as conn:
        smtp_settings.save(
            conn,
            {"host": "mail.example.com", "port": 587, "tls_mode": "none",
             "from_addr": "a@b.com", "to": "c@d.com"},
        )
        models.set_settings(conn, {"household_timezone": "UTC"})
    return make


class Sender:
    def __init__(self, fail=None):
        self.calls = 0
        self.fail = fail

    def __call__(self, conn):
        self.calls += 1
        if self.fail:
            raise self.fail
        return {"sent": True}


def _at(y, m, d, h=0, mi=0, tz=UTC):
    return datetime(y, m, d, h, mi, tzinfo=tz)


def _arm(make, now, day, at="18:00"):
    with make() as conn:
        digest_scheduler.set_schedule(conn, enabled=True, day=day, at=at, now=now)


def test_catches_up_exactly_once_after_downtime(conn_factory):
    start = _at(2026, 12, 2, 12)  # a Wednesday
    sunday = 6
    assert _at(2026, 12, 6).weekday() == sunday
    _arm(conn_factory, start, sunday)
    send = Sender()
    with conn_factory() as conn:
        assert digest_scheduler.tick(conn, _at(2026, 12, 6, 17, 59), send)["action"] == "idle"
        assert digest_scheduler.tick(conn, _at(2026, 12, 8, 9), send)["action"] == "sent"
        assert digest_scheduler.tick(conn, _at(2026, 12, 8, 9, 5), send)["action"] == "idle"
        # Three weeks of downtime: still exactly one send on return.
        assert digest_scheduler.tick(conn, _at(2026, 12, 30, 9), send)["action"] == "sent"
        assert digest_scheduler.tick(conn, _at(2026, 12, 30, 9, 5), send)["action"] == "idle"
        assert digest_scheduler.tick(conn, _at(2026, 12, 31, 9), send)["action"] == "idle"
    assert send.calls == 2


def test_enabling_does_not_fire_for_an_already_passed_moment(conn_factory):
    _arm(conn_factory, _at(2026, 12, 7, 12), 6)  # Monday; last Sunday passed
    send = Sender()
    with conn_factory() as conn:
        assert digest_scheduler.tick(conn, _at(2026, 12, 7, 12, 1), send)["action"] == "idle"
    assert send.calls == 0


def test_no_double_send_across_restart_and_mid_send_crash(conn_factory):
    _arm(conn_factory, _at(2026, 12, 2, 12), 6)
    send = Sender()
    with conn_factory() as conn:
        assert digest_scheduler.tick(conn, _at(2026, 12, 6, 18, 1), send)["action"] == "sent"
    # "Restart": fresh connection, same time.
    with conn_factory() as conn:
        assert digest_scheduler.tick(conn, _at(2026, 12, 6, 18, 2), send)["action"] == "idle"
    assert send.calls == 1

    class Crash(BaseException):
        pass

    crash = Sender(fail=Crash())
    with conn_factory() as conn:
        with pytest.raises(Crash):
            digest_scheduler.tick(conn, _at(2026, 12, 13, 18, 1), crash)
    resend = Sender()
    with conn_factory() as conn:
        # The crashed attempt claimed the moment, so it is never resent.
        assert digest_scheduler.tick(conn, _at(2026, 12, 13, 18, 30), resend)["action"] == "idle"
    assert resend.calls == 0


def test_failure_records_error_and_backs_off(conn_factory):
    _arm(conn_factory, _at(2026, 12, 2, 12), 6)
    failing = Sender(fail=EmailSendError("Login was rejected"))
    with conn_factory() as conn:
        out = digest_scheduler.tick(conn, _at(2026, 12, 6, 18, 1), failing)
        assert out == {"action": "failed", "error": "Login was rejected"}
        sched = digest_scheduler.get_schedule(conn, _at(2026, 12, 6, 18, 2))
        assert sched["last_error"] == "Login was rejected"
        assert sched["last_sent_at"] is None and sched["status"] == "failed"
        assert digest_scheduler.tick(conn, _at(2026, 12, 6, 18, 31), failing)["action"] == "skipped"
        assert failing.calls == 1
        ok = Sender()
        assert digest_scheduler.tick(conn, _at(2026, 12, 6, 19, 2), ok)["action"] == "sent"
        sched = digest_scheduler.get_schedule(conn, _at(2026, 12, 6, 19, 3))
        assert sched["last_error"] is None and sched["last_sent_at"] is not None


def test_failure_message_redacts_password(conn_factory):
    with conn_factory() as conn:
        smtp_settings.save(conn, {}, password=SECRET)
    _arm(conn_factory, _at(2026, 12, 2, 12), 6)
    leaky = Sender(fail=RuntimeError(f"auth failed for mailer:{SECRET}"))
    with conn_factory() as conn:
        out = digest_scheduler.tick(conn, _at(2026, 12, 6, 18, 1), leaky)
        assert SECRET not in out["error"]
        assert SECRET not in (digest_scheduler.get_schedule(conn)["last_error"] or "")


def test_disabled_and_unconfigured_skip_with_reason(conn_factory, db_path):
    send = Sender()
    with conn_factory() as conn:
        assert digest_scheduler.tick(conn, _at(2026, 12, 6, 18, 1), send) == {
            "action": "skipped", "reason": "disabled"}
    _arm(conn_factory, _at(2026, 12, 2, 12), 6)
    with conn_factory() as conn:
        models.set_settings(conn, {"smtp_to": ""})
        models.set_settings(conn, {"smtp_host": ""})
        out = digest_scheduler.tick(conn, _at(2026, 12, 6, 18, 1), send)
        assert out["action"] == "skipped" and "SMTP host" in out["reason"]
        assert "SMTP host" in digest_scheduler.get_schedule(conn)["status"]
        assert send.calls == 0
        # Once configured, the missed moment is still delivered (once).
        models.set_settings(conn, {"smtp_host": "mail.example.com"})
        assert digest_scheduler.tick(conn, _at(2026, 12, 7, 9), send)["action"] == "skipped"
        models.set_settings(conn, {"smtp_to": "c@d.com"})
        assert digest_scheduler.tick(conn, _at(2026, 12, 7, 9, 1), send)["action"] == "sent"


def test_next_send_at_is_dst_safe(conn_factory):
    ny = ZoneInfo("America/New_York")
    with conn_factory() as conn:
        models.set_settings(conn, {"household_timezone": "America/New_York"})
        digest_scheduler.set_schedule(conn, enabled=True, day=6, at="18:00", now=_at(2026, 10, 1, tz=ny))
        before_fall = digest_scheduler.get_schedule(conn, _at(2026, 10, 31, 12, tz=ny))
        assert before_fall["next_send_at"] == "2026-11-01T18:00:00-05:00"
        before_spring = digest_scheduler.get_schedule(conn, _at(2026, 3, 7, 12, tz=ny))
        assert before_spring["next_send_at"] == "2026-03-08T18:00:00-04:00"
        # Same wall-clock time either side of a change; different UTC offset.
        assert before_fall["timezone"] == "America/New_York"
        # A UTC "now" is converted into the household zone.
        utc_now = _at(2026, 10, 31, 16, 0)  # 12:00 EDT
        assert digest_scheduler.get_schedule(conn, utc_now)["next_send_at"] == before_fall["next_send_at"]
        # 02:30 does not exist on 2026-03-08: lands after the gap, still once.
        digest_scheduler.set_schedule(conn, day=6, at="02:30", now=_at(2026, 3, 1, tz=ny))
        gap = digest_scheduler.get_schedule(conn, _at(2026, 3, 7, 12, tz=ny))
        assert datetime.fromisoformat(gap["next_send_at"]).astimezone(UTC) == _at(2026, 3, 8, 7, 30)


def test_dst_fall_back_sends_once(conn_factory):
    ny = ZoneInfo("America/New_York")
    with conn_factory() as conn:
        models.set_settings(conn, {"household_timezone": "America/New_York"})
        digest_scheduler.set_schedule(conn, enabled=True, day=6, at="01:30", now=_at(2026, 10, 25, 12, tz=ny))
        send = Sender()
        times = [_at(2026, 11, 1, 1, 29, tz=ny), _at(2026, 11, 1, 1, 31, tz=ny),
                 _at(2026, 11, 1, 6, 31, tz=UTC), _at(2026, 11, 1, 8, 0, tz=UTC)]
        actions = [digest_scheduler.tick(conn, t, send)["action"] for t in times]
        assert actions.count("sent") == 1 and send.calls == 1


def test_schedule_api(client, auth_headers):
    resp = client.get("/settings/digest-schedule")
    assert resp.status_code == 200
    data = resp.json()
    assert data["enabled"] is False and data["next_send_at"] is None
    assert data["last_sent_at"] is None
    resp = client.put(
        "/settings/digest-schedule",
        json={"enabled": True, "day": 0, "time": "07:30"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert (data["enabled"], data["day"], data["time"]) == (True, 0, "07:30")
    nxt = datetime.fromisoformat(data["next_send_at"])
    assert nxt.weekday() == 0 and (nxt.hour, nxt.minute) == (7, 30)
    assert nxt > datetime.now(UTC) - timedelta(minutes=1)
    for bad in ({"day": 7}, {"time": "25:00"}, {"time": "7:30"}, {}):
        assert client.put("/settings/digest-schedule", json=bad, headers=auth_headers).status_code == 422


def test_send_digest_uses_saved_settings_end_to_end(db_path, smtp_stub):
    with models.get_conn(db_path) as conn:
        smtp_settings.save(
            conn,
            {"host": "127.0.0.1", "port": smtp_stub.port, "tls_mode": "none", "username": "mailer",
             "from_addr": "radar@example.com", "to": "owner@example.com"},
            password=SECRET,
        )
        result = send_digest(conn)
    assert result["sent"] is True and len(smtp_stub.messages) == 1


def test_an_error_from_the_mail_server_is_not_called_a_connection_problem():
    """SMTPException is a kind of OSError, which has its own message."""
    from backend.alerts.email_digest import friendly_error
    from backend.alerts.smtp_settings import SmtpSettings

    cfg = SmtpSettings(host="mail.example.com", port=587)
    assert friendly_error(smtplib.SMTPDataError(554, b"rejected"), cfg) == "The mail server returned an error"
    assert friendly_error(ConnectionRefusedError(), cfg) == "Couldn't connect to mail.example.com:587"
