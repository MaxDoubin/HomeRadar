"""Where a feature file takes part in answering a lookup.

A feature (``backend/features/<name>.py``) fills in ``DNS = DnsHooks(...)``. The functions of
all features are kept here in ready-made tuples, one per place, so a place nobody uses costs
the answer one empty loop.

When the household snapshot is loaded (at most every two seconds, never per lookup):

* ``load(conn)`` returns a value that is kept in ``ctx.extras[name]`` for the functions below;
* ``policies(conn, by_device)`` changes the rules of devices in place: ``{device id: policy}``,
  as ``models.get_device_policy`` gives them. Only the devices in it may be touched, and
  nothing is stored. The values keep their kind (a pause ends at ISO text, a bedtime is
  "HH:MM", lists hold names); otherwise all changes of this feature are taken back.

For one lookup, in the order ``decide()`` runs (backend/dns/decision.py):

* ``before_pause(ctx)``, ``quiet_time(ctx)`` and ``before_lists(ctx)`` return a ``Decision``,
  or None for "go on". Rules of the household use the category ``categories.POLICY``;
* ``skip_match(ctx, match)`` returns True when a listed website should open all the same. It
  is never asked about a website on the danger list.

A website that a feature opens stays open when its answer leads to another name (most do, to a
delivery network): behind it only the danger list counts, as behind one the family allowed. And
the danger list is asked before a ``before_lists`` that closes, so that the family is told.

After the answer was chosen: ``observe(client_ip, domain, ctx, decision)``. One dict or set
operation, nothing else. Help that is always reachable is never shown to it.

These functions run on the answer path: no database, no file, no network. One that raises is
noted in the log once and passed over.
"""
from __future__ import annotations

import logging
import os
import time
import traceback
from collections.abc import Callable, Iterable
from dataclasses import dataclass, fields
from typing import Any

logger = logging.getLogger("homeradar.features")


@dataclass(frozen=True)
class DnsHooks:
    name: str = ""  # the feature's module name; filled in when the feature is loaded
    load: Callable[[Any], Any] | None = None
    policies: Callable[[Any, dict[int, dict]], None] | None = None
    before_pause: Callable[[Any], Any] | None = None
    quiet_time: Callable[[Any], Any] | None = None
    before_lists: Callable[[Any], Any] | None = None
    skip_match: Callable[[Any, Any], bool] | None = None
    observe: Callable[[str, str, Any, Any], None] | None = None


# The ready-made tuples: (feature name, function) of every feature that fills in this place.
load: tuple[tuple[str, Callable[..., Any]], ...] = ()
policies: tuple[tuple[str, Callable[..., Any]], ...] = ()
before_pause: tuple[tuple[str, Callable[..., Any]], ...] = ()
quiet_time: tuple[tuple[str, Callable[..., Any]], ...] = ()
before_lists: tuple[tuple[str, Callable[..., Any]], ...] = ()
skip_match: tuple[tuple[str, Callable[..., Any]], ...] = ()
observe: tuple[tuple[str, Callable[..., Any]], ...] = ()

PLACES = tuple(field.name for field in fields(DnsHooks) if field.name != "name")


def install(features: Iterable[DnsHooks]) -> None:
    """Make the tuples anew from these features, in this order."""
    listed = list(features)
    for place in PLACES:
        globals()[place] = tuple(
            (hooks.name, ask) for hooks in listed if (ask := getattr(hooks, place)) is not None
        )


# --- a function that raises ------------------------------------------------------------

_told: set[tuple[str, str]] = set()


def where(error: BaseException) -> str:
    """What went wrong and where, without the message: that can repeat a website's name."""
    frames = traceback.extract_tb(error.__traceback__)
    place = f" in {os.path.basename(frames[-1].filename)}, line {frames[-1].lineno}" if frames else ""
    return type(error).__name__ + place


def without_words(error: BaseException) -> str:
    """The whole way to an error for whoever mends it: the lines of the program and the kinds
    of errors, without their messages."""
    parts: list[str] = []
    seen: set[int] = set()
    at: BaseException | None = error
    while at is not None and id(at) not in seen:
        seen.add(id(at))
        parts.insert(0, "".join(traceback.format_tb(at.__traceback__)) + type(at).__name__)
        at = at.__cause__ or (None if at.__suppress_context__ else at.__context__)
    return "\n\nthen\n\n".join(parts)


AGAIN_SECONDS = 600.0
_said: dict[str, float] = {}


def tell_now_and_then(log: logging.Logger, what: str, error: BaseException) -> None:
    """Note an error that can come with every lookup: once in ten minutes for each place in
    the program, or it would fill a small disk."""
    line, now = f"{what}: {where(error)}", time.monotonic()
    if now - _said.get(line, -AGAIN_SECONDS) >= AGAIN_SECONDS:
        _said[line] = now
        log.error("%s", line)


def tell_once(name: str, place: str, error: BaseException) -> None:
    """Note a failing function in the log, the first time only."""
    if (name, place) not in _told:
        _told.add((name, place))
        logger.error("The feature %s failed at %s and is passed over there: %s", name, place, where(error))


def forget_told() -> None:
    _told.clear()
    _said.clear()
