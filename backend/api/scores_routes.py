"""Household security grade endpoint."""
from __future__ import annotations

from fastapi import APIRouter

from backend.db import get_conn
from backend.monitor.household_grade import household_grade

router = APIRouter(tags=["Security"])


@router.get("/scores/household")
def get_household_grade():
    """Full grade: state, letter, score, headline, components and ranked actions.

    ``actions[].target.screen`` is one of: devices, alerts, findings,
    vulnerabilities, dns, blocklists, settings; ``device_id`` is set when the
    action concerns a single device, else null.
    """
    with get_conn() as conn:
        grade = household_grade(conn)
    grade.pop("alert_penalty", None)
    return grade
