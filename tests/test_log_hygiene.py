"""The log is read by others than the family: whoever helps, whoever finds the memory card.
So no website is ever named in it, whatever happens to a lookup."""
from __future__ import annotations

import logging
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
import uvicorn

from backend import services
from backend.db import models
from backend.dns import context, proxy as proxy_module
from tests.helpers_features import ask, make_home, new_app, real_proxy

PLANTED = ("planted-one.example", "planted-two.example", "planted-three.example", "planted-four.example")
ACCESS = "127.0.0.1:5000 - \"GET %s HTTP/1.1\" 200"


@pytest.fixture
def home(patched_db):
    with models.get_conn(patched_db) as conn:
        found = make_home(conn)
    return found


@contextmanager
def started(app):
    """The program as it runs in a home: a real server that writes its list of requests."""
    from backend.security import install_access_log_redaction

    install_access_log_redaction()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None, lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    until = time.monotonic() + 10
    while not server.started and time.monotonic() < until:
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(5)


def test_checking_allowing_and_blocking_names_no_website(
        patched_db, patched_blocklists, home, monkeypatch, caplog, auth_headers):
    caplog.set_level(logging.DEBUG)
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):  # a server of an earlier test may have changed them
        monkeypatch.setattr(logging.getLogger(name), "propagate", True)
        monkeypatch.setattr(logging.getLogger(name), "disabled", False)
    monkeypatch.setattr("backend.services.blocklists", patched_blocklists)
    proxy = real_proxy(monkeypatch)
    phone, address = home.devices["phone"], home.addresses["phone"]
    one, two, three, four = PLANTED
    with started(new_app()) as address_of_app, httpx.Client(base_url=address_of_app, headers=auth_headers) as client:
        for path in (f"/dns/check?domain={one}&trace=1", f"/dns/check?domain={one}&device_id={phone}&at=22:00"):
            assert client.get(path).status_code == 200
        assert client.post("/dns/allow", json={"domain": one}).status_code == 201
        assert client.post("/dns/allow", json={"domain": two, "scope": "device", "device_id": phone, "minutes": 5}
                           ).status_code == 201
        policy = client.get(f"/devices/{phone}/policy").json()
        policy["blocked_domains"] = [three]
        assert client.put(f"/devices/{phone}/policy", json=policy).status_code == 200
        for name in PLANTED:
            ask(proxy, address, name)
        assert client.delete(f"/dns/allow/{one}").status_code == 200
        assert client.delete(f"/dns/allow/{two}?scope=device&device_id={phone}").status_code == 200
        assert client.delete(f"/dns/allow/{four}?scope=household").status_code == 404

    # What goes wrong is told too, and even then not about which website.
    def refuse(payload):
        raise OSError(f"no way to {four}")

    monkeypatch.setattr(proxy, "_forward", refuse)
    ask(proxy, address, f"fresh.{four}")

    def broken(ctx):
        raise RuntimeError(f"a mistake about {ctx.domain}")

    monkeypatch.setattr(context, "decide", broken)
    monkeypatch.setattr(proxy_module, "decide", broken)
    ask(proxy, address, f"other.{four}")
    assert proxy_module.alias_decision(
        proxy_module.QueryContext(domain=one), proxy_module.Decision(), (four,)) is None
    with models.get_conn(patched_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM traffic_logs WHERE domain LIKE '%planted%'").fetchone()[0] > 3

    said = "\n".join(logging.Formatter().format(record) for record in caplog.records if record.name != "httpx")
    assert said.count("/dns/allow/[redacted]") == 3, "the server itself wrote its list of requests"
    assert "one website allowed" in said and "decision failed" in said and "redirect failed" in said
    assert "planted" not in said


def test_a_request_that_fails_names_no_website_either(patched_db, home, monkeypatch, caplog, auth_headers):
    """Through the whole program with all its layers, as it runs in a home."""
    from backend import main
    from backend.dns import allowlist

    caplog.set_level(logging.DEBUG)
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        monkeypatch.setattr(logging.getLogger(name), "propagate", True)
        monkeypatch.setattr(logging.getLogger(name), "disabled", False)

    def busy(domain, *_args, **_more):
        try:
            raise OSError(f"cannot open {domain}")
        except OSError as error:
            raise RuntimeError(f"no answer about {domain}") from error

    monkeypatch.setattr(allowlist, "remove", busy)
    monkeypatch.setattr(allowlist, "add", busy)
    one, two, *_ = PLANTED
    with started(main.app) as address, httpx.Client(
        base_url=address, headers={**auth_headers, "Connection": "close"},
    ) as client:
        assert client.delete(f"/dns/allow/{one}").status_code == 500
        assert client.post("/dns/allow", json={"domain": two}).status_code == 500
        assert client.get(f"/{one}/nothing/here").status_code in (200, 404)
    said = "\n".join(logging.Formatter().format(record) for record in caplog.records if record.name != "httpx")
    assert "Unhandled error on DELETE /dns/allow/{domain}" in said and "Unhandled error on POST /dns/allow" in said
    assert "in busy" in said and "RuntimeError" in said and "OSError" in said, "whoever mends it sees where"
    assert "planted" not in said.replace(f"GET /{one}/nothing/here", ""), said


@pytest.mark.parametrize("path", [
    "/dns/check?domain=planted.example&trace=1", "/dns/allow/planted.example?scope=household", "/dns/allow/planted.example",
    "/x?host=planted.example", "/me/connection?probe=planted", "/pair?code=planted", "/ws?token=planted",
])
def test_the_list_of_requests_leaves_the_name_out(path, caplog):
    from backend.security import install_access_log_redaction

    install_access_log_redaction()
    log = logging.getLogger("uvicorn.access")
    log.addHandler(caplog.handler)
    try:
        with caplog.at_level(logging.INFO, "uvicorn.access"):
            log.info(ACCESS, path)
    finally:
        log.removeHandler(caplog.handler)
    assert "[redacted]" in caplog.text and "planted" not in caplog.text


# Lines of the log that may carry a name written by the program itself, never one looked up.
_NAMES = re.compile(r"logger\.\w+\((?:[^()]|\([^()]*\))*?\b(?:domain|clean|website|query\.domain|target)\b\s*[,)]")


def test_no_line_of_the_program_logs_a_looked_up_name():
    """The next line of this kind is noticed before a family's log has it."""
    found = []
    for path in sorted((Path(services.__file__).parent).rglob("*.py")):
        for call in _NAMES.finditer(path.read_text(encoding="utf-8")):
            found.append(f"{path.name}: {call.group(0)[:90]}")
    assert not found
