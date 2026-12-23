"""The place where new parts of Home Radar plug in: one file per feature.

Put ``backend/features/<name>.py`` beside this file and it is found. Everything a feature may
say about itself is listed below, and all of it is optional; docs/ADDING_A_FEATURE.md walks
through a small example. ``core.py`` describes the parts that were here before.

What a file may contain:

* ``SCHEMA``: SQL with ``CREATE TABLE IF NOT EXISTS`` for tables of its own, and
  ``COLUMNS = {table: {column: definition}}`` for columns it adds to a table that exists;
* ``on_upgrade(conn, added)``: called with the names that have just been added
  (``{"dns_allowlist.works", "dinners"}``), also on a new installation. It succeeds once: when it
  fails or the computer stops in the middle, everything it wrote is taken back and it is called
  again at the next start. So it never saves (``commit``) by itself;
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
clean-up or a write is waiting, so one cheap query is the rule. A function that raises, or
answers with something else than what is written below, is noted in the log once and passed over,
and whatever it had half written or changed is taken back. The one exception is ``log_row``: see
there.

Feature files are part of the program. Nothing is ever loaded from the data folder.
"""
from __future__ import annotations

import copy
import importlib
import json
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
    "on_upgrade",            # (conn, added: frozenset[str]), never commits
    # What these return or change goes into an answer: JSON values only, no datetime, no set.
    "live",                  # (conn) -> dict | None, at payload["features"][name] of the dashboard
    "person_extras",         # (conn) -> {person id: dict}, at person["extras"][name]
    "person_summary",        # (conn, person_id, summary): may take facts out, in place
    "clear_person_effects",  # (conn, device_ids): these devices leave their person
    "rule_facts",            # (conn, person_id, device_id, now) -> [Fact]
    "log_row",               # (conn, row) -> row | None: what is stored of an ordinary lookup
    "alert_actions",         # (conn, alerts): adds "actions" to alerts, in place
    "on_alert",              # (conn, alert): a new alert was stored. Database only
    "before_cleanup",        # (conn): old rows are about to go
    "connections",           # (conn) -> rows for the list of outside connections (backend/privacy.py)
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


# What ``on_upgrade`` still has to be told about. A row is written together with the table or
# column it names and goes in the same transaction in which ``on_upgrade`` succeeded.
_PENDING = """
CREATE TABLE IF NOT EXISTS feature_upgrades (
    feature TEXT NOT NULL,
    added   TEXT NOT NULL,
    PRIMARY KEY (feature, added)
);
"""


def create_tables(conn) -> None:
    """Add what is missing in the database for every feature file (``models.init_db``)."""
    conn.executescript(_PENDING)
    for name, module in frame().modules:
        try:
            _add_missing(conn, name, module)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        if hasattr(module, "on_upgrade"):
            _finish_upgrade(conn, name, module.on_upgrade)


def _add_missing(conn, name: str, module: Any) -> None:
    schema, columns = getattr(module, "SCHEMA", ""), getattr(module, "COLUMNS", {})
    if not schema and not columns:
        return
    existing = "SELECT name FROM sqlite_master WHERE type = 'table'"
    before = _names(conn, existing)
    # One transaction for the tables, the columns and the note about them: whenever the
    # computer stops, either all of it is there or nothing.
    conn.executescript("BEGIN IMMEDIATE;\n" + schema)
    added = _names(conn, existing) - before
    for table, definitions in columns.items():
        have = _names(conn, f"SELECT name FROM pragma_table_info('{table}')")  # nosec B608 - names from the program
        for column, definition in definitions.items():
            if column not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                added.add(f"{table}.{column}")
    if hasattr(module, "on_upgrade"):
        conn.executemany(
            "INSERT OR IGNORE INTO feature_upgrades (feature, added) VALUES (?, ?)",
            [(name, what) for what in sorted(added)],
        )


def _finish_upgrade(conn, name: str, on_upgrade: Callable[..., Any]) -> None:
    waiting = frozenset(
        row[0] for row in conn.execute("SELECT added FROM feature_upgrades WHERE feature = ?", (name,))
    )
    if not waiting:
        return

    def upgrade(conn) -> None:
        on_upgrade(conn, waiting)
        conn.execute("DELETE FROM feature_upgrades WHERE feature = ?", (name,))

    conn.execute("BEGIN IMMEDIATE")
    _guarded(name, "on_upgrade", upgrade, conn)
    conn.commit()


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


def _guarded(
    name: str, place: str, function: Callable[..., Any], conn, *args,
    check: Callable[[Any], Any] | None = None,
) -> Any:
    """What the function answers; None when it raises or ``check`` does not accept the answer."""
    try:
        with _all_or_nothing(conn):
            answer = function(conn, *args)
            if check is not None and answer is not None:
                answer = check(answer)
            return answer
    except Exception as error:
        tell_once(name, place, error)
        return None


def _ask(place: str, conn, *args, check: Callable[[Any], Any] | None = None) -> list[tuple[str, Any]]:
    """(feature, answer) of every feature that has this function and did not fail."""
    return [
        (name, answer) for name, function in frame().hooks[place]
        if (answer := _guarded(name, place, function, conn, *args, check=check)) is not None
    ]


def _change(place: str, conn, thing: Any, *args, check: Callable[[Any, Any], None]) -> None:
    """Let every feature change this list or dictionary in place. What one that fails had
    already changed is put back."""
    for name, function in frame().hooks[place]:
        before = copy.deepcopy(thing)

        def change(conn, function=function, before=before) -> bool:
            function(conn, *args, thing)
            check(before, thing)
            return True

        if not _guarded(name, place, change, conn):
            thing.clear()
            (thing.extend if isinstance(thing, list) else thing.update)(before)


def _expect(right: bool, what: str) -> None:
    if not right:
        raise TypeError(what)


def _json(value: Any) -> Any:
    """The same value, if a page can be told it."""
    json.dumps(value, allow_nan=False)
    return value


# --- the rules of devices, read again every few seconds -----------------------------------------

_CLOCKS = ("block_start", "block_end", "school_start", "school_end", "weekend_start", "weekend_end")


def _copied(policy: dict) -> dict:
    """A policy that shares none of its lists; much cheaper than copy.deepcopy."""
    return {key: copy.copy(value) if isinstance(value, (list, dict, set)) else value for key, value in policy.items()}


def _check_policies(before: dict[int, dict], after: dict[int, dict]) -> None:
    """Raise when a feature left something that ``decide()`` could not read. It would fail for
    every lookup of the device, and a dangerous website would open."""
    from backend.dns.policy import active_span, household_now, is_valid_clock, parse_instant, pause_active

    _expect(after.keys() == before.keys(), "other devices than before")
    now = None
    for device_id, policy in after.items():
        old = before[device_id]
        if policy == old:
            continue
        _expect(isinstance(policy, dict) and policy.keys() >= old.keys(), "no policy")
        _expect(policy["device_id"] == device_id, "device_id")
        _expect(isinstance(policy["internet_enabled"], int), "internet_enabled")
        for key in ("allowed_domains", "blocked_domains"):
            _expect(isinstance(policy[key], list) and all(isinstance(rule, str) for rule in policy[key]), key)
        until = policy.get("paused_until")
        if until != old.get("paused_until"):
            _expect(until is None or parse_instant(until) is not None, "paused_until")
        for key in _CLOCKS:
            value = policy.get(key)
            _expect(value is None or value == old.get(key) or is_valid_clock(value), key)
        now = now or household_now()
        pause_active(policy, now)
        active_span(policy, now)


def shape_policies(conn, by_device: dict[int, dict]) -> None:
    """Let the features change what holds for these devices (``DnsHooks.policies``)."""
    for name, change in dns_hooks.policies:
        before = {device_id: _copied(policy) for device_id, policy in by_device.items()}

        def shaped(conn, change=change, before=before) -> bool:
            change(conn, by_device)
            _check_policies(before, by_device)
            return True

        if not _guarded(name, "policies", shaped, conn):
            by_device.clear()
            by_device.update(before)


def load_extras(conn) -> dict[str, Any]:
    """{feature: what its ``DnsHooks.load`` returned}, kept with the rules for every lookup."""
    return {
        name: value for name, load in dns_hooks.load
        if (value := _guarded(name, "load", load, conn)) is not None
    }


# --- the functions of the feature files, one caller each ----------------------------------

def _facts(answer: Any) -> dict:
    _expect(isinstance(answer, dict), "not a dictionary")
    return _json(answer)


def live(conn) -> dict[str, dict]:
    return dict(_ask("live", conn, check=_facts))


def _by_person(answer: Any) -> dict[int, dict]:
    _expect(isinstance(answer, dict) and all(isinstance(person, int) for person in answer), "not {person id: ...}")
    return _json(answer)


def person_extras(conn) -> dict[int, dict[str, Any]]:
    """{person id: {feature: what it adds to that person}}"""
    extras: dict[int, dict[str, Any]] = {}
    for name, by_person in _ask("person_extras", conn, check=_by_person):
        for person_id, extra in by_person.items():
            extras.setdefault(person_id, {})[name] = extra
    return extras


def person_summary(conn, person_id: int, summary: dict) -> dict:
    _change("person_summary", conn, summary, person_id, check=lambda _before, after: _json(after))
    return summary


def clear_person_effects(conn, device_ids: list[int]) -> None:
    _ask("clear_person_effects", conn, list(device_ids))


def _rules(answer: Any) -> list[Fact]:
    facts = list(answer)
    _expect(all(isinstance(fact, Fact) and isinstance(fact.order, int) for fact in facts), "not a list of Fact")
    _json([fact.vars for fact in facts])
    return facts


def rule_facts(conn, person_id: int | None, device_id: int | None, now: datetime) -> list[Fact]:
    """Every rule that holds for this person or device, in the order to show them."""
    asked = _ask("rule_facts", conn, person_id, device_id, now, check=_rules)
    return sorted((fact for _, facts in asked for fact in facts), key=lambda fact: fact.order)


def _same_alerts(before: list[dict], after: list[dict]) -> None:
    _expect([alert["id"] for alert in after] == [alert["id"] for alert in before], "other alerts than before")
    _json(after)


def alert_actions(conn, alerts: list[dict]) -> list[dict]:
    _change("alert_actions", conn, alerts, check=_same_alerts)
    return alerts


def on_alert(conn, alert: dict) -> None:
    _ask("on_alert", conn, alert)


# What the page needs of an outside connection, beside "enabled" or "state".
_CONNECTION = ("id", "name", "purpose", "data_sent")


def _connection_rows(answer: Any) -> list[dict]:
    rows = list(answer)
    for row in rows:
        _expect(isinstance(row, dict), "not a list of rows")
        for key in _CONNECTION:
            _expect(isinstance(row.get(key), str), f"a connection without {key}")
        _expect("enabled" in row or "state" in row, "a connection that does not say whether it is used")
    return _json(rows)


def before_cleanup(conn) -> None:
    _ask("before_cleanup", conn)


def connections(conn) -> list[dict]:
    return [row for _, rows in _ask("connections", conn, check=_connection_rows) for row in rows]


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
    (``backend/db/not_kept.py``). Nobody is asked about a website on the danger list: a family
    must find it in the history and in the counts.
    """
    from backend.db.not_kept import is_danger

    asked = frame().hooks["log_row"]
    if not asked or is_danger(row):
        return row
    if not conn.in_transaction:
        # What a feature writes here is saved with the row or not at all. IMMEDIATE, because a
        # transaction that began by reading cannot wait for its turn to write.
        conn.execute("BEGIN IMMEDIATE")
    for name, function in asked:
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
