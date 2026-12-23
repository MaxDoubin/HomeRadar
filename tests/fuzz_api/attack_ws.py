"""WebSocket /ws: cross-site, no auth, oversized frames, connection floods, revoked token."""

from __future__ import annotations
import asyncio
import time
import resource
import websockets
from tests.fuzz_api.server import instance
import httpx


def rss_mb(pid):
    for line in open(f"/proc/{pid}/status"):
        if line.startswith("VmRSS"):
            return int(line.split()[1]) / 1024


async def main_async(i):
    ws = i.base.replace("http", "ws") + "/ws"
    tok = i.local_token()
    # bad token from loopback must be refused
    for q in ["?token=bad", ""]:
        try:
            async with websockets.connect(ws + q, open_timeout=3) as w:
                print(
                    f"ws{q or ' (no token)'}: OPEN (loopback, no/valid creds)"
                    if q == ""
                    else f"[VULN] ws{q}: bad token accepted"
                )
        except Exception as e:
            print(f"ws{q}: refused {type(e).__name__}")
    # oversized frame (client -> server); server ignores text but must read it
    async with websockets.connect(ws, max_size=None, open_timeout=3) as w:
        await w.recv()
        before = rss_mb(i.proc.pid)
        try:
            await w.send("A" * (200 * 1024 * 1024))
            await asyncio.sleep(2)
            print(
                f"200MB frame sent; server RSS {before:.0f}MB -> {rss_mb(i.proc.pid):.0f}MB; still alive={i.proc.poll() is None}"
            )
        except Exception as e:
            print("200MB frame:", type(e).__name__, e)
    # connection flood: every connection spawns a loop that queries the DB every 3s
    conns = []
    t = time.time()
    ok = 0
    try:
        for n in range(900):
            try:
                conns.append(await websockets.connect(ws, open_timeout=5))
                ok += 1
            except Exception as e:
                print("flood stopped at", n, type(e).__name__)
                break
    finally:
        pass
    await asyncio.sleep(3)
    t0 = time.time()
    async with httpx.AsyncClient() as c:
        r = await c.get(i.base + "/status", timeout=30)
    print(
        f"{ok} unauthenticated WS connections open; /status -> {r.status_code} in {time.time() - t0:.2f}s; RSS={rss_mb(i.proc.pid):.0f}MB"
    )
    for c in conns:
        await c.close()
    # token revocation closes socket within ~3s
    async with websockets.connect(ws + f"?token={tok}", open_timeout=3) as w:
        await w.recv()
        httpx.post(i.base + "/pair/regenerate", headers={"X-HomeRadar-Token": tok})
        try:
            for _ in range(5):
                await asyncio.wait_for(w.recv(), 5)
            print("[VULN] socket still streaming after token regenerate")
        except Exception as e:
            print("revoked token: socket closed", type(e).__name__)


def main():
    with instance() as i:
        h = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        resource.setrlimit(resource.RLIMIT_NOFILE, (h, h))
        asyncio.run(main_async(i))
        print("tracebacks:", len(i.tracebacks()))


if __name__ == "__main__":
    main()
