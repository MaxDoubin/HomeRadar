"""Path/method/encoding tricks that might slip past ApplianceSecurityMiddleware
from a remote (non-loopback) client with no token. Prints any 2xx/5xx."""

from __future__ import annotations
import logging
import warnings

from tests.fuzz_api.remote import client, make_app

logging.disable(logging.CRITICAL)
warnings.filterwarnings("ignore")

SENSITIVE = [
    "/devices",
    "/dashboard",
    "/settings",
    "/backups",
    "/digest/preview",
    "/alerts",
    "/pair/local-token",
    "/pair/regenerate",
]
VARIANTS = [
    "{p}/",
    "/{p}",
    "{p}//",
    "{p}/.",
    "{p}%2f",
    "{p}%00",
    "{p};a=b",
    "{p}?x=1#",
    "/./{p}",
    "/status/../{p}",
    "/health/%2e%2e{p}",
    "{p}%20",
    " {p}",
    "/%2e{p}",
    "/%64evices",
    "{p}/%2e%2e/{p}",
    "/status%2f..{p}",
    "/pair/claim/..{p}",
    "/openapi.json/..{p}",
    "//{p}",
    "/\\{p}",
    "{p}\\",
    "/Devices",
    "/DEVICES",
    "/devices%E3%80%82",
    "/devices",
]


def main():
    app, _ = make_app()
    c = client(app)
    hits = []
    for base in SENSITIVE:
        for v in VARIANTS:
            p = (
                v.format(p=base.lstrip("/"))
                if "{p}" in v and v.startswith("/") and not v.startswith("//")
                else v.format(p=base)
            )
            for m in ("GET", "HEAD", "POST", "PATCH", "PUT", "DELETE", "TRACE", "FOO"):
                try:
                    r = c.request(
                        m,
                        p,
                        content=b"{}",
                        headers={"content-type": "application/json"},
                        follow_redirects=True,
                    )
                except Exception as e:
                    hits.append((m, p, "EXC", repr(e)[:80]))
                    continue
                if r.status_code < 400 or r.status_code >= 500:
                    hits.append((m, p, r.status_code, r.text[:60]))
    for h in sorted(set(hits)):
        print(h)
    print("done", len(hits))


if __name__ == "__main__":
    main()
