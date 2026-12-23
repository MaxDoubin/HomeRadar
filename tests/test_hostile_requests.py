"""Requests built to crash the server, fill its log or read more than they should."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.db import models
from backend.main import app as real_app
from backend.security import _RedactTokenFilter

ROOT = Path(__file__).resolve().parent.parent
BIG = 2**63  # one past what the database can store


@pytest.fixture
def local(app, patched_db):
    """The real app, not started: no scans, no DNS, only the routes and the middleware."""
    return TestClient(real_app, raise_server_exceptions=False)


# ---- numbers and dates out of range -------------------------------------------------------

def _resolve(schema, spec):
    while "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
    return schema


def _variants(schema, spec):
    schema = _resolve(schema, spec)
    for part in schema.get("anyOf", [schema]):
        yield _resolve(part, spec)


def _huge(schema, spec):
    """A value with the oversized number in it, or None when no number fits here."""
    for part in _variants(schema, spec):
        if part.get("type") == "integer":
            return BIG
        if part.get("type") == "array" and _huge(part["items"], spec) is not None:
            return [BIG]
    return None


def _filler(schema, spec):
    part = next(_variants(schema, spec))
    if "enum" in part:
        return part["enum"][0]
    return {"string": "example.com", "boolean": True, "array": [], "object": {}}.get(part.get("type"), 1)


def _requests_with_a_number():
    spec = real_app.openapi()
    for path, methods in spec["paths"].items():
        for method, operation in methods.items():
            params = [_resolve(p, spec) for p in operation.get("parameters", [])]
            values = {p["name"]: _huge(p["schema"], spec) for p in params}
            url = re.sub(r"\{(\w+)\}", lambda m, values=values: str(values.get(m[1]) or "example.com"), path)
            for p in params:
                if values[p["name"]] is not None:
                    query = {p["name"]: BIG} if p["in"] == "query" else {}
                    query |= {q["name"]: "device" for q in params if q["name"] == "scope"}
                    query |= {q["name"]: "example.com" for q in params if q["name"] == "domain" and q["in"] == "query"}
                    yield pytest.param(method, url, query, None, id=f"{method} {path} {p['name']}")
            body = operation.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
            fields = next(_variants(body, spec)).get("properties", {}) if body else {}
            # A huge id in the address would be refused before the body is looked at.
            url = re.sub(
                r"\{(\w+)\}", lambda m, values=values: "1" if values.get(m[1]) else "example.com", path)
            for name, schema in fields.items():
                huge = _huge(schema, spec)
                if huge is not None:
                    payload = {k: _filler(v, spec) for k, v in fields.items()} | {name: huge}
                    if "scope" in payload:
                        payload["scope"] = "household"
                    yield pytest.param(method, url, {}, payload, id=f"{method} {path} body {name}")


def _new_person(local, auth_headers):
    return local.post("/people", json={"name": "Emma"}, headers=auth_headers).json()["id"]


@pytest.mark.parametrize("method, url, query, body", _requests_with_a_number())
def test_no_number_is_too_big_for_any_route(local, db_path, auth_headers, method, url, query, body):
    with models.get_conn(db_path) as conn:
        assert models.upsert_device(conn, "AA:BB:CC:DD:EE:01", "192.168.1.20", None, None) == 1
    assert _new_person(local, auth_headers) == 1
    answer = local.request(method, url, params=query, json=body, headers=auth_headers)
    assert answer.status_code < 500
    if body is not None:
        # Refused because of this number, and not because of something else in the request.
        field = next(name for name, value in body.items() if value in (BIG, [BIG]))
        assert answer.status_code in (400, 422) and field.removesuffix("s") in answer.text


@pytest.mark.parametrize("number", [BIG, -BIG - 1, 0])
@pytest.mark.parametrize("method", ["put", "post"])
def test_a_person_cannot_get_a_device_number_out_of_range(local, auth_headers, method, number):
    person = _new_person(local, auth_headers)
    answer = local.request(
        method, f"/people/{person}/devices", json={"device_ids": [number]}, headers=auth_headers)
    assert answer.status_code == 422


@pytest.mark.parametrize("when", ["0001-01-01T00:00:00+23:00", "9999-12-31T23:59:59-23:00", "x" * 5000])
@pytest.mark.parametrize("field", ["since", "until"])
def test_a_date_at_the_edge_of_the_calendar_is_a_plain_refusal(local, auth_headers, field, when):
    answer = local.get("/timeline", params={field: when}, headers=auth_headers)
    assert answer.status_code == 422 and len(answer.content) < 1000


# ---- bodies that cannot be repeated back --------------------------------------------------

@pytest.mark.parametrize("body", [
    b'{"code": NaN}', b'{"code": 1e999}', b'{"code": ["\\ud800"]}', b'{"code": {"a": "\\udfff"}}',
    b'{"\\ud800": 1}', b'{"code": [' + b'"A",' * 50_000 + b'1]}',
])
def test_a_refused_body_is_never_sent_back(local, body):
    """Echoing it crashed on values JSON cannot carry, and gave strangers a big log line."""
    answer = local.post("/pair/claim", content=body, headers={"Content-Type": "application/json"})
    assert answer.status_code == 422
    assert len(answer.content) < 2000
    assert answer.json()["error"]["code"] == "validation_error"
    assert all(set(e) == {"type", "loc", "msg"} for e in answer.json()["detail"])


def test_a_refused_password_is_not_in_the_answer(local, auth_headers):
    answer = local.put("/settings/email", json={"password": ["wrong-password"]}, headers=auth_headers)
    assert answer.status_code == 422 and "wrong-password" not in answer.text


def test_a_very_long_address_is_cut_in_the_access_log():
    path = "/ws?token=wrong-token&x=" + "A" * 60_000
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("192.0.2.4:1", "GET", path, "1.1", 404), None,
    )
    assert _RedactTokenFilter().filter(record)
    line = record.getMessage()
    assert len(line) < 500 and "[cut]" in line and "wrong-token" not in line and line.endswith("404")


# ---- how the shipped installs start the server --------------------------------------------

def test_shipped_installs_use_the_entry_point_that_ignores_forwarded_headers():
    """The web server's own command line trusts X-Forwarded-For from this machine."""
    docker = (ROOT / "docker/Dockerfile").read_text()
    unit = (ROOT / "deploy/homeradar.service").read_text()
    command = next(line for line in docker.splitlines() if line.startswith("CMD ["))
    start = next(line for line in unit.splitlines() if line.startswith("ExecStart="))
    assert "backend.main" in command and "backend.main" in start
    assert "uvicorn" not in command and "uvicorn" not in start
    assert "HOMERADAR_API_HOST=0.0.0.0" in command and "HOMERADAR_API_HOST=0.0.0.0" in unit


def test_container_logs_are_capped():
    compose = (ROOT / "docker/docker-compose.yml").read_text()
    assert "max-size: 10m" in compose and 'max-file: "3"' in compose
    for name in ("README.md", "docs/INSTALL.md"):
        text = (ROOT / name).read_text()
        assert text.count("--restart unless-stopped") == text.count("--log-opt max-size=10m") > 0
