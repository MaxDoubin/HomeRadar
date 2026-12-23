"""What ``decide()`` is told about one lookup, put together in one place.

The proxy uses these functions for real lookups, and "Check a website" uses them to say
what a real lookup would get.
"""
from __future__ import annotations

import logging
from datetime import datetime

from backend import quarantine
from backend.db import get_conn
from backend.dns import essential
from backend.dns.category_lists import CategoryManager
from backend.dns.decision import Decision, QueryContext, danger_alone, decide
from backend.dns.hooks import tell_now_and_then
from backend.dns.policy import household_now
from backend.dns.snapshot import Snapshot

logger = logging.getLogger("homeradar.dns")


def household_sources(blocklists, categories: CategoryManager | None) -> list:
    """The block lists a lookup is checked against, most dangerous first."""
    if categories is None:
        return [blocklists]
    return [*categories.sources(), categories.gate(blocklists)]


def lookup_context(
    snapshot: Snapshot, device: dict | None, domain: str, query_type: str, sources: list,
    *, held: bool = False, now: datetime | None = None, trace: list[dict] | None = None,
) -> QueryContext:
    """Everything ``decide()`` needs for one lookup.

    The ONE place a lookup's context is put together: the proxy uses it for real lookups
    and "Is this website blocked?" uses it to say what a real lookup would get, so the
    two cannot drift apart. ``held``: the lookup comes from a new device that is not in
    the list yet. ``now``: another moment to ask about, in the household's time zone; every
    step goes by it. ``trace``: a list that collects the steps. Raises if a waiting device's
    status cannot be read.
    """
    asked_about = now
    now = now or household_now(snapshot.settings.get("household_timezone"))
    quarantined = None  # Group C: family
    if held:
        quarantined = quarantine.waiting_decision()
    elif (device and device["id"] in snapshot.quarantined
            and essential.group_of(essential.match(domain)) != essential.WIFI_CALLING):
        # Only devices that were waiting for approval when the snapshot loaded pay
        # for a database read (guest passes and limited-guest rules depend on the
        # domain and the clock); every other lookup stays off the database.
        with get_conn() as conn:
            quarantined = quarantine.dns_decision(conn, device["id"], domain, asked_about)
    return QueryContext(
        domain=domain,
        query_type=query_type,
        device=device,
        policy=snapshot.policies.get(device["id"]) if device else None,
        now=now,
        settings=snapshot.settings,
        block_sources=sources,
        category_modes=snapshot.modes.get(device["id"], {}) if device else {},
        quarantine=quarantined,  # Group C: family
        clock=now,
        safesearch=snapshot.safesearch.get(device["id"], (None, None)) if device else (None, None),
        extras=snapshot.extras,
        trace=trace,
    )


def decide_or_allow(ctx: QueryContext) -> Decision:
    """``decide()``, failing open: a bug in a decision stage must never turn protection
    off silently or take the household offline, so it resolves plainly, loudly logged. Only a
    website on the danger list stays closed: that list is asked again, alone."""
    try:
        return decide(ctx)
    except Exception as error:
        # Neither the website nor the error's own words, which can repeat it.
        tell_now_and_then(logger, "The DNS decision failed and lookups are answered as they come", error)
    try:
        return danger_alone(ctx) or Decision()
    except Exception as error:
        tell_now_and_then(logger, "The danger list could not be asked", error)
        return Decision()
