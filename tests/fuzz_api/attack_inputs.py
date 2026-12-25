"""Backups traversal, oversized / deeply nested JSON, slow requests, header abuse,
stored-XSS payload round-trips. Needs a valid token (loopback instance)."""

from __future__ import annotations
import json
import socket
import time
import httpx
from tests.fuzz_api.server import instance


def main():
    with instance() as i:
        b = i.base
        tok = i.local_token()
        H = {"X-HomeRadar-Token": tok}
        i.__dict__["_c"] = httpx.Client(base_url=b, headers=H, timeout=30)
        c = i._c
        print("backup create", c.post("/backups").status_code)
        name = c.get("/backups").json()["backups"][0]["name"]
        print("legit download", c.get(f"/backups/{name}").status_code)
        for n in [
            "..%2f..%2fhomeradar.db",
            "%2e%2e/%2e%2e/etc/passwd",
            "....//....//etc/passwd",
            name + "%00",
            name + "/",
            "../" + name,
            "%5c..%5c..%5cetc%5cpasswd",
            name.upper(),
            "x" * 5000,
            "..;/" + name,
            "%2Fetc%2Fpasswd",
            "‥/" + name,
        ]:
            r = c.get("/backups/" + n)
            body = r.text[:60]
            bad = r.status_code == 200
            print(
                ("[VULN] " if bad else "[ok]   ") + f"/backups/{n[:40]} -> {r.status_code} {body!r}"
            )
        # symlink inside backup dir
        # nested JSON / huge
        deep = "[" * 100000 + "]" * 100000
        for path, method in [
            ("/settings", "PATCH"),
            ("/devices/1/policy", "PUT"),
            ("/pair/claim", "POST"),
            ("/traffic/observe", "POST"),
        ]:
            r = c.request(method, path, content=deep, headers={"Content-Type": "application/json"})
            print(f"deep-nested {method} {path}: {r.status_code}")
            r = c.request(
                method,
                path,
                content=b'{"a":"' + b"A" * 20_000_000 + b'"}',
                headers={"Content-Type": "application/json"},
            )
            print(f"20MB body {method} {path}: {r.status_code}")
        r = c.patch(
            "/settings",
            json={"custom_dns_records": json.dumps({"k%d" % n: "1.1.1.1" for n in range(200000)})},
        )
        print("200k custom dns records:", r.status_code, len(r.text))
        r = c.patch("/settings", json={"custom_dns_records": "{" * 50000})
        print("deep custom_dns_records:", r.status_code)
        # slowloris: open many sockets, send partial headers
        socks = []
        t = time.time()
        for _ in range(300):
            s = socket.create_connection(("127.0.0.1", i.port))
            s.send(b"GET /status HTTP/1.1\r\nHost: x\r\nX-a: ")
            socks.append(s)
        time.sleep(1)
        t0 = time.time()
        r = httpx.get(b + "/status", timeout=10)
        print(f"300 slow conns open; /status still {r.status_code} in {time.time() - t0:.2f}s")
        for s in socks:
            s.close()
        print("tracebacks:", len(i.tracebacks()))
        for tb in i.tracebacks()[:5]:
            print(tb[-600:])


if __name__ == "__main__":
    main()
