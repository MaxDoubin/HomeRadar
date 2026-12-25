"""Group D: "Am I protected?" coverage, setup help, the address check, and DNS self-test."""
from __future__ import annotations

import ipaddress

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from backend import protection, services
from backend.api.deps import require_token
from backend.db import get_conn
from backend.monitor import address_guard, lan_access

router = APIRouter(tags=["DNS protection"])


@router.get("/protection/status", summary="Whether DNS protection is active and healthy")
def get_protection_status():
    with get_conn() as conn:
        return protection.protection_status(conn, services.dns_proxy)


@router.get("/protection/setup", summary="Instructions and addresses for pointing devices at Home Radar DNS")
def get_protection_setup():
    with get_conn() as conn:
        return protection.setup_data(address_guard.describe(conn))


@router.post(
    "/protection/self-test",
    summary="Run the DNS protection self-test",
    dependencies=[Depends(require_token)],
)
def run_self_test():
    result = protection.run_self_test(services.blocklists, services.categories)
    if result is None:
        raise HTTPException(status_code=429, detail="A self-test is already running. Wait a few seconds and try again.")
    if result["ok"]:
        with get_conn() as conn:
            address_guard.note_self_test_passed(conn)
    return result


@router.post(
    "/protection/lan-access/check",
    summary="Look again whether this Mac lets Home Radar talk to the devices at home",
    dependencies=[Depends(require_token)],
)
def check_lan_access():
    """Answers the `lan_access` block of GET /protection/status.

    `state` is `ok`, `held_back`, `no_network` or `unknown`. Only macOS 15 and newer can hold
    Home Radar back; everywhere else nothing is sent and the state is `unknown`.
    """
    with get_conn() as conn:
        lan_access.look(conn)
        return lan_access.describe(conn, address_guard.describe(conn)["address"])


class _ShownAddress(BaseModel):
    """The address the person saw when they pressed the button, so a later change is not confirmed by accident."""

    address: str | None = Field(default=None, max_length=15)

    @field_validator("address")
    @classmethod
    def _is_ipv4(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return str(ipaddress.IPv4Address(value.strip()))
        except ValueError:
            raise ValueError("That isn't an address like 192.168.1.50.") from None


class ConfirmAddress(_ShownAddress):
    pass


class ReservedAddress(_ShownAddress):
    reserved: bool


@router.post(
    "/protection/address/confirm",
    summary="Say that the router and devices now use Home Radar's current address",
    dependencies=[Depends(require_token)],
)
def confirm_address(body: ConfirmAddress | None = None):
    with get_conn() as conn:
        try:
            address_guard.confirm(conn, body.address if body else None)
        except address_guard.CannotConfirm as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return address_guard.describe(conn)


@router.post(
    "/protection/address/reserved",
    summary="Say whether the router keeps this address for Home Radar",
    dependencies=[Depends(require_token)],
)
def set_address_reserved(body: ReservedAddress):
    with get_conn() as conn:
        try:
            address_guard.set_reserved(conn, body.reserved, body.address)
        except address_guard.CannotConfirm as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return address_guard.describe(conn)
