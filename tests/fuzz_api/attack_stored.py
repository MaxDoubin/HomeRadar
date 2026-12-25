"""Stored-content checks: hostile device hostnames / household names / alert text must
never be served with an HTML content type, and the digest e-mail must not break.
Also: unauthenticated oversized body on the public /pair/claim endpoint."""

from __future__ import annotations
import sqlite3
import httpx
from tests.fuzz_api.server import instance

XSS = '"><img src=x onerror=alert(1)><script>alert(2)</script>'


def main():
    with instance() as i:
        tok = i.local_token()
        H = {"X-HomeRadar-Token": tok}
        c = httpx.Client(base_url=i.base, headers=H, timeout=60)
        db = sqlite3.connect(f"{i.tmp}/homeradar.db")
        from backend.db import models

        with models.get_conn(f"{i.tmp}/homeradar.db") as conn:
            did = models.upsert_device(
                conn, "AA:BB:CC:00:00:01", "192.168.1.9", XSS, XSS, device_type=XSS
            )
            models.create_alert(conn, did, "high", XSS, XSS)
        print(
            "setting household name:",
            c.patch("/settings", json={"household_name": XSS}).status_code,
        )
        for p in [
            "/devices",
            f"/devices/{did}",
            "/alerts",
            "/dashboard",
            "/settings",
            "/digest/preview",
            "/privacy/report",
            "/findings",
        ]:
            r = c.get(p)
            ct = r.headers.get("content-type", "")
            html = "html" in ct
            print(
                ("[VULN] " if html else "[ok]   ")
                + f"{p}: {r.status_code} {ct}  nosniff={r.headers.get('x-content-type-options')}"
            )
        # kiosk + static pages must not echo stored data
        for p in ["/kiosk/status-display.html", "/kiosk/"]:
            r = c.get(p)
            print(f"kiosk {p}: {r.status_code} contains-payload={XSS in r.text}")
        # digest with CR/LF in household name -> SMTP header injection / 500 ?
        print(
            "household name with CRLF:",
            c.patch(
                "/settings", json={"household_name": "Evil\r\nBcc: x@evil.example"}
            ).status_code,
        )
        r = c.get("/digest/preview")
        print("digest preview subject repr:", repr(r.json()["subject"]))
        r = c.post("/digest/send")
        print("digest/send (no SMTP):", r.status_code, r.text[:100])

        # memory: unauthenticated oversized body
        def rss():
            return (
                next(
                    int(line.split()[1])
                    for line in open(f"/proc/{i.proc.pid}/status")
                    if line.startswith("VmRSS")
                )
                / 1024
            )

        b0 = rss()
        r = httpx.post(
            i.base + "/pair/claim",
            content=b'{"code":"' + b"9" * (300 * 1024 * 1024) + b'"}',
            headers={"content-type": "application/json"},
            timeout=120,
        )
        print(
            f"300MB unauthenticated POST /pair/claim -> {r.status_code}; server RSS {b0:.0f}MB -> peak-ish {rss():.0f}MB"
        )
        print("tracebacks:", len(i.tracebacks()))
        for tb in i.tracebacks()[:3]:
            print(tb[-500:])


if __name__ == "__main__":
    main()
