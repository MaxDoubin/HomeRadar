"""Household settings and the first-run setup flow."""
from __future__ import annotations

import ipaddress
import json
import re
import unicodedata
from datetime import time
from functools import lru_cache
from typing import Literal
from zoneinfo import available_timezones

from pydantic import BaseModel, Field, field_validator
from fastapi import APIRouter, Depends, Header, HTTPException, Request

from backend import config
from backend.activity import record_event
from backend.alerts import smtp_settings
from backend.api.deps import require_token
from backend.db import get_conn, models
from backend.dns import essential
from backend.dns.policy import resolve_timezone
from backend.family import DEFAULT_WAKE_TIME
from backend.monitor import lan_access
from backend.security import loopback_trusted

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


_MAX_CUSTOM_DNS_BYTES = 64 * 1024
_MAX_CUSTOM_DNS_ENTRIES = 500
_HOSTNAME_LABEL = re.compile(r"^[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?$")


def _reject_control_chars(value: str, what: str) -> str:
    if any(unicodedata.category(char) in {"Cc", "Zl", "Zp"} for char in value):
        raise ValueError(f"{what} can't contain line breaks or control characters.")
    return value


def _valid_hostname(name: str) -> bool:
    name = name.strip().lower().rstrip(".")
    if not name or len(name) > 253:
        return False
    return all(_HOSTNAME_LABEL.match(label) for label in name.split("."))


def _validate_custom_records(value: str) -> str:
    if len(value.encode("utf-8")) > _MAX_CUSTOM_DNS_BYTES:
        raise ValueError("Custom DNS records are too large (limit 64 KB).")
    try:
        parsed = json.loads(value)
    except (ValueError, RecursionError):
        raise ValueError("Custom DNS records must be valid JSON.") from None
    if not isinstance(parsed, dict):
        raise ValueError('Custom DNS records must be a JSON object like {"nas.home": "192.168.1.10"}.')
    if len(parsed) > _MAX_CUSTOM_DNS_ENTRIES:
        raise ValueError(f"Custom DNS records are limited to {_MAX_CUSTOM_DNS_ENTRIES} entries.")
    for host, address in parsed.items():
        if not _valid_hostname(host):
            raise ValueError(f"{host[:60]!r} isn't a valid hostname.")
        if not isinstance(address, str):
            raise ValueError(f"The value for {host[:60]!r} must be an IP address string.")
        try:
            ipaddress.ip_address(address.strip())
        except ValueError:
            raise ValueError(f"{address[:60]!r} isn't an IP address.") from None
        if essential.covers(host):
            # The DNS proxy would ignore such a record; say so instead of pretending.
            raise ValueError(f"{host[:120]} is always reachable, so it can't point somewhere else.")
    return value


@lru_cache(maxsize=1)
def _known_timezones() -> frozenset[str]:
    """Every IANA name this machine can actually resolve (system files or tzdata)."""
    # Some systems also list machine-local aliases; they are not places a family can pick.
    return frozenset(available_timezones()) - {"localtime", "posixrules", "Factory"}


_WALL_CLOCK = re.compile(r"^[0-9]{2}:[0-9]{2}$")


def _normalize_timezone(value: str) -> str:
    """An IANA timezone name such as ``America/Los_Angeles``.

    Checked against the names zoneinfo lists AND then loaded, so a name that
    is only path-shaped, or listed but unreadable, never reaches the settings
    table: every schedule in the house would silently fall back to the
    computer's own clock.
    """
    name = _reject_control_chars(value.strip(), "Timezone")
    if name not in _known_timezones() or resolve_timezone(name) is None:
        raise ValueError("Pick a timezone from the list.")
    return name


def _normalize_wake_time(value: str) -> str:
    text = value.strip()
    if not _WALL_CLOCK.match(text):
        raise ValueError("Wake-up time must look like 07:00.")
    try:
        return time(int(text[:2]), int(text[3:])).strftime("%H:%M")
    except ValueError:
        raise ValueError("Wake-up time must look like 07:00.") from None


def _normalize_email(value: str) -> str:
    value = _reject_control_chars(value.strip(), "Email address")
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
    digest_language: Literal["en", "es"] | None = None
    dns_upstream: str | None = Field(default=None, max_length=255)
    notifications_enabled: bool | None = None
    custom_dns_records: str | None = Field(default=None)
    # Bedtimes, "pause until tomorrow" and the weekly digest all run on the family's clock.
    household_timezone: str | None = Field(default=None, max_length=64)
    wake_time: str | None = Field(default=None, max_length=5)

    @field_validator("household_timezone")
    @classmethod
    def _known_timezone(cls, value: str | None) -> str | None:
        return None if value is None else _normalize_timezone(value)

    @field_validator("wake_time")
    @classmethod
    def _wake_time_shape(cls, value: str | None) -> str | None:
        return None if value is None else _normalize_wake_time(value)

    @field_validator("household_name")
    @classmethod
    def _name_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if not value.strip():
            raise ValueError("Household name can't be empty.")
        return _reject_control_chars(value.strip(), "Household name")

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
        # Entry-level checks run in update_settings so an unchanged value that was
        # stored before these rules existed never blocks saving other settings.
        return value


class SetupRequest(BaseModel):
    household_name: str = Field(min_length=1, max_length=120)
    digest_email: str = Field(default="", max_length=320)
    digest_language: Literal["en", "es"] = "en"
    dns_upstream: str = Field(default_factory=_default_upstreams, max_length=255)
    notifications_enabled: bool = True

    @field_validator("household_name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Household name can't be empty.")
        return _reject_control_chars(value.strip(), "Household name")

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
        recipient = smtp_settings.load(conn).to
    return {
        "household_name": saved.get("household_name", config.HOUSEHOLD_NAME),
        # The address emails really go to, wherever it was set.
        "digest_email": recipient,
        # "" means the family never chose one; the weekly email is then in English.
        "digest_language": saved.get("digest_language", ""),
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
    if update.custom_dns_records is not None:
        with get_conn() as conn:
            stored = models.get_setting(conn, "custom_dns_records")
        if update.custom_dns_records != stored and not (
            stored is None and update.custom_dns_records.strip() == "{}"
        ):
            try:
                _validate_custom_records(update.custom_dns_records)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail=[{"loc": ["body", "custom_dns_records"], "msg": str(exc), "type": "value_error"}],
                ) from exc
    values = {
        key: str(value).lower() if isinstance(value, bool) else value
        for key, value in update.model_dump(exclude_none=True).items()
    }
    if "digest_email" in values:
        # One recipient for the family to manage: the address typed in Settings is
        # also the one the mail settings use, so an older ``smtp_to`` can't shadow it.
        values["smtp_to"] = values["digest_email"]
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
def get_setup_status(request: Request):
    settings = get_settings()
    # A public-demo visitor may not run setup (security.demo_denies), so asking them to
    # would trap them in the first-run wizard: for them the demo is already set up.
    demo_visitor = config.DEMO_MODE_ENABLED and not loopback_trusted(
        request.headers, request.client.host if request.client else None
    )
    return {
        "complete": settings["setup_complete"] or demo_visitor,
        "defaults": settings,
        "requirements": {
            "dns_restart_required": True,
            "router_change_required": True,
            # Told by the computer Home Radar runs on: the browser may be on another one.
            "mac_asks_about_network": lan_access.asks_first(),
        },
    }


def _require_token_after_setup(
    x_homeradar_token: str | None = Header(default=None, alias="X-HomeRadar-Token"),
    authorization: str | None = Header(default=None),
) -> None:
    """First-run setup is open; re-running it later must not overwrite settings anonymously."""
    with get_conn() as conn:
        complete = models.get_setting(conn, "setup_complete", "false") == "true"
    if complete:
        require_token(x_homeradar_token, authorization)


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
