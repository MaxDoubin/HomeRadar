"""The security digest email: preview and send."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend import config
from backend.alerts.email_digest import build_digest, send_digest
from backend.api.deps import require_token
from backend.db import get_conn, models

router = APIRouter()


@router.get("/digest/preview")
def preview_digest():
    with get_conn() as conn:
        subject, body = build_digest(conn)
    return {"subject": subject, "body": body}


@router.post("/digest/send", dependencies=[Depends(require_token)])
def send_security_digest():
    try:
        with get_conn() as conn:
            return send_digest(conn, models.get_setting(conn, "digest_email", config.SMTP_TO))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
