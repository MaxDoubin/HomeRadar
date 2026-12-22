"""Build and optionally send a plain-text weekly household security digest."""
from __future__ import annotations

import logging
import re
import smtplib
import socket
import ssl
from email.message import EmailMessage

from backend import config
from backend.alerts import smtp_settings
from backend.alerts.smtp_settings import SmtpSettings
from backend.db import models
from backend.db.timeutil import cutoff_iso
from backend.insights import device_display_name
from backend.insights.naming import TYPE_NOUNS
from backend.monitor.trust_scoring import household_score
from backend.tls import https_context

logger = logging.getLogger("homeradar.digest")


class EmailSendError(RuntimeError):
    """A send failure. ``user_message`` is our own wording and safe to show;
    it never carries what the mail server or the exception said."""

    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


def friendly_error(exc: BaseException, cfg: SmtpSettings) -> str:
    """Map any send failure to friendly text with no credentials, server
    banners, tracebacks, or hostnames beyond what the user typed."""
    where = f"{cfg.host}:{cfg.port}"
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "Login was rejected"
    if isinstance(exc, ssl.SSLError):
        return "TLS handshake failed"
    if isinstance(exc, socket.gaierror):
        return f"Couldn't find mail server {cfg.host}"
    if isinstance(exc, (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused)):
        return "The mail server rejected the sender or recipient address"
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return "The mail server doesn't support the requested login or TLS option"
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return f"The mail server at {where} closed the connection unexpectedly"
    if isinstance(exc, TimeoutError):
        return f"Timed out connecting to {where}"
    # Before OSError, which SMTPException is a kind of: the server did answer.
    if isinstance(exc, smtplib.SMTPException):
        return "The mail server returned an error"
    if isinstance(exc, OSError):
        return f"Couldn't connect to {where}"
    return "Couldn't send the email"


def deliver(cfg: SmtpSettings, message: EmailMessage) -> None:
    """Send ``message`` using ``cfg``; raises EmailSendError with safe text."""
    try:
        client: smtplib.SMTP
        if cfg.tls_mode == "ssl":
            client = smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=20, context=https_context())
        else:
            client = smtplib.SMTP(cfg.host, cfg.port, timeout=20)
        with client as smtp:
            if cfg.tls_mode == "starttls":
                smtp.starttls(context=https_context())
            if cfg.username:
                smtp.login(cfg.username, cfg.password)
            smtp.send_message(message)
    except Exception as exc:
        text = cfg.redact(friendly_error(exc, cfg))
        # Only the exception class and friendly text are logged: str(exc) can
        # carry server replies that echo credentials.
        logger.warning("Email send failed (%s): %s", type(exc).__name__, text)
        raise EmailSendError(text) from None


def _weekly_summary_section(conn) -> list[str]:
    """C3 weekly summary text, or [] when backend.timeline is unavailable."""
    try:
        import importlib

        timeline = importlib.import_module("backend.timeline")

        text = timeline.render_weekly_summary_text(timeline.weekly_summary(conn))
    except ImportError:
        return []
    except Exception:
        logger.warning("Weekly summary unavailable for digest")
        return []
    text = (text or "").strip()
    if not text:
        return []
    return ["", "This week at a glance", "---------------------", text]


_CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]+")


def _clean_header(value: str, limit: int = 200) -> str:
    """Collapse control characters (CR/LF header injection, crashes) to spaces."""
    return _CONTROL.sub(" ", str(value)).strip()[:limit]


def build_digest(conn) -> tuple[str, str]:
    household_name = models.get_setting(conn, "household_name", config.HOUSEHOLD_NAME)
    score = household_score(conn)
    # The same events the weekly summary below (and the dashboard) counts, so one email
    # never gives two different answers to "how many new devices".
    joined = conn.execute(
        """SELECT COUNT(DISTINCT COALESCE(device_id, -id)) FROM events
           WHERE event_type = 'new_device' AND created_at >= ?""",
        (cutoff_iso(days=7),),
    ).fetchone()[0]
    new_devices = conn.execute(
        """SELECT * FROM devices WHERE id IN (
               SELECT device_id FROM events WHERE event_type = 'new_device' AND created_at >= ?)
           ORDER BY first_seen DESC""",
        (cutoff_iso(days=7),),
    ).fetchall()
    traffic = models.traffic_summary(conn, hours=24 * 7)
    alerts = conn.execute(
        """SELECT severity, title, description FROM alerts
           WHERE created_at >= ?
           ORDER BY created_at DESC LIMIT 20""",
        (cutoff_iso(days=7),),
    ).fetchall()
    subject = f"{_clean_header(household_name or '')} Home Radar digest: security score {score['score']}"
    lines = [
        f"{household_name} weekly security digest",
        "=" * 42,
        f"Household security score: {score['score']}/100",
        f"Website lookups checked: {traffic['queries']}",
        f"Dangerous connections stopped: {traffic['threats_blocked']}",
        f"Ads and trackers blocked: {traffic['trackers_blocked']}",
        f"New devices: {joined}",
        "",
        "New devices",
        "-----------",
    ]
    lines.extend(
        f"- {device_display_name(dict(row))} "
        f"({TYPE_NOUNS.get(row['device_type'] or '') or 'device'}, {row['ip']})"
        for row in new_devices
    )
    if not joined:
        lines.append("- None")
    elif joined > len(new_devices):
        lines.append("- Others were removed from your list since")
    lines.extend(["", "Recent alerts", "-------------"])
    lines.extend(
        f"- [{row['severity'].upper()}] {row['title']}: {row['description'] or ''}"
        for row in alerts
    )
    if not alerts:
        lines.append("- None")
    lines.extend(_weekly_summary_section(conn))
    lines.extend(
        [
            "",
            "This week's action",
            "------------------",
            (
                "Review pending devices and resolve open alerts."
                if score["score"] < 85
                else "Your network looks healthy. Keep device software and router firmware updated."
            ),
            "",
            f"Open Home Radar: {config.PUBLIC_BASE_URL}",
        ]
    )
    return subject, "\n".join(lines)


def build_message(cfg: SmtpSettings, recipient: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = cfg.from_addr
    message["To"] = recipient
    message.set_content(body)
    return message


def send_digest(conn, recipient: str | None = None) -> dict:
    cfg = smtp_settings.load(conn)
    recipient = recipient or cfg.to
    if not cfg.host or not cfg.from_addr or not recipient:
        raise RuntimeError("SMTP host, sender, and recipient must be configured")
    if _CONTROL.search(recipient) or _CONTROL.search(cfg.from_addr):
        raise ValueError("Email addresses can't contain line breaks or control characters.")
    subject, body = build_digest(conn)
    deliver(cfg, build_message(cfg, recipient, subject, body))
    return {"sent": True, "recipient": recipient, "subject": subject}
