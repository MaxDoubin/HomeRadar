"""Attacks that originate from a *loopback* peer (the appliance's own browser):
DNS rebinding Host headers, hostile Origins, CSRF-style content types, and
cross-site WebSocket. Run against a throw-away instance."""

from __future__ import annotations
import asyncio
import json
import sys
import httpx
from tests.fuzz_api.server import instance

HOSTILE = [
    "evil.example",
    "attacker.com:8000",
    "127.0.0.1.evil.example",
    "homeradar.local.evil.example",
]


def report(label, ok_is_bad, r):
    flag = "VULN" if ok_is_bad else "ok  "
    print(f"[{flag}] {label}: {r}")


def main():
    with instance() as i:
        b = i.base
        tok = i.local_token()
        auth = {"X-HomeRadar-Token": tok}
        # 1. DNS rebinding: attacker-controlled Host name resolving to 127.0.0.1
        for h in HOSTILE:
            r = httpx.get(b + "/pair/local-token", headers={"Host": h})
            report(
                f"rebind GET /pair/local-token Host={h}",
                r.status_code == 200,
                f"{r.status_code} {r.text[:60]}",
            )
            r = httpx.get(b + "/devices", headers={"Host": h})
            report(f"rebind GET /devices Host={h}", r.status_code == 200, r.status_code)
        # 2. Hostile Origin, no token, loopback peer
        for o in ["https://evil.example", "null", "http://evil.example"]:
            r = httpx.get(b + "/pair/local-token", headers={"Origin": o})
            report(
                f"hostile Origin={o} GET /pair/local-token",
                r.status_code == 200,
                f"{r.status_code} ACAO={r.headers.get('access-control-allow-origin')}",
            )
            r = httpx.get(b + "/dashboard", headers={"Origin": o})
            report(f"hostile Origin={o} GET /dashboard", r.status_code == 200, r.status_code)
        # 3. CSRF-able state change without token: simple requests (no preflight)
        for path, ct, body in [
            ("/pair/start", "text/plain", ""),
            ("/pair/start", "application/x-www-form-urlencoded", ""),
            ("/setup", "text/plain", '{"household_name":"x"}'),
            ("/scan", "text/plain", ""),
            ("/audit", "text/plain", ""),
            ("/settings", "text/plain", '{"household_name":"pwn"}'),
            ("/dns/cache/clear", "text/plain", ""),
            ("/blocklists/update", "text/plain", ""),
        ]:
            r = httpx.post(
                b + path,
                content=body,
                headers={"Content-Type": ct, "Origin": "https://evil.example"},
            )
            report(
                f"CSRF POST {path} ct={ct} no token, Origin=evil",
                r.status_code < 400,
                f"{r.status_code} {r.text[:70]}",
            )
        # 4. spoofed client-IP headers have no effect (should only matter for remote peers)
        for hdrs in [
            {"X-Forwarded-For": "8.8.8.8"},
            {"X-Real-IP": "8.8.8.8"},
            {"Forwarded": "for=8.8.8.8"},
        ]:
            r = httpx.get(b + "/pair/local-token", headers=hdrs)
            print(f"      spoof {hdrs} -> {r.status_code} (loopback peer still trusted)")
        # 5. WebSocket from cross-site page, no token
        import websockets

        async def ws(origin):
            try:
                async with websockets.connect(
                    b.replace("http", "ws") + "/ws", origin=origin, open_timeout=3
                ) as w:
                    m = await asyncio.wait_for(w.recv(), 3)
                    return "OPEN " + m[:80]
            except Exception as e:
                return "closed " + repr(e)[:80]

        for o in ["https://evil.example", None]:
            res = asyncio.run(ws(o))
            report(f"WS /ws Origin={o} no token", res.startswith("OPEN"), res)
        print("tracebacks in log:", len(i.tracebacks()))


if __name__ == "__main__":
    main()
