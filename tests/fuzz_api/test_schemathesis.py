"""Schema-driven fuzzing of every operation in /openapi.json.

Select a mode with FUZZ_MODE:
  remote-none    non-loopback peer, no credentials   -> everything but public paths must be 401/403
  remote-wrong   non-loopback peer, bogus token
  remote-valid   non-loopback peer, token from the real pairing flow
  local-valid    loopback peer, valid token
  demo-local     loopback peer, HOMERADAR_DEMO_MODE=true, no token
Examples:  FUZZ_MODE=remote-none FUZZ_EXAMPLES=300 pytest tests/fuzz_api/test_schemathesis.py
Findings are checked for: 5xx, schema violations, stack-trace/path leakage, and
(auth modes) any non-public operation answering 2xx without a valid token.
"""
from __future__ import annotations

import logging
import os
import re
import warnings

import pytest

warnings.filterwarnings("ignore")

schemathesis = pytest.importorskip("schemathesis")
from hypothesis import HealthCheck, settings  # noqa: E402

from tests.fuzz_api.remote import REMOTE_ADDR, make_app  # noqa: E402

if "FUZZ_MODE" not in os.environ:
    pytest.skip("set FUZZ_MODE to run the schemathesis fuzzer (see README)", allow_module_level=True)
MODE = os.environ["FUZZ_MODE"]
EXAMPLES = int(os.environ.get("FUZZ_EXAMPLES", "100"))
PUBLIC = {("GET", "/status"), ("GET", "/health"), ("POST", "/pair/claim")}
LEAK = re.compile(r"Traceback|File \"/|/home/|/tmp/|\.py\", line|sqlite3\.|pairing_token", re.I)

# Only when this file really runs: reading it must not silence the log for all other tests.
logging.disable(logging.CRITICAL)

demo = MODE.startswith("demo")
app, factory = make_app(demo=demo)
local_peer = MODE.startswith(("local", "demo"))


CRASHES: list = []


class _PeerAddr:
    def __init__(self, inner, addr):
        self.inner, self.addr = inner, addr

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            scope["client"] = self.addr
        try:
            await self.inner(scope, receive, send)
        except Exception as exc:  # unhandled app exception == what uvicorn would log as a 500
            import traceback
            CRASHES.append((scope.get("method"), scope.get("path"), traceback.format_exc().splitlines()[-1]))


peer = ("127.0.0.1", 50000) if local_peer else REMOTE_ADDR
wrapped = _PeerAddr(app, peer)

from backend import pairing  # noqa: E402
with factory() as _c:
    TOKEN = pairing.get_or_create_token(_c)
HEADERS = {
    "remote-none": {}, "remote-wrong": {"X-HomeRadar-Token": "wrong-token-value"},
    "remote-valid": {"X-HomeRadar-Token": TOKEN}, "local-valid": {"X-HomeRadar-Token": TOKEN},
    "demo-local": {},
}[MODE]
authed = bool(HEADERS) and "wrong" not in MODE

schema = schemathesis.openapi.from_asgi("/openapi.json", wrapped)


FINDINGS: dict[tuple, dict] = {}


def _record(kind, case, resp, note=""):
    key = (kind, case.method.upper(), case.operation.path, resp.status_code)
    FINDINGS.setdefault(key, {"kind": kind, "method": case.method.upper(), "path": case.operation.path,
                              "status": resp.status_code, "note": note[:300], "curl": case.as_curl_command(headers=HEADERS) if hasattr(case, "as_curl_command") else ""})


@schema.parametrize()
@settings(max_examples=EXAMPLES, deadline=None, suppress_health_check=list(HealthCheck))
def test_operation(case):
    resp = case.call(headers=HEADERS)
    op = (case.method.upper(), case.operation.path)
    if resp.status_code >= 500:
        _record("5xx", case, resp, resp.text)
    if LEAK.search(resp.text):
        _record("leak", case, resp, resp.text)
    if not authed and not local_peer and op not in PUBLIC and resp.status_code < 400:
        _record("UNAUTH-SUCCESS", case, resp, resp.text)
    try:
        case.validate_response(resp)
    except Exception as exc:  # schema conformance is reported, not fatal
        _record("schema", case, resp, str(exc).splitlines()[0] if str(exc) else repr(exc))


@pytest.fixture(scope="session", autouse=True)
def _dump_findings():
    yield
    import json
    for method, path, err in CRASHES:
        FINDINGS.setdefault(("crash", method, path, err), {"kind": "5xx", "method": method, "path": path, "status": 500, "note": err, "curl": ""})
    out = os.environ.get("FUZZ_OUT", f"fuzz-findings-{MODE}.json")
    with open(out, "w") as fh:
        json.dump(sorted(FINDINGS.values(), key=lambda f: (f["kind"], f["path"])), fh, indent=1)
    serious = [f for f in FINDINGS.values() if f["kind"] in ("5xx", "UNAUTH-SUCCESS", "leak")]
    print(f"\n[{MODE}] {len(FINDINGS)} distinct findings ({len(serious)} serious) -> {out}")
    assert not serious, f"{len(serious)} serious findings, see {out}"
