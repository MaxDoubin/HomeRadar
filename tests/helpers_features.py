"""What the tests of a feature file share.

* ``make_home(conn)``: a small household: Mom, Leo and Sofia, each with a device;
* ``plant(monkeypatch, conn, "dinner_test", DNS=DnsHooks(...), SCHEMA=..., ...)``: a feature
  file for one test, as if it lay in backend/features. Everything is undone afterwards;
* ``check_matches_proxy(conn, device, domain, now)``: "Is this website blocked?" and the real
  filter must say the same.

``conn`` is a connection to the test's own database (the ``patched_db`` fixture). An app that
should have the planted addresses is made after ``plant``, with ``new_app()``.
"""
from __future__ import annotations

import types
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

from dnslib import QTYPE, RR, A, DNSRecord
from fastapi import FastAPI

from backend import family, features, services
from backend.api.protection_routes import check_domain
from backend.db import models
from backend.dns import hooks
from backend.dns.proxy import DNSProxy, is_own_block

ZONE = ZoneInfo("America/Los_Angeles")
# A Wednesday. Leo's bedtime is 8:30 PM and Sofia's 10 PM, both until the morning.
NOON = datetime(2026, 3, 11, 12, 0, tzinfo=ZONE)
EVENING = NOON.replace(hour=21)  # Leo sleeps, Sofia does not
NIGHT = NOON.replace(hour=23)    # both do

_FAMILY = (
    # name, role, device, MAC address, last number of the address, bedtime
    ("Mom", "adult", "phone", "3C:06:30:00:00:01", 31, None),
    ("Leo", "kid", "tablet", "3C:06:30:00:00:02", 32, ("20:30", "07:00")),
    ("Sofia", "teen", "laptop", "3C:06:30:00:00:03", 33, ("22:00", "06:30")),
)


@dataclass(frozen=True)
class Home:
    people: dict[str, int]   # "Mom", "Leo", "Sofia" -> id
    devices: dict[str, int]  # "phone" (Mom), "tablet" (Leo), "laptop" (Sofia), "tv" (nobody's) -> id
    addresses: dict[str, str]


def make_home(conn) -> Home:
    models.set_settings(conn, {"household_timezone": "America/Los_Angeles"})
    people, devices, addresses = {}, {}, {}

    def device(key: str, mac: str, number: int) -> int:
        addresses[key] = f"192.168.1.{number}"
        devices[key] = models.upsert_device(conn, mac, addresses[key], f"test-{key}", "Example", device_type=key)
        models.set_device_authorization(conn, devices[key], 1)
        return devices[key]

    for name, role, key, mac, number, bedtime in _FAMILY:
        starts, ends = bedtime or (None, None)
        people[name] = conn.execute(
            """INSERT INTO people (name, emoji, color, role, school_start, school_end, weekend_start,
                   weekend_end, created_at, updated_at) VALUES (?, '', '#336699', ?, ?, ?, ?, ?, ?, ?)""",
            (name, role, starts, ends, starts, ends, "2026-01-01", "2026-01-01"),
        ).lastrowid
        family.assign_devices(conn, people[name], [device(key, mac, number)])
    device("tv", "3C:06:30:00:00:04", 34)
    conn.commit()
    return Home(people, devices, addresses)


def plant(monkeypatch, conn, name: str, **parts):
    """A feature file called ``name`` with these parts (SCHEMA, TABLES, DNS, ROLES, log_row...),
    beside those that ship. Its tables are created at once. Returns the module."""
    module = types.ModuleType(f"backend.features.{name}")
    for part, value in parts.items():
        setattr(module, part, value)
    before = features.frame()
    kept = [(own, other) for own, other in before.modules if own != name]
    after = features.build([*kept, (name, module)])
    monkeypatch.setattr(features, "_frame", after)
    for place in hooks.PLACES:
        monkeypatch.setattr(hooks, place, getattr(hooks, place))  # so that it is put back
    monkeypatch.setattr(hooks, "_told", set())
    monkeypatch.setattr(features, "_last_log_warning", None)
    hooks.install(after.dns)
    if conn is not None:
        features.create_tables(conn)
        conn.commit()
    return module


def new_app() -> FastAPI:
    """The real app, with the addresses of the features planted until now."""
    from backend.main import register_routes
    from backend.security import ApplianceSecurityMiddleware

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    register_routes(app)
    app.add_middleware(ApplianceSecurityMiddleware)
    return app


def real_proxy(monkeypatch=None, sources=None) -> DNSProxy:
    """The real filter with nothing outside: every allowed website is at 203.0.113.10."""
    proxy = DNSProxy(services.blocklists, dynamic_upstream=False, categories=services.categories)

    def outside(payload: bytes) -> bytes:
        request = DNSRecord.parse(payload)
        reply = request.reply()
        if request.q.qtype == QTYPE.A:
            reply.add_answer(RR(request.q.qname, QTYPE.A, rdata=A("203.0.113.10"), ttl=60))
        return reply.pack()

    proxy._forward = outside
    if sources is not None:
        proxy.block_sources = lambda: list(sources)
    if monkeypatch is not None:
        monkeypatch.setattr(services, "dns_proxy", proxy)
    return proxy


def ask(proxy: DNSProxy, address: str, domain: str, qtype: str = "A") -> DNSRecord:
    return DNSRecord.parse(proxy._process(DNSRecord.question(domain, qtype).pack(), address))


@contextmanager
def clock_at(now: datetime | None):
    """What every lookup takes for the household's time."""
    if now is None:
        yield
        return
    with (
        mock.patch("backend.dns.context.household_now", lambda *_: now),
        mock.patch("backend.api.protection_routes.household_now", lambda *_: now),
    ):
        yield


def check_matches_proxy(conn, device: int | None, domain: str, now: datetime | None = None, proxy=None) -> dict:
    """Ask GET /dns/check and the real filter the same question at the same moment, and fail
    when their answers differ. Returns what the check says, with its steps."""
    conn.commit()
    proxy = proxy or services.dns_proxy or real_proxy()
    address = "192.168.1.250"  # nobody's
    if device is not None:
        address = conn.execute("SELECT ip FROM devices WHERE id = ?", (device,)).fetchone()[0]
    with mock.patch.object(services, "dns_proxy", proxy), clock_at(now):
        said = check_domain(domain, device_id=device, trace=True)
        reply = ask(proxy, address, domain)
    assert is_own_block(reply) == said["blocked"], (domain, said)
    redirected = any(record.rtype == QTYPE.CNAME for record in reply.rr)
    assert redirected == (said["safe_version"] is not None), (domain, said)
    deciding = [step for step in said["steps"] if step["outcome"] == "decided"]
    assert len(deciding) <= 1 and (deciding or not said["blocked"]), said["steps"]
    return said
