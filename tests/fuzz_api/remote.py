"""In-process app with a *non-loopback* client address.

A real socket on this machine always shows up as 127.0.0.1, which Home Radar
treats as the appliance itself. To exercise the "another device on the Wi-Fi"
code path we run the ASGI app in-process and set the ASGI ``client`` tuple to a
LAN address, exactly what uvicorn would report for a remote peer.
"""

from __future__ import annotations

import functools
import os
import tempfile

from starlette.testclient import TestClient

REMOTE_ADDR = ("192.168.1.50", 50000)


def make_app(demo: bool = False):
    tmp = tempfile.mkdtemp(prefix="hrfuzz-remote-")
    os.environ["HOMERADAR_DATA_DIR"] = tmp
    os.environ["HOMERADAR_MDNS_ADVERTISE"] = "false"
    os.environ["HOMERADAR_ARP_SCAN_INTERVAL"] = "86400"
    os.environ["HOMERADAR_DEMO_MODE"] = "true" if demo else "false"
    os.environ["HOMERADAR_BACKUP_DIR"] = os.path.join(tmp, "backups")
    from backend import config
    from backend.db import models

    db = os.path.join(tmp, "r.db")
    config.DB_PATH = db
    config.DEMO_MODE_ENABLED = demo
    config.BACKUP_DIR = __import__("pathlib").Path(tmp) / "backups"
    config.DATA_DIR = __import__("pathlib").Path(tmp)
    config.BLOCKLIST_PATH = config.DATA_DIR / "blocklist.txt"
    models.init_db(db)
    factory = functools.partial(models.get_conn, db)
    import importlib
    import pkgutil
    import backend.api

    for info in pkgutil.iter_modules(backend.api.__path__):
        m = importlib.import_module(f"backend.api.{info.name}")
        if hasattr(m, "get_conn"):
            m.get_conn = factory
    for target in ["backend.pairing", "backend.security", "backend.main", "backend.api.websocket"]:
        m = importlib.import_module(target)
        if hasattr(m, "get_conn"):
            m.get_conn = factory
    from backend.main import app

    return app, factory


def client(app, addr=REMOTE_ADDR, **kw) -> TestClient:
    return TestClient(app, client=addr, raise_server_exceptions=False, **kw)
