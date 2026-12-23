"""Device pairing: pairing codes and API token issuance."""
from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Request

from backend import config, pairing, protection
from backend.api.deps import require_token
from backend.db import get_conn

router = APIRouter(tags=["Pairing"])


class PairClaimRequest(BaseModel):
    code: str = Field(min_length=1, max_length=16, pattern=r"^[0-9]+$")


@router.post("/pair/start", summary="Issue a short-lived pairing code")
def start_pairing():
    """Issue a short-lived pairing code, meant to be read off the dashboard
    or kiosk screen and typed into a mobile device to claim an API token.

    The address is shown beside the code, so people can check that the phone
    found this appliance and not another machine using the same name."""
    with get_conn() as conn:
        issued = pairing.issue_pairing_code(conn)
    ip = protection.lan_ipv4()
    return {**issued, "address": f"{ip}:{config.API_PORT}" if ip else None}


@router.get("/pair/status", summary="Current pairing status")
def get_pairing_status():
    with get_conn() as conn:
        return pairing.pairing_status(conn)


@router.post("/pair/claim", summary="Exchange a pairing code for a token")
def claim_pairing(request: PairClaimRequest, http_request: Request):
    client_ip = http_request.client.host if http_request.client else None
    with get_conn() as conn:
        token = pairing.redeem_pairing_code(conn, request.code, client_ip)
    if token is None:
        raise HTTPException(status_code=400, detail="Invalid, expired, or locked-out pairing code")
    return {"token": token}


@router.get("/pair/local-token", summary="Self-provision a token for the on-appliance dashboard")
def get_local_token():
    """Lets the already-LAN-trusted browser dashboard self-provision a token
    without the human pairing-code ceremony meant for new mobile devices."""
    with get_conn() as conn:
        return {"token": pairing.get_or_create_token(conn)}


@router.post("/pair/regenerate", summary="Revoke the pairing token and mint a new one", dependencies=[Depends(require_token)])
def regenerate_pairing_token():
    """Invalidate the current token and mint a new one. Requires the current
    token so a stranger can't lock the household out of their own appliance."""
    with get_conn() as conn:
        return {"token": pairing.regenerate_token(conn)}
