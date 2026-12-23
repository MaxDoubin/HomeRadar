"""SMTP settings, test-send, and weekly digest schedule endpoints.

The SMTP password is write-only: no response ever contains it.
"""
from __future__ import annotations

from dataclasses import replace

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.alerts import digest_scheduler, smtp_settings
from backend.alerts.digest_spanish import to_spanish
from backend.alerts.email_digest import EmailSendError, build_message, deliver, digest_language
from backend.dns.policy import is_valid_clock
from backend.api.deps import require_token
from backend.db import get_conn

router = APIRouter(tags=["Settings"])



class EmailSettingsUpdate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    host: str | None = Field(default=None, max_length=253)
    port: int | None = Field(default=None, ge=1, le=65535)
    tls_mode: str | None = None
    username: str | None = Field(default=None, max_length=256)
    password: str | None = Field(default=None, max_length=512)
    from_addr: str | None = Field(default=None, alias="from", max_length=320)
    to: str | None = Field(default=None, max_length=320)

    @field_validator("host")
    @classmethod
    def _host(cls, value):
        value = value.strip() if value is not None else None
        if value and not smtp_settings.valid_host(value):
            raise ValueError("Enter a hostname like smtp.example.com")
        return value

    @field_validator("tls_mode")
    @classmethod
    def _tls(cls, value):
        if value is not None and value not in smtp_settings.TLS_MODES:
            raise ValueError("tls_mode must be none, starttls, or ssl")
        return value

    @field_validator("from_addr", "to")
    @classmethod
    def _address(cls, value):
        value = value.strip() if value is not None else None
        if value and not smtp_settings.valid_address(value):
            raise ValueError("Enter a valid email address")
        return value

    @field_validator("username")
    @classmethod
    def _no_newlines(cls, value):
        if value is not None and any(c in value for c in "\r\n\x00"):
            raise ValueError("Invalid characters")
        return value

    def updates(self) -> dict:
        return {
            "host": self.host,
            "port": self.port,
            "tls_mode": self.tls_mode,
            "username": self.username,
            "from_addr": self.from_addr,
            "to": self.to,
        }


class DigestScheduleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    day: int | None = Field(default=None, ge=0, le=6)
    time: str | None = None

    @field_validator("time")
    @classmethod
    def _time(cls, value):
        if value is not None:
            if len(value) != 5 or value[2] != ":" or not is_valid_clock(value):
                raise ValueError('time must be "HH:MM"')
        return value


@router.get("/settings/email", summary="Get email delivery settings (password never returned)")
def get_email_settings():
    with get_conn() as conn:
        return smtp_settings.public_view(conn)


@router.put(
    "/settings/email",
    summary="Update email delivery settings",
    dependencies=[Depends(require_token)],
)
def put_email_settings(update: EmailSettingsUpdate):
    """Partial update: omitted/null fields keep their value.  ``password``
    omitted/null keeps the stored one, "" clears it. A stored password is also cleared
    when the server changes (``password_dropped``): it has to be typed again."""
    with get_conn() as conn:
        dropped = smtp_settings.save(conn, update.updates(), password=update.password)
        return {**smtp_settings.public_view(conn), "password_dropped": dropped}


@router.post("/settings/email/test", summary="Send a test email", dependencies=[Depends(require_token)])
def send_test_email(override: EmailSettingsUpdate | None = None):
    """Send a test email with saved settings, plus any unsaved overrides."""
    with get_conn() as conn:
        cfg = smtp_settings.load(conn)
        spanish = digest_language(conn) == "es"
    if override is not None:
        changes = {k: v for k, v in override.updates().items() if v is not None}
        if override.password is None and smtp_settings.needs_password_again(cfg, changes):
            return {"ok": False, "message": "Type the email password again to use a different server."}
        if override.password is not None:
            changes["password"] = override.password
        cfg = replace(cfg, **changes)
    problem = cfg.missing()
    if problem:
        return {"ok": False, "message": problem}
    subject = "Home Radar test email"
    body = "This is a test email from Home Radar. Your email settings work."
    if spanish:
        subject, body = to_spanish(subject), to_spanish(body)
    try:
        message = build_message(cfg, cfg.to, subject, body)
    except ValueError:
        # Group F: control characters (CR/LF) in an address are refused, not a 500.
        return {"ok": False, "message": "Email addresses can't contain line breaks or control characters."}
    try:
        deliver(cfg, message)
    except EmailSendError as exc:
        return {"ok": False, "message": exc.user_message}
    with get_conn() as conn:
        smtp_settings.record_use(conn)
    return {"ok": True, "message": f"Test email sent to {cfg.to}"}


@router.get("/settings/digest-schedule", summary="Get the digest email schedule")
def get_digest_schedule():
    with get_conn() as conn:
        return digest_scheduler.get_schedule(conn)


@router.put(
    "/settings/digest-schedule",
    summary="Update the digest email schedule",
    dependencies=[Depends(require_token)],
)
def put_digest_schedule(update: DigestScheduleUpdate):
    if update.model_dump(exclude_none=True) == {}:
        raise HTTPException(status_code=422, detail="Nothing to update")
    with get_conn() as conn:
        return digest_scheduler.set_schedule(
            conn, enabled=update.enabled, day=update.day, at=update.time
        )
