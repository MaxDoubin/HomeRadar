from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from dnslib import A, DNSRecord, QTYPE, RCODE, RR

from backend import config, protection, services
from backend.db import models
from backend.dns import categories
from backend.dns.blocklists import BlocklistManager
from backend.dns.decision import Decision
from backend.dns.proxy import _blocked_reply


def _iso(minutes_ago):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(protection, "lan_ipv4", lambda: "192.168.1.50")
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    monkeypatch.setattr(config, "DNS_PORT", 53)
    monkeypatch.setattr(services, "dns_proxy", type("P", (), {"failure": None})())


def _device(db_path, mac, *, first_seen=300, last_seen=1, queried=None, hostname=None):
    with models.get_conn(db_path) as conn:
        did = models.upsert_device(conn, mac, "192.168.1." + mac[-2:], hostname or mac, "V")
        conn.execute("UPDATE devices SET first_seen=?, last_seen=? WHERE id=?",
                     (_iso(first_seen), _iso(last_seen), did))
        if queried is not None:
            conn.execute(
                "INSERT INTO traffic_logs (device_id, domain, created_at) VALUES (?, 'a.com', ?)",
                (did, _iso(queried)),
            )
    return did


def test_coverage_states(client, db_path, patched_db):
    covered = _device(db_path, "AA:00:00:00:00:01", queried=5)
    stale = _device(db_path, "AA:00:00:00:00:02", queried=120)
    new = _device(db_path, "AA:00:00:00:00:03", first_seen=2)
    offline = _device(db_path, "AA:00:00:00:00:04", last_seen=200)
    resp = client.get("/protection/status")
    assert resp.status_code == 200
    body = resp.json()
    by_id = {d["device_id"]: d for d in body["devices"]}
    assert by_id[covered]["coverage"] == "covered"
    assert by_id[covered]["last_query_at"]
    assert by_id[stale]["coverage"] == "not_covered"
    assert by_id[new]["coverage"] == "unknown"
    assert by_id[offline]["coverage"] == "unknown"
    assert body["protected_devices"] == 1 and body["total_devices"] == 4
    assert body["level"] == "partial"
    assert body["lan_ip"] == "192.168.1.50"
    assert body["dns"]["listening"] is True and body["dns"]["answering"] is True


def test_all_covered_is_protected(client, db_path, patched_db):
    _device(db_path, "AA:00:00:00:00:01", queried=5)
    body = client.get("/protection/status").json()
    assert body["level"] == "protected"
    assert "protected" in body["headline"].lower()


def test_none_covered_unprotected(client, db_path, patched_db):
    _device(db_path, "AA:00:00:00:00:01")
    assert client.get("/protection/status").json()["level"] == "unprotected"


def test_off_is_never_protected(client, db_path, patched_db, monkeypatch):
    _device(db_path, "AA:00:00:00:00:01", queried=1)
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    body = client.get("/protection/status").json()
    assert body["level"] == "off"
    assert body["protected_devices"] == 0
    assert body["dns_filtering_enabled"] is False
    assert "off" in body["headline"].lower()
    assert all(d["coverage"] != "covered" for d in body["devices"])


def test_proxy_not_running_is_unprotected(client, db_path, patched_db, monkeypatch):
    _device(db_path, "AA:00:00:00:00:01", queried=1)
    monkeypatch.setattr(services, "dns_proxy", type("P", (), {"failure": "port busy"})())
    body = client.get("/protection/status").json()
    assert body["level"] == "unprotected" and body["dns"]["listening"] is False
    monkeypatch.setattr(services, "dns_proxy", None)
    assert client.get("/protection/status").json()["level"] == "unprotected"


def test_no_devices(client, patched_db):
    body = client.get("/protection/status").json()
    assert body["total_devices"] == 0 and body["level"] == "unprotected"


def test_setup_content(client, monkeypatch):
    body = client.get("/protection/setup").json()
    assert body["lan_ip"] == body["recommended_dns"] == "192.168.1.50"
    assert body["port_note"] is None
    assert body["router_steps"]
    assert set(body["os_steps"]) == {"windows", "macos", "ios", "android", "chromeos", "game_consoles"}
    assert all("192.168.1.50" in " ".join(s) for s in body["os_steps"].values())
    text = str(body["isp_notes"])
    assert "Cox Panoramic" in text and "bridge" in text and "double NAT" in text
    assert "does not currently run its own DHCP" in text


def test_setup_nonstandard_port_note(client, monkeypatch):
    monkeypatch.setattr(config, "DNS_PORT", 5354)
    body = client.get("/protection/setup").json()
    assert "5354" in body["port_note"] and "port 53" in body["port_note"]


def test_setup_without_lan_ip(client, monkeypatch):
    monkeypatch.setattr(protection, "lan_ipv4", lambda: None)
    body = client.get("/protection/setup").json()
    assert body["recommended_dns"] is None and body["router_steps"]


def test_lan_ipv4_probe(monkeypatch):
    class Sock:
        def __init__(self, addr): self.addr = addr
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def connect(self, target): pass
        def getsockname(self): return (self.addr, 1)
    monkeypatch.undo()
    fake = type("S", (), {"AF_INET": 2, "SOCK_DGRAM": 2, "socket": lambda *a: Sock("10.0.0.5")})
    monkeypatch.setattr(protection, "socket", fake)
    assert protection.lan_ipv4() == "10.0.0.5"
    fake.socket = lambda *a: Sock("127.0.1.1")
    assert protection.lan_ipv4() is None


# ---- self-test ----

def _load(monkeypatch, tmp_path, domains):
    """Give the appliance (and its running filter) a community list holding ``domains``."""
    lists = BlocklistManager(tmp_path / "blocklist.txt")
    if domains:
        lists.replace(set(domains))
    monkeypatch.setattr(services, "blocklists", lists)
    monkeypatch.setattr(services.dns_proxy, "block_sources", lambda: [lists], raising=False)


def _own_block(name):
    """The filter's real blocked reply."""
    return _blocked_reply(DNSRecord.question(name), Decision("block", categories.ADS_TRACKERS))


def _reply(name, rcode, with_answer):
    q = DNSRecord.question(name)
    r = q.reply()
    r.header.rcode = rcode
    if with_answer:
        r.add_answer(RR(name, QTYPE.A, rdata=A("93.184.216.34")))
    return r.pack()


def _patch_dns(monkeypatch, behaviour):
    sent = []

    class Sock:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def settimeout(self, t):
            pass

        def connect(self, addr):
            self.addr = addr

        def getsockname(self):
            return ("127.0.0.1", 40000)

        def send(self, data):
            self.id = data[:2]
            self.name = str(DNSRecord.parse(data).questions[0].qname).rstrip(".")
            sent.append((self.name, self.addr))
        def recv(self, n):
            return self.id + behaviour(self.name)[2:]

    fake = type("S", (), {"AF_INET": 2, "SOCK_DGRAM": 2, "timeout": TimeoutError, "socket": lambda *a: Sock()})
    monkeypatch.setattr(protection, "socket", fake)
    return sent


def test_self_test_pass(client, auth_headers, monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path, {"bad.example.net"})
    monkeypatch.setattr(config, "DNS_HOST", "0.0.0.0")
    sent = _patch_dns(monkeypatch, lambda n: _own_block(n) if n == "bad.example.net"
                      else _reply(n, RCODE.NOERROR, True))
    body = client.post("/protection/self-test", headers=auth_headers).json()
    assert body["ok"] is True and body["filtering_enabled"] is True
    assert body["allowed_test"]["passed"] and body["blocked_test"]["passed"]
    assert body["blocked_test"]["name"] == "bad.example.net"
    assert all(addr == ("127.0.0.1", 53) for _, addr in sent)


def test_self_test_blocked_not_blocked(client, auth_headers, monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path, {"bad.example.net"})
    _patch_dns(monkeypatch, lambda n: _reply(n, RCODE.NOERROR, True))
    body = client.post("/protection/self-test", headers=auth_headers).json()
    assert body["ok"] is False and body["allowed_test"]["passed"] and not body["blocked_test"]["passed"]
    assert "NOT blocked" in body["blocked_test"]["detail"]


def test_self_test_allowed_fails(client, auth_headers, monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path, {"bad.example.net"})
    _patch_dns(monkeypatch, lambda n: _own_block(n) if n == "bad.example.net" else _reply(n, RCODE.NXDOMAIN, False))
    body = client.post("/protection/self-test", headers=auth_headers).json()
    assert body["ok"] is False and not body["allowed_test"]["passed"] and body["blocked_test"]["passed"]


def test_self_test_empty_blocklist(client, auth_headers, monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path, set())
    _patch_dns(monkeypatch, lambda n: _reply(n, RCODE.NOERROR, True))
    body = client.post("/protection/self-test", headers=auth_headers).json()
    assert body["ok"] is False and body["blocked_test"]["name"] is None


def test_self_test_timeout(client, auth_headers, monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path, {"bad.example.net"})

    def boom(name):
        raise TimeoutError

    _patch_dns(monkeypatch, boom)
    body = client.post("/protection/self-test", headers=auth_headers).json()
    assert body["ok"] is False
    assert "in time" in body["allowed_test"]["detail"] and "in time" in body["blocked_test"]["detail"]


def test_self_test_on_a_new_install_without_internet_names_the_internet(client, auth_headers, monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path, set())

    def no_answer(name):
        raise TimeoutError

    _patch_dns(monkeypatch, no_answer)
    monkeypatch.setattr(services, "dns_proxy", type("Proxy", (), {"failure": None})())
    summary = client.post("/protection/self-test", headers=auth_headers).json()["summary"]
    assert "running" in summary and "Check your internet connection" in summary
    # A website Home Radar itself stopped says nothing about the internet connection.
    _patch_dns(monkeypatch, _own_block)
    summary = client.post("/protection/self-test", headers=auth_headers).json()["summary"]
    assert "internet connection" not in summary
    _patch_dns(monkeypatch, no_answer)
    # A filter that is not running is still called that.
    monkeypatch.setattr(services, "dns_proxy", type("Proxy", (), {"failure": "port taken"})())
    summary = client.post("/protection/self-test", headers=auth_headers).json()["summary"]
    assert "isn't answering as expected" in summary


def test_self_test_garbage_reply(client, auth_headers, monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path, {"bad.example.net"})
    _patch_dns(monkeypatch, lambda n: b"junk")
    body = client.post("/protection/self-test", headers=auth_headers).json()
    # Whatever answered is not the filter, and "failed" gave a family nothing to do.
    assert body["ok"] is False and body["allowed_test"]["detail"].startswith("The filter isn't answering")


def test_self_test_off_sends_nothing(client, auth_headers, monkeypatch):
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    sent = _patch_dns(monkeypatch, lambda n: b"")
    body = client.post("/protection/self-test", headers=auth_headers).json()
    assert body["ok"] is False and body["filtering_enabled"] is False
    assert "turned off" in body["summary"] and sent == []


def test_self_test_requires_token(client):
    assert client.post("/protection/self-test").status_code in (401, 403)


def test_self_test_upstream_nxdomain_is_not_proof(client, auth_headers, monkeypatch, tmp_path):
    """A dead listed domain answers NXDOMAIN with an SOA from upstream; that is not blocking."""
    from dnslib import SOA
    _load(monkeypatch, tmp_path, {"dead.example.net"})

    def behaviour(n):
        if n == "dead.example.net":
            q = DNSRecord.question(n)
            r = q.reply()
            r.header.rcode = RCODE.NXDOMAIN
            r.add_auth(RR("example.net", QTYPE.SOA, rdata=SOA("ns.example.net", "h.example.net", (1, 2, 3, 4, 5))))
            return r.pack()
        return _reply(n, RCODE.NOERROR, True)

    _patch_dns(monkeypatch, behaviour)
    body = client.post("/protection/self-test", headers=auth_headers).json()
    assert body["ok"] is False and not body["blocked_test"]["passed"]


def test_self_test_second_candidate_can_prove_blocking(client, auth_headers, monkeypatch, tmp_path):
    from dnslib import SOA
    _load(monkeypatch, tmp_path, {"a-dead.example.net", "b-live.example.net"})

    def behaviour(n):
        if n == "a-dead.example.net":
            r = DNSRecord.question(n).reply()
            r.header.rcode = RCODE.NXDOMAIN
            r.add_auth(RR("example.net", QTYPE.SOA, rdata=SOA("ns.example.net", "h.example.net", (1, 2, 3, 4, 5))))
            return r.pack()
        if n == "b-live.example.net":
            return _own_block(n)
        return _reply(n, RCODE.NOERROR, True)

    _patch_dns(monkeypatch, behaviour)
    body = client.post("/protection/self-test", headers=auth_headers).json()
    assert body["ok"] is True and body["blocked_test"]["name"] == "b-live.example.net"


def test_self_test_recognises_a_real_blocked_answer_from_the_real_filter(client, auth_headers, tmp_path, monkeypatch):
    """The other tests fake the filter's reply; this one asks the real one, so a change to
    how blocked answers look can't quietly turn the self-test into one that never passes."""
    from backend.dns.blocklists import BlocklistManager
    from backend.dns.proxy import DNSProxy

    path = tmp_path / "list.txt"
    path.write_text("bad.example.net\n")
    manager = BlocklistManager(path)
    manager.load()
    proxy = DNSProxy(manager)
    seen = []

    def behaviour(name):
        if name == "bad.example.net":
            seen.append(proxy._process(DNSRecord.question(name).pack(), "127.0.0.1"))
            return seen[-1]
        return _reply(name, RCODE.NOERROR, True)

    monkeypatch.setattr(services, "blocklists", manager)
    monkeypatch.setattr(services, "dns_proxy", proxy)
    _patch_dns(monkeypatch, behaviour)
    body = client.post("/protection/self-test", headers=auth_headers).json()
    assert seen and DNSRecord.parse(seen[0]).auth, "the filter signs blocked answers with an SOA"
    assert body["ok"] is True and body["blocked_test"]["name"] == "bad.example.net"


def test_self_test_refuses_overlap(client, auth_headers, monkeypatch):
    assert protection._self_test_lock.acquire(blocking=False)
    try:
        assert client.post("/protection/self-test", headers=auth_headers).status_code == 429
    finally:
        protection._self_test_lock.release()


def test_devices_have_the_names_the_family_knows():
    from backend.insights.naming import compute_display_name as name

    base = {"hostname": None, "vendor": None, "device_type": "unknown", "ip": "192.168.1.9"}
    assert name({**base, "hostname": "tablet-7f", "custom_name": "Leo's tablet"}) == "Leo's tablet"
    # A phone that hides its address has a placeholder where the maker would be.
    assert name({**base, "vendor": "Private / randomized MAC"}) == "Device (private address)"
    assert name(base) == "Unknown device"
