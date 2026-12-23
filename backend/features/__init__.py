"""The place where new parts of Home Radar plug in: one file per feature.

Put ``backend/features/<name>.py`` beside this file and it is found. Everything a feature may
say about itself is listed below, and all of it is optional; docs/ADDING_A_FEATURE.md walks
through a small example. ``core.py`` describes the parts that were here before.

What a file may contain:

* ``SCHEMA``: SQL with ``CREATE TABLE IF NOT EXISTS`` for tables of its own, and
  ``COLUMNS = {table: {column: definition}}`` for columns it adds to a table that exists;
* ``on_upgrade(conn, added)``: called once, with the names that have just been added
  (``{"dns_allowlist.works", "dinners"}``), also on a new installation;
* ``TABLES = {table: Table(...)}``: what each of its tables is, so that cleaning up, backups,
  exports and "delete my history" treat it properly;
* ``ROUTERS = ["backend.api.<name>_routes"]`` and ``ROLES = {"POST /path/{id}": "parent"}``: its
  addresses and who may use them. An address without a role needs the key and fails a test;
* ``DEMO_POSTS = {"/path"}``: what a visitor of the public demo may send, too;
* ``NO_POLICY_CHANGE = {"POST /path"}``: changes nothing about websites, so the rules in memory
  are not read again after it;
* ``JOBS = [Job(...)]`` (backend/jobs.py) and ``DNS = DnsHooks(...)`` (backend/dns/hooks.py);
* ``SENTENCES = SentenceNotes(...)``: English the backend writes, for the translation tests;
* functions named like the ones in ``HOOKS`` below.

Functions get an open database connection and never open one. They run where a page, the
clean-up or a write is waiting, so one cheap query is the rule. A function that raises is noted
in the log once and passed over, and whatever it had half written is taken back. The one
exception is ``log_row``: see there.

Feature files are part of the program. Nothing is ever loaded from the data folder.
"""
from __future__ import annotations

import importlib
import logging
import pkgutil
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from backend.dns import hooks as dns_hooks
from backend.dns.hooks import tell_once, where

logger = logging.getLogger("homeradar.features")

KINDS = ("home", "rules", "history", "cache", "keys")
PUBLIC, HOME, VIEWER, PARENT = "public", "home", "viewer", "parent"
ROLE_NAMES = (PUBLIC, HOME, VIEWER, PARENT)

# Functions a feature file may have, beside the lookups in DNS.
HOOKS = (
    "on_upgrade",            # (conn, added: frozenset[str])
    "live",                  # (conn) -> dict | None, at payload["features"][name] of the dashboard
    "person_extras",         # (conn) -> {person id: dict}, at person["extras"][name]
    "person_summary",        # (conn, person_id, summary): may take facts out, in place
    "clear_person_effects",  # (conn, device_ids): these devices leave their person
    "rule_facts",            # (conn, person_id, device_id, now) -> [Fact]
    "log_row",               # (conn, row) -> row | None: the last word on a stored lookup
    "alert_actions",         # (conn, alerts): adds "actions" to alerts, in place
    "on_alert",              # (conn, alert): a new alert was stored. Database only
    "before_cleanup",        # (conn): old rows are about to go
    "connections",           # (conn) -> rows for the list of outside connections
    "seed_demo",             # (conn, home: DemoHome): first removes its own old simulated rows
)


@dataclass(frozen=True)
class Table:
    """What a table holds.

    ``kind``: "home" (who and what lives here), "rules" (what the family decided), "history"
    (what happened), "cache" (can be fetched or worked out again) or "keys" (never in a backup,
    an export or an answer).
    """

    kind: str
    essential: bool = False      # history that a small backup keeps all the same
    device: str | None = None    # column with a device's id: these rows go when it is forgotten
    person: str | None = None    # column with a person's id: these rows go with the person
    scope: str | None = None     # "delete my history" empties it with this choice
    # In the export: None = unless it is a cache or holds keys; False = no; or these columns only.
    export: bool | tuple[str, ...] | None = None


@dataclass(frozen=True)
class Fact:
    """One rule that holds for a person, as a code the page has words for."""

    code: str
    vars: dict[str, Any] = field(default_factory=dict)
    order: int = 50
    temporary: bool = False


@dataclass(frozen=True)
class SentenceNotes:
    """For scripts/gen_backend_sentences.py: English a feature's backend writes.

    ``samples``: {the text between the braces of an f-string: values to put there}.
    ``internal``: {sentence no page can show: why}.
    ``collect(conn)``: yields sentences from the real functions, run in an empty database.
    """

    samples: dict[str, tuple[str, ...]] = field(default_factory=dict)
    internal: dict[str, str] = field(default_factory=dict)
    collect: Callable[[Any], Iterable[str]] | None = None


@dataclass(frozen=True)
class Frame:
    """Everything the feature files say, put together once."""

    modules: tuple[tuple[str, Any], ...]
    hooks: dict[str, tuple[tuple[str, Callable[..., Any]], ...]]
    dns: tuple[dns_hooks.DnsHooks, ...]
    tables: dict[str, Table]
    owners: dict[str, str]
    roles: dict[str, str]
    demo_posts: frozenset[str]
    no_policy_change: frozenset[str]


_frame: Frame | None = None
_loading = threading.RLock()


def _shipped() -> list[tuple[str, Any]]:
    names = sorted(info.name for info in pkgutil.iter_modules(__path__))
    names.sort(key=lambda name: name != "core")
    return [(name, importlib.import_module(f"{__name__}.{name}")) for name in names]


def build(modules: Iterable[tuple[str, Any]]) -> Frame:
    """Put these feature files together. Two that claim the same table or address, or a word
    that does not exist, are mistakes in the program, so they stop it here."""
    listed = tuple(modules)
    tables: dict[str, Table] = {}
    owners: dict[str, str] = {}
    roles: dict[str, str] = {}
    for name, module in listed:
        for table, entry in getattr(module, "TABLES", {}).items():
            if table in tables:
                raise ValueError(f"the table {table} belongs to {owners[table]}, not to {name}")
            if entry.kind not in KINDS:
                raise ValueError(f"{name}: {table} has the unknown kind {entry.kind}")
            tables[table], owners[table] = entry, name
        for route, role in getattr(module, "ROLES", {}).items():
            if route in roles:
                raise ValueError(f"{name}: {route} has a role already")
            if role not in ROLE_NAMES:
                raise ValueError(f"{name}: {route} has the unknown role {role}")
            roles[route] = role
    return Frame(
        modules=listed,
        hooks={
            place: tuple((name, getattr(module, place)) for name, module in listed if hasattr(module, place))
            for place in HOOKS
        },
        dns=tuple(
            replace(module.DNS, name=name) for name, module in listed if hasattr(module, "DNS")
        ),
        tables=tables, owners=owners, roles=roles,
        demo_posts=frozenset(path for _, module in listed for path in getattr(module, "DEMO_POSTS", ())),
        no_policy_change=frozenset(
            route for _, module in listed for route in getattr(module, "NO_POLICY_CHANGE", ())
        ),
    )


def frame() -> Frame:
    """The feature files, loaded at first use."""
    global _frame
    if _frame is None:
        with _loading:
            if _frame is None:
                built = build(_shipped())
                dns_hooks.install(built.dns)
                _frame = built
    return _frame


def tables() -> dict[str, Table]:
    return frame().tables


def roles() -> dict[str, str]:
    """{"GET /devices/{device_id}": "parent"} for every declared address."""
    return frame().roles


def leaves_policy_alone(route: str | None) -> bool:
    return route in frame().no_policy_change


def routers() -> list:
    """The routers of the feature files, in the order of their names."""
    return [
        importlib.import_module(named).router if isinstance(named, str) else named
        for _, module in frame().modules for named in getattr(module, "ROUTERS", ())
    ]


def jobs() -> list:
    return [job for _, module in frame().modules for job in getattr(module, "JOBS", ())]


def sentence_notes() -> dict[str, SentenceNotes]:
    return {name: module.SENTENCES for name, module in frame().modules if hasattr(module, "SENTENCES")}


# --- the database ----------------------------------------------------------------------

def _names(conn, sql: str) -> set[str]:
    return {row[0] for row in conn.execute(sql)}


def create_tables(conn) -> None:
    """Add what is missing in the database for every feature file (``models.init_db``)."""
    existing = "SELECT name FROM sqlite_master WHERE type = 'table'"
    for name, module in frame().modules:
        before = _names(conn, existing)
        if schema := getattr(module, "SCHEMA", ""):
            conn.executescript(schema)
        added = _names(conn, existing) - before
        for table, columns in getattr(module, "COLUMNS", {}).items():
            have = _names(conn, f"SELECT name FROM pragma_table_info('{table}')")  # nosec B608 - names from the program
            for column, definition in columns.items():
                if column not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                    added.add(f"{table}.{column}")
        if added and hasattr(module, "on_upgrade"):
            _guarded(name, "on_upgrade", module.on_upgrade, conn, frozenset(added))


@contextmanager
def _all_or_nothing(conn) -> Iterator[None]:
    """Take back what a function wrote when it raises."""
    conn.execute("SAVEPOINT feature")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK TO feature")
        conn.execute("RELEASE feature")
        raise
    conn.execute("RELEASE feature")


def _guarded(name: str, place: str, function: Callable[..., Any], conn, *args) -> Any:
    try:
        with _all_or_nothing(conn):
            return function(conn, *args)
    except Exception as error:
        tell_once(name, place, error)
        return None


def _ask(place: str, conn, *args) -> list[tuple[str, Any]]:
    """(feature, answer) of every feature that has this function and did not fail."""
    return [
        (name, answer) for name, function in frame().hooks[place]
        if (answer := _guarded(name, place, function, conn, *args)) is not None
    ]


def shape_policies(conn, by_device: dict[int, dict]) -> None:
    """Let the features change what holds for these devices (``DnsHooks.policies``)."""
    for name, change in dns_hooks.policies:
        before = {device_id: dict(policy) for device_id, policy in by_device.items()}
        try:
            change(conn, by_device)
        except Exception as error:
            tell_once(name, "policies", error)
            by_device.clear()
            by_device.update(before)


def load_extras(conn) -> dict[str, Any]:
    """{feature: what its ``DnsHooks.load`` returned}, kept with the rules for every lookup."""
    extras = {}
    for name, load in dns_hooks.load:
        try:
            extras[name] = load(conn)
        except Exception as error:
            tell_once(name, "load", error)
    return extras


# --- the functions of the feature files, one caller each ----------------------------------

def live(conn) -> dict[str, dict]:
    return dict(_ask("live", conn))


def person_extras(conn) -> dict[int, dict[str, Any]]:
    """{person id: {feature: what it adds to that person}}"""
    extras: dict[int, dict[str, Any]] = {}
    for name, by_person in _ask("person_extras", conn):
        for person_id, extra in by_person.items():
            extras.setdefault(person_id, {})[name] = extra
    return extras


def person_summary(conn, person_id: int, summary: dict) -> dict:
    _ask("person_summary", conn, person_id, summary)
    return summary


def clear_person_effects(conn, device_ids: list[int]) -> None:
    _ask("clear_person_effects", conn, device_ids)


def rule_facts(conn, person_id: int | None, device_id: int | None, now: datetime) -> list[Fact]:
    """Every rule that holds for this person or device, in the order to show them."""
    found = [fact for _, facts in _ask("rule_facts", conn, person_id, device_id, now) for fact in facts]
    return sorted(found, key=lambda fact: fact.order)


def alert_actions(conn, alerts: list[dict]) -> list[dict]:
    _ask("alert_actions", conn, alerts)
    return alerts


def on_alert(conn, alert: dict) -> None:
    _ask("on_alert", conn, alert)


def before_cleanup(conn) -> None:
    _ask("before_cleanup", conn)


def connections(conn) -> list[dict]:
    return [row for _, rows in _ask("connections", conn) for row in rows]


def seed_demo(conn, home) -> None:
    _ask("seed_demo", conn, home)


# --- a stored lookup: when in doubt, without the website --------------------------------------

LOG_WARNING_SECONDS = 3600.0
_last_log_warning: float | None = None


def _say_reduced(name: str, what: str) -> None:
    """One line in the log, at most once an hour, that never names the website."""
    global _last_log_warning
    now = time.monotonic()
    if _last_log_warning is None or now - _last_log_warning >= LOG_WARNING_SECONDS:
        _last_log_warning = now
        logger.warning(
            "The feature %s could not say how much of a lookup to keep (%s). "
            "Until it can, lookups are stored without the website.", name, what,
        )


def log_row(conn, row: dict) -> dict | None:
    """What is stored of this lookup; None = nothing at all, no row and no count.

    A feature may leave facts out here, because the family chose that they are not written
    down. So this function fails closed, unlike all others: when one raises, or answers with
    something that is no row, only "this device, in this hour" is stored
    (``backend/db/not_kept.py``). A website on the danger list keeps its name.
    """
    for name, function in frame().hooks["log_row"]:
        try:
            with _all_or_nothing(conn):
                changed = function(conn, dict(row))
                if changed is None:
                    return None
                if not isinstance(changed, dict) or changed.keys() != row.keys():
                    raise TypeError("neither a row nor None")
        except Exception as error:
            _say_reduced(name, where(error))
            return _reduced(conn, row)
        row = changed
    return row


def _reduced(conn, row: dict) -> dict:
    from backend.db import models
    from backend.db.not_kept import reduce_row
    from backend.dns.policy import household_now

    try:
        zone = household_now(models.get_setting(conn, "household_timezone")).tzinfo
    except Exception:
        zone = None
    return reduce_row(row, zone)
