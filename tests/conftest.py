"""Shared pytest fixtures for the HomeRadar backend test suite.

Several backend functions bind configuration paths as default argument values at
import time. Tests therefore patch the names where they are used, not only the
central config module, and keep every database, backup, and blocklist operation
inside a temporary directory.
"""
from __future__ import annotations

import functools

import pytest

from backend import db as db_mod
from backend.db import models as models_mod


def _api_modules():
    """Every ``backend.api`` submodule, imported.

    The API is split into one route module per area, each importing names such
    as ``get_conn`` itself, so fixtures patch a name in every API module that
    has it instead of keeping a list each new route module must be added to.
    """
    import importlib
    import pkgutil

    import backend.api

    return [
        importlib.import_module(f"backend.api.{info.name}")
        for info in pkgutil.iter_modules(backend.api.__path__)
    ]


def _patch_api_modules(monkeypatch, name, value):
    """Patch ``name`` in each ``backend.api`` module that looks it up at call time."""
    for module in _api_modules():
        if hasattr(module, name):
            monkeypatch.setattr(module, name, value)


@pytest.fixture(autouse=True)
def _no_mdns_advertisement(monkeypatch):
    """Never announce a real mDNS service from the test suite."""
    from backend import config

    monkeypatch.setattr(config, "MDNS_ADVERTISE", False)


@pytest.fixture(autouse=True)
def _nothing_known_about_this_mac():
    """What one test's made-up Mac allowed is forgotten before the next one."""
    from backend.monitor import lan_access

    lan_access.forget()
    yield
    lan_access.forget()


@pytest.fixture(autouse=True)
def _address_check_ignores_this_machine(monkeypatch):
    """The address check never looks at the machine running the tests: no `ip`, no Docker
    marker, no resolver files. It then uses ``protection.lan_ipv4()``, which tests replace."""
    from backend.monitor import address_guard

    monkeypatch.setattr(address_guard, "_ip_json", lambda *args: None)
    monkeypatch.setattr(address_guard, "_in_container", lambda: False)
    monkeypatch.setattr(address_guard, "_RESOLVER_FILES", ())
    address_guard.forget_reading()
    yield
    address_guard.forget_reading()


_REAL_DB = None


@pytest.fixture(autouse=True)
def _never_touch_real_database(monkeypatch):
    """Fail loudly if a test opens the appliance's real data/homeradar.db."""
    import sqlite3
    from pathlib import Path

    from backend import config

    global _REAL_DB
    if _REAL_DB is None:
        _REAL_DB = Path(config.DB_PATH).resolve()
    real_connect = sqlite3.connect

    def guarded(database, *args, **kwargs):
        try:
            if not str(database).startswith("file:") and Path(database).resolve() == _REAL_DB:
                raise AssertionError(f"test opened the real database {_REAL_DB}")
        except (TypeError, OSError):
            pass
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", guarded)


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "homeradar-test.db")
    db_mod.init_db(path)  # production init: schema + WAL
    return path


@pytest.fixture
def patched_db(monkeypatch, db_path):
    """Point every module's get_conn at a throwaway temp-file database."""
    # Production get_conn: busy_timeout, foreign_keys, rollback on error.
    conn_factory = functools.partial(db_mod.get_conn, db_path)
    _patch_api_modules(monkeypatch, "get_conn", conn_factory)
    monkeypatch.setattr(db_mod, "get_conn", conn_factory)  # `from backend.db import get_conn` at call time
    for target in [
        "backend.pairing.get_conn",
        "backend.security.get_conn",
        "backend.dns.proxy.get_conn",
        "backend.monitor.traffic_analyzer.get_conn",
        "backend.main.get_conn",
        "backend.dns.allowlist.get_conn",
    ]:
        monkeypatch.setattr(target, conn_factory, raising=False)
    from backend import config

    # main.lifespan calls init_db() whose default path was bound at import time.
    monkeypatch.setattr("backend.main.init_db", functools.partial(db_mod.init_db, db_path), raising=False)
    monkeypatch.setattr(config, "DB_PATH", db_path)
    from backend.dns import allowlist

    allowlist.invalidate()
    return db_path


@pytest.fixture
def patched_backups(monkeypatch, tmp_path, db_path):
    """Redirect backup helpers and their imported aliases to temporary paths."""
    from backend import maintenance

    backups_dir = tmp_path / "backups"
    for name in ("list_backups", "backup_path", "prune_backups"):
        original = getattr(maintenance, name)
        patched = functools.partial(original, backup_dir=backups_dir)
        monkeypatch.setattr(maintenance, name, patched)
        _patch_api_modules(monkeypatch, name, patched)
    patched_create = functools.partial(
        maintenance.create_backup, source_path=db_path, backup_dir=backups_dir
    )
    monkeypatch.setattr(maintenance, "create_backup", patched_create)
    _patch_api_modules(monkeypatch, "create_backup", patched_create)
    return backups_dir


@pytest.fixture
def patched_blocklists(monkeypatch, tmp_path):
    """Replace the process-wide blocklist singleton with a temporary one."""
    from backend.dns.blocklists import BlocklistManager

    fresh = BlocklistManager(tmp_path / "blocklist.txt")
    _patch_api_modules(monkeypatch, "blocklists", fresh)
    monkeypatch.setattr("backend.services.blocklists", fresh, raising=False)
    return fresh


@pytest.fixture
def app(patched_db):
    """A test app with the real API, WebSocket, and security middleware."""
    from fastapi import FastAPI

    from backend.api.routes import router as api_router
    from backend.api.websocket import router as websocket_router
    from backend.security import ApplianceSecurityMiddleware

    test_app = FastAPI()
    test_app.include_router(api_router)
    test_app.include_router(websocket_router)
    test_app.add_middleware(ApplianceSecurityMiddleware)
    return test_app


@pytest.fixture
def client(app):
    from fastapi.testclient import TestClient

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_token(patched_db):
    """A valid pairing token, minted directly against the patched test DB."""
    from backend import pairing

    with models_mod.get_conn(patched_db) as conn:
        return pairing.get_or_create_token(conn)


@pytest.fixture
def auth_headers(auth_token):
    return {"X-HomeRadar-Token": auth_token}


class FakeSocket:
    """A minimal stand-in for socket.socket used by discovery tests."""

    def __init__(self, connect_ex_results=None, recv_queue=None, sendto_raises=None):
        self.connect_ex_results = connect_ex_results or {}
        self.recv_queue = list(recv_queue or [])
        self.sendto_raises = sendto_raises
        self.sent = []
        self.closed = False
        self.timeout = None

    def settimeout(self, value):
        self.timeout = value

    def connect_ex(self, address):
        return self.connect_ex_results.get(tuple(address), 111)

    def sendto(self, data, address):
        if self.sendto_raises:
            raise self.sendto_raises
        self.sent.append((data, address))
        return len(data)

    def recvfrom(self, bufsize):
        import socket as socket_mod

        if not self.recv_queue:
            raise socket_mod.timeout()
        return self.recv_queue.pop(0)

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@pytest.fixture
def fake_socket_factory():
    return FakeSocket


def fake_subprocess_run(returncode=0, stdout="", stderr=""):
    """Build a callable usable as a subprocess.run monkeypatch target."""
    import subprocess

    def _run(*args, **kwargs):
        return subprocess.CompletedProcess(args, returncode, stdout=stdout, stderr=stderr)

    return _run


@pytest.fixture
def make_subprocess_run():
    return fake_subprocess_run


@pytest.fixture
def smtp_mock():
    """A context-manager-compatible smtplib.SMTP mock."""
    from unittest.mock import MagicMock

    instance = MagicMock()
    instance.__enter__.return_value = instance
    instance.__exit__.return_value = False
    factory = MagicMock(return_value=instance)
    return factory, instance


@pytest.fixture(autouse=True)
def _synchronous_dns_proxy(monkeypatch):
    """Keep DNS tests deterministic: policy is re-read on every lookup and the
    (normally asynchronous) traffic log is flushed before ``_process`` returns.
    Tests of the real behaviour set ``proxy.async_logs = True`` and a snapshot TTL."""
    from backend import config
    from backend.dns import proxy as proxy_mod

    monkeypatch.setattr(config, "DNS_SNAPSHOT_TTL_SECONDS", 0.0)
    original = proxy_mod.DNSProxy._process

    def _process(self, payload, client_ip):
        response = original(self, payload, client_ip)
        if not getattr(self, "async_logs", False):
            self.flush_logs()
        return response

    monkeypatch.setattr(proxy_mod.DNSProxy, "_process", _process)


@pytest.fixture(autouse=True)
def _stop_dns_proxies_after_test(monkeypatch):
    """Shut down the worker pools of every DNSProxy a test creates.

    Each proxy starts a few dozen worker threads that poll their queues. Tests build
    proxies freely and rarely stop them, so without this the suite ends up with over a
    thousand idle threads waking twice a second, which slows the timing-sensitive DNS
    server tests enough to fail them. Logs are not flushed here: the test's database
    patch may already be gone.
    """
    from backend.dns import proxy as proxy_mod

    created = []
    original_init = proxy_mod.DNSProxy.__init__

    def tracking_init(self, *args, **kwargs):
        created.append(self)
        original_init(self, *args, **kwargs)

    monkeypatch.setattr(proxy_mod.DNSProxy, "__init__", tracking_init)
    yield
    for proxy in created:
        stop = getattr(proxy, "_stop", None)
        if stop is None:  # the constructor failed before the pools existed
            continue
        stop.set()
        for name in ("_socket", "_tcp_socket"):
            sock = getattr(proxy, name, None)
            if sock is not None and hasattr(sock, "close"):
                try:
                    sock.close()
                except OSError:
                    pass
        for name in ("_pool", "_upstream_pool", "_tcp_pool"):
            pool = getattr(proxy, name, None)
            if pool is not None:
                pool.shutdown()
