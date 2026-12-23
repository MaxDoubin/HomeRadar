"""SMTP settings stored in the local settings table, with env vars as defaults.

Secret handling decision: this repo has no local-secret/encryption helper (the
pairing token and every other setting live as plain values in the SQLite
database, protected by file permissions), so the SMTP password is stored the
same way, as the ``smtp_password`` settings row. It is never returned by any
API response and is redacted from logs and error messages.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from backend import config
from backend.db import models

TLS_MODES = ("none", "starttls", "ssl")
_KEYS = {
    "host": "smtp_host",
    "port": "smtp_port",
    "tls_mode": "smtp_tls_mode",
    "username": "smtp_username",
    "password": "smtp_password",
    "from_addr": "smtp_from",
    "to": "smtp_to",
}
_ADDRESS = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+$")
_HOST = re.compile(r"^[A-Za-z0-9.\-_:\[\]]+$")


@dataclass
class SmtpSettings:
    host: str = ""
    port: int = 587
    tls_mode: str = "starttls"
    username: str = ""
    password: str = ""
    from_addr: str = ""
    to: str = ""

    def missing(self) -> str | None:
        if not self.host:
            return "SMTP host is not set"
        if not self.from_addr:
            return "Sender address is not set"
        if not self.to:
            return "No recipient address is set"
        return None

    def redact(self, text: str) -> str:
        """Strip the password (and user:password combos) from any text."""
        if self.password:
            if self.username:
                text = text.replace(f"{self.username}:{self.password}", "***")
            text = text.replace(self.password, "***")
        return text


def valid_address(value: str) -> bool:
    return bool(_ADDRESS.match(value))


def valid_host(value: str) -> bool:
    return bool(value) and len(value) <= 253 and bool(_HOST.match(value))


def load(conn) -> SmtpSettings:
    """Saved settings, falling back to the HOMERADAR_SMTP_* environment values."""
    saved = models.get_settings(conn)

    def pick(name: str, default):
        value = saved.get(_KEYS[name])
        return default if value is None or value == "" else value

    try:
        port = int(pick("port", config.SMTP_PORT))
    except (TypeError, ValueError):
        port = config.SMTP_PORT
    tls_mode = str(pick("tls_mode", "starttls" if config.SMTP_USE_TLS else "none"))
    if tls_mode not in TLS_MODES:
        tls_mode = "starttls"
    recipient = saved.get("smtp_to") or saved.get("digest_email")
    if not recipient and saved.get("smtp_to") != "":
        # A family that emptied the address in Settings (saved as "") means "no email", so
        # the value from the environment must not bring it back.
        recipient = config.SMTP_TO
    return SmtpSettings(
        host=str(pick("host", config.SMTP_HOST)),
        port=port,
        tls_mode=tls_mode,
        username=str(pick("username", config.SMTP_USERNAME)),
        password=str(saved["smtp_password"]) if "smtp_password" in saved else config.SMTP_PASSWORD,
        from_addr=str(pick("from_addr", config.SMTP_FROM)),
        to=str(recipient or ""),
    )


def save(conn, updates: dict, password: str | None = None) -> None:
    """Persist non-None ``updates``; ``password`` None keeps, "" clears."""
    values = {_KEYS[k]: str(v) for k, v in updates.items() if v is not None}
    if password is not None:
        # An empty string is stored as an explicit blank so it also overrides
        # a password supplied through the environment.
        values["smtp_password"] = password
    if values:
        models.set_settings(conn, values)


def public_view(conn) -> dict:
    s = load(conn)
    return {
        "host": s.host,
        "port": s.port,
        "tls_mode": s.tls_mode,
        "username": s.username,
        "password_set": bool(s.password),
        "from": s.from_addr,
        "to": s.to,
        "configured": s.missing() is None,
    }
