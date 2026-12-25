"""The security digest email: preview and send."""
from __future__ import annotations

import logging
import smtplib
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException

from backend.alerts.email_digest import build_digest, digest_language, send_digest
from backend.api.deps import require_token
from backend.db import get_conn

logger = logging.getLogger("homeradar.api")
router = APIRouter(tags=["Settings"])
# Without one, the language chosen in Settings is used.
Language = Literal["en", "es"] | None


@router.get("/digest/preview", summary="Preview the security digest email")
def preview_digest(language: Language = None):
    with get_conn() as conn:
        chosen = language or digest_language(conn)
        subject, body = build_digest(conn, chosen)
    return {"subject": subject, "body": body, "language": chosen}


@router.post("/digest/send", summary="Send the security digest email now", dependencies=[Depends(require_token)])
def send_security_digest(language: Language = None):
    try:
        with get_conn() as conn:
            return send_digest(conn, language=language)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (ValueError, smtplib.SMTPException, OSError) as exc:
        logger.warning("Digest send failed: %s", exc)
        raise HTTPException(
            status_code=502,
            detail=(
                "Couldn't send the digest email. Check the email address and "
                "the mail server settings, then try again."
            ),
        ) from exc
