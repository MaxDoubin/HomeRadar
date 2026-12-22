"""Group D: "Am I protected?" coverage, setup help, and DNS self-test."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend import protection, services
from backend.api.deps import require_token
from backend.db import get_conn

router = APIRouter(tags=["DNS protection"])


@router.get("/protection/status", summary="Whether DNS protection is active and healthy")
def get_protection_status():
    with get_conn() as conn:
        return protection.protection_status(conn, services.dns_proxy)


@router.get("/protection/setup", summary="Instructions and addresses for pointing devices at Home Radar DNS")
def get_protection_setup():
    return protection.setup_data()


@router.post(
    "/protection/self-test",
    summary="Run the DNS protection self-test",
    dependencies=[Depends(require_token)],
)
def run_self_test():
    result = protection.run_self_test(services.blocklists, services.categories)
    if result is None:
        raise HTTPException(status_code=429, detail="A self-test is already running. Wait a few seconds and try again.")
    return result
