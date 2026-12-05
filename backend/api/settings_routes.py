"""Household settings and the first-run setup flow."""
from __future__ import annotations

import ipaddress
import json
from datetime import time

from pydantic import BaseModel, Field, field_validator
from fastapi import APIRouter, Cookie, Depends, Header

from backend import config
from backend.activity import record_event
from backend.api.deps import require_token
from backend.db import get_conn, models
from backend.dns.policy import resolve_timezone
from backend.family import DEFAULT_WAKE_TIME

router = APIRouter()


def _default_upstreams() -> str:
    return ",".join(config.DNS_UPSTREAMS)


def _normalize_upstreams(value: str) -> str:
    parts = [part.strip() for part in value.split(",") if part.strip()]
    if not parts:
        raise ValueError("Enter at least one DNS server IP address.")
    for part in parts:
        try:
            ipaddress.ip_address(part)
        except ValueError:
            raise ValueError(f"{part!r} isn't an IP address. Use something like 1.1.1.1.") from None
    return ",".join(parts)


def _normalize_email(value: str) -> str:
    value = value.strip()
    if value and (" " in value or "@" not in value or "." not in value.rsplit("@", 1)[-1]):
        raise ValueError("Enter a valid email address.")
    return value


_PROTECTION_SETTINGS = {
    "notifications_enabled": lambda v: (
        "Security notifications were turned on"
        if v == "true" else "Security notifications were turned off"
    ),
    "dns_upstream": lambda v: "The internet lookup servers were changed",
}


def _protection_default(key: str) -> str:
    return _default_upstreams() if key == "dns_upstream" else "true"


class SettingsUpdate(BaseModel):
    household_name: str | None = Field(default=None, max_length=120)
    digest_email: str | None = Field(default=None, max_length=320)
    dns_upstream: str | None = Field(default=None, max_length=255)
    notifications_enabled: bool | None = None
    custom_dns_records: str | None = Field(default=None)
    # Bedtimes, "pause until tomorrow" and the weekly digest all run on the family's clock.
    household_timezone: str | None = Field(default=None, max_length=64)
    wake_time: str | None = Field(default=None, max_length=5)

    @field_validator("household_timezone")
    @classmethod
    def _known_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return value
        name = value.strip()
        if resolve_timezone(name) is None:
            raise ValueError("Pick a timezone from the list.")
        return name

    @field_validator("wake_time")
    @classmethod
    def _wake_time_shape(cls, value: str | None) -> str | None:
        if value is None:
            return value
        text = value.strip()
        try:
            if len(text) != 5 or text[2] != ":":
                raise ValueError
            return time(int(text[:2]), int(text[3:])).strftime("%H:%M")
        except ValueError:
            raise ValueError("Wake-up time must look like 07:00.") from None

    @field_validator("household_name")
    @classmethod
    def _name_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if not value.strip():
            raise ValueError("Household name can't be empty.")
        return value.strip()

    @field_validator("digest_email")
    @classmethod
    def _email_shape(cls, value: str | None) -> str | None:
        return None if value is None else _normalize_email(value)

    @field_validator("dns_upstream")
    @classmethod
    def _upstreams_are_ips(cls, value: str | None) -> str | None:
        return None if value is None else _normalize_upstreams(value)

    @field_validator("custom_dns_records")
    @classmethod
    def _records_json(cls, value: str | None) -> str | None:
        if value is None:
            return value
        try:
            parsed = json.loads(value)
        except ValueError:
            raise ValueError("Custom DNS records must be valid JSON.") from None
        if not isinstance(parsed, dict):
            raise ValueError('Custom DNS records must be a JSON object like {"nas.home": "192.168.1.10"}.')
        return value


class SetupRequest(BaseModel):
    household_name: str = Field(min_length=1, max_length=120)
    digest_email: str = Field(default="", max_length=320)
    dns_upstream: str = Field(default_factory=_default_upstreams, max_length=255)
    notifications_enabled: bool = True

    @field_validator("household_name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Household name can't be empty.")
        return value.strip()

    @field_validator("digest_email")
    @classmethod
    def _email_shape(cls, value: str) -> str:
        return _normalize_email(value)

    @field_validator("dns_upstream")
    @classmethod
    def _upstreams_are_ips(cls, value: str) -> str:
        return _normalize_upstreams(value)


@router.get("/settings")
def get_settings():
    with get_conn() as conn:
        saved = models.get_settings(conn)
    return {
        "household_name": saved.get("household_name", config.HOUSEHOLD_NAME),
        "digest_email": saved.get("digest_email", config.SMTP_TO),
        "dns_upstream": saved.get("dns_upstream", _default_upstreams()),
        "notifications_enabled": saved.get("notifications_enabled", "true") == "true",
        "dns_enabled": config.DNS_ENABLED,
        "setup_complete": saved.get("setup_complete", "false") == "true",
        "custom_dns_records": saved.get("custom_dns_records", "{}"),
        # "" means the family never chose one, so the computer's own clock is used.
        "household_timezone": saved.get("household_timezone", ""),
        "wake_time": saved.get("wake_time") or DEFAULT_WAKE_TIME,
    }


@router.patch("/settings", dependencies=[Depends(require_token)])
def update_settings(update: SettingsUpdate):
    values = {
        key: str(value).lower() if isinstance(value, bool) else value
        for key, value in update.model_dump(exclude_none=True).items()
    }
    with get_conn() as conn:
        saved = models.get_settings(conn)
        for key, label in _PROTECTION_SETTINGS.items():
            if key in values and values[key] != saved.get(key, _protection_default(key)):
                record_event(
                    conn, "protection_changed", label(values[key]),
                    meta={"setting": key, "value": values[key]},
                )
        models.set_settings(conn, values)
    return get_settings()


@router.get("/setup")
def get_setup_status():
    settings = get_settings()
    return {
        "complete": settings["setup_complete"],
        "defaults": settings,
        "requirements": {
            "dns_restart_required": True,
            "router_change_required": True,
        },
    }


def _require_token_after_setup(
    x_homeradar_token: str | None = Header(default=None, alias="X-HomeRadar-Token"),
    authorization: str | None = Header(default=None),
    homeradar_token: str | None = Cookie(default=None),
) -> None:
    """First-run setup is open; re-running it later must not overwrite settings anonymously."""
    with get_conn() as conn:
        complete = models.get_setting(conn, "setup_complete", "false") == "true"
    if complete:
        require_token(x_homeradar_token, authorization, homeradar_token)


@router.post("/setup", dependencies=[Depends(_require_token_after_setup)])
def complete_setup(setup: SetupRequest):
    with get_conn() as conn:
        models.set_settings(
            conn,
            {
                **setup.model_dump(),
                "notifications_enabled": str(setup.notifications_enabled).lower(),
                "setup_complete": "true",
            },
        )
    return {
        "complete": True,
        "settings": get_settings(),
        "next_step": (
            "Restart the appliance after applying DNS environment changes, test one "
            "client, then update the router DHCP DNS setting."
        ),
    }
