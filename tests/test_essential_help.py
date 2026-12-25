"""Help is always reachable, and never written down (backend/dns/essential.py)."""
from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime, timezone

import pytest
from dnslib import A, AAAA, CNAME, QTYPE, RCODE, RR, DNSRecord

from backend import config, maintenance
from backend.db import get_conn, models
from backend.dns import allowlist, categories, essential
from backend.dns import proxy as proxy_mod
from backend.dns.blocklists import BlocklistManager
from backend.dns.category_lists import CategoryManager
from backend.dns.decision import ALLOW, BLOCK, BlockMatch, QueryContext, decide
from backend.dns.policy import PAUSE_FOREVER
from backend.dns.proxy import DNSProxy, _Pending
from backend.quarantine import QuarantineDecision

NOON = datetime(2026, 3, 11, 12, 0, tzinfo=timezone.utc)
MIDNIGHT = datetime(2026, 3, 11, 0, 30, tzinfo=timezone.utc)
WIFI = sorted(d for d in essential.DOMAINS if essential.group_of(d) == essential.WIFI_CALLING)
SITES = sorted(essential.DOMAINS - set(WIFI))
ALL = sorted(essential.DOMAINS)
CHILD_IP = "192.168.1.50"


class Listed:
    """A block list that names exactly one thing."""

    def __init__(self, category, *domains):
        self.category, self.domains = category, set(domains)

    def match(self, domain):
        labels = domain.split(".")
        for i in range(len(labels) - 1):
            name = ".".join(labels[i:])
            if name in self.domains:
                return BlockMatch(self.category, "test list", name)
        return None


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    monkeypatch.setattr(allowlist, "_cache", [])
    essential.forget_addresses()
    yield
    essential.forget_addresses()


def ask(domain, **over):
    ctx = {"device": {"id": 1}, "now": NOON, "settings": {}, "block_sources": []}
    return decide(QueryContext(domain=domain, **{**ctx, **over}))


def allowed(result):
    return result.action == ALLOW and result.source == essential.SOURCE


# --- the list itself -----------------------------------------------------------------

def test_the_list_is_well_formed_and_every_entry_has_a_source():
    groups = {group for group, _ in essential.GROUPS}
    assert {s.group for s in essential.SERVICES} == groups, "a group is empty or unknown"
    names = [d for s in essential.SERVICES for d in s.names]
    assert len(names) == len(set(names)) == len(essential.DOMAINS)
    for service in essential.SERVICES:
        assert service.name and service.domains
        assert re.match(r"https://\S+", service.source), service.name
        assert datetime.strptime(service.checked, "%Y-%m-%d")
        # A Spanish reader sees the Spanish sentence first and alone, so it says it all.
        assert "same number" not in (service.spanish or ""), service.name
        assert service.texts == bool(re.search(r"\btext\b", service.contact or "", re.I)), service.name
        if service.contact and service.phone:
            assert service.phone in service.contact, service.name
        for domain in service.names:
            assert re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain), domain
    # An entry this broad would switch the household's rules off for much of the internet.
    broad = {"cloudflare.com", "att.net", "3gppnetwork.org", "vzwwo.com", "va.gov", "nv.gov",
             "hrsa.gov", "gov", "org", "com"}
    assert not broad & essential.DOMAINS


# --- every entry against every rule --------------------------------------------------

@pytest.mark.parametrize("domain", ALL)
def test_no_household_rule_stops_help(domain):
    for name in (domain, f"chat.{domain}", f"_443._https.www.{domain}"):
        rules = {
            "switched off": {"policy": {"internet_enabled": False}},
            "paused": {"policy": {"internet_enabled": True, "paused_until": PAUSE_FOREVER}},
            "bedtime": {"policy": {"internet_enabled": True, "block_start": "21:00",
                                   "block_end": "07:00"}, "now": MIDNIGHT},
            "custom block": {"policy": {"internet_enabled": True, "blocked_domains": [domain]}},
            "ad list": {"block_sources": [Listed(categories.ADS_TRACKERS, domain)]},
            "adult list": {"block_sources": [Listed(categories.ADULT, domain)]},
            "social list": {"block_sources": [Listed(categories.SOCIAL, domain)]},
        }
        for rule, over in rules.items():
            # The same rule does stop an ordinary site, so this test can fail.
            other = "ordinary.example"
            twin = {**over}
            if "block_sources" in over:
                twin["block_sources"] = [Listed(over["block_sources"][0].category, other)]
            elif rule == "custom block":
                twin["policy"] = {"internet_enabled": True, "blocked_domains": [other]}
            assert ask(other, **twin).action == BLOCK, rule
            assert allowed(ask(name, **over)), (name, rule)


@pytest.mark.parametrize("domain", ALL)
def test_the_danger_list_still_blocks_unless_the_family_confirmed(domain, monkeypatch):
    threat = {"block_sources": [Listed(categories.ADS_TRACKERS, domain),
                                Listed(categories.THREAT, domain)]}
    for policy in ({}, {"internet_enabled": False}):
        result = ask(domain, policy=policy, **threat)
        assert (result.action, result.category) == (BLOCK, categories.THREAT)
    entry = {"id": 1, "domain": domain, "scope": "household", "device_id": None,
             "expires_at": None, "_expires": None, "threat_confirmed": 0, "note": None,
             "created_at": "2026-01-01"}
    monkeypatch.setattr(allowlist, "_cache", [entry])
    assert ask(domain, **threat).is_threat, "an unconfirmed allow entry is not enough"
    monkeypatch.setattr(allowlist, "_cache", [{**entry, "threat_confirmed": 1}])
    assert allowed(ask(domain, policy={"internet_enabled": False}, **threat))


def test_a_stranger_gets_wifi_calling_and_nothing_else():
    waiting = QuarantineDecision(True, "waiting for approval", categories.QUARANTINE)
    for over, category in (
        ({"device": {"id": 1, "is_authorized": 2}}, categories.POLICY),
        ({"quarantine": waiting}, categories.QUARANTINE),
    ):
        for domain in SITES:
            result = ask(domain, **over)
            assert (result.action, result.category) == (BLOCK, category), domain
        for domain in WIFI:
            assert allowed(ask(f"sos.{domain}", **over)), domain
            assert ask(domain, block_sources=[Listed(categories.THREAT, domain)], **over).is_threat


def test_a_limited_guest_still_reaches_help():
    guest = QuarantineDecision(True, "guest bedtime", None)  # has some access already
    assert all(allowed(ask(d, quarantine=guest, policy={"internet_enabled": False})) for d in ALL)


@pytest.mark.parametrize("domain", ALL)
def test_lookalikes_never_match(domain):
    head, _, rest = domain.partition(".")
    fakes = [
        f"not{domain}", f"my-{domain}", f"{domain}.example.com", f"{domain}x",
        f"{head}-help.{rest}", f"{head}x.{rest}", domain.replace(".", "-") + ".com",
        f"{head}{rest.replace('.', '')}.example", rest,
    ]
    for fake in fakes:
        if fake in essential.DOMAINS:
            continue
        assert essential.match(fake) is None, fake
        assert ask(fake, policy={"internet_enabled": False}).blocked, fake
    assert essential.match("") is None
    assert not essential.covers(None)
    assert essential.covers(f" {domain.upper()}. ")


# --- through the real proxy ----------------------------------------------------------

@pytest.fixture
def make_proxy(patched_db, tmp_path, monkeypatch):
    """A proxy on a real database, whose upstream answers everything."""
    def build(threats="", ads="", answer=None):
        blocklists = BlocklistManager(tmp_path / "ads.txt")
        blocklists.replace(set(ads.split()))
        lists = CategoryManager(directory=tmp_path / "categories")
        lists.replace(categories.THREAT, set(threats.split()) or {"evil.example"})
        proxy = DNSProxy(blocklists, host="127.0.0.1", port=0, categories=lists)
        proxy.asked = []

        def forward(payload):
            request = DNSRecord.parse(payload)
            proxy.asked.append(str(request.q.qname).rstrip("."))
            if answer:
                return answer(request)
            reply = request.reply()
            rdata = A("203.0.113.7") if request.q.qtype == QTYPE.A else AAAA("2001:db8::7")
            reply.add_answer(RR(request.q.qname, request.q.qtype, rdata=rdata, ttl=300))
            return reply.pack()

        monkeypatch.setattr(proxy, "_forward", forward)
        return proxy
    return build


def add_child(db_path, authorized=1, **policy):
    with get_conn(db_path) as conn:
        now = models._now()
        device = conn.execute(
            "INSERT INTO devices (mac, ip, hostname, is_authorized, first_seen, last_seen)"
            " VALUES ('aa:bb:cc:00:00:01', ?, 'kids-phone', ?, ?, ?)",
            (CHILD_IP, authorized, now, now),
        ).lastrowid
        if policy:
            keys = ", ".join(policy)
            conn.execute(
                f"INSERT INTO device_policies (device_id, updated_at, {keys})"
                f" VALUES (?, ?, {', '.join('?' for _ in policy)})",
                (device, now, *policy.values()),
            )
    return device


def lookup(proxy, name, qtype="A"):
    return DNSRecord.parse(proxy._process(DNSRecord.question(name, qtype).pack(), CHILD_IP))


def everything_on_disk(db_path):
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    from pathlib import Path
    folder = Path(db_path).parent
    return b"".join(p.read_bytes() for p in folder.glob(Path(db_path).name + "*")).lower()


def traces(blob):
    """Entries whose name shows up, whole or by its telling part."""
    return [d for d in ALL if d.encode() in blob]


def test_paused_phone_reaches_help_and_nothing_is_written_down(
        make_proxy, patched_db, caplog):
    caplog.set_level(logging.DEBUG)
    add_child(patched_db, internet_enabled=0)
    proxy = make_proxy()
    for name in ALL:
        for asked, qtype in ((name, "A"), (f"Chat.{name.upper()}", "AAAA"), (name, "A")):
            reply = lookup(proxy, asked, qtype)  # the third one is served from the cache
            assert reply.header.rcode == RCODE.NOERROR and reply.rr, asked
    assert lookup(proxy, "games.example").header.rcode == RCODE.NXDOMAIN

    blob = everything_on_disk(patched_db)
    assert b"games.example" in blob, "the search itself works: an ordinary lookup is stored"
    assert traces(blob) == []
    assert not essential.covers("games.example")
    said = "\n".join(logging.Formatter().format(record) for record in caplog.records)
    assert traces(said.lower().encode()) == []
    with get_conn(patched_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM traffic_logs").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0


def test_blocked_and_failed_help_lookups_leave_no_trace_either(
        make_proxy, patched_db, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    add_child(patched_db, authorized=2)
    dangerous = "988lifeline.org"
    proxy = make_proxy(threats=dangerous)
    assert lookup(proxy, "rainn.org").header.rcode == RCODE.NXDOMAIN  # stranger
    with get_conn(patched_db) as conn:
        conn.execute("UPDATE devices SET is_authorized = 1")
    assert lookup(proxy, dangerous).header.rcode == RCODE.NXDOMAIN    # danger list

    def down(payload):
        raise OSError("no route")
    monkeypatch.setattr(proxy, "_forward", down)
    assert lookup(proxy, "911.gov").header.rcode == RCODE.SERVFAIL

    def broken(ctx):
        raise RuntimeError(f"bug while looking at {ctx.domain}")
    monkeypatch.setattr(proxy_mod, "decide", broken)
    monkeypatch.setattr("backend.dns.context.decide", broken)
    lookup(proxy, "poison.org")
    ctx = QueryContext(domain="rainn.org")
    helped = proxy_mod.Decision(source=essential.SOURCE)
    assert proxy_mod.alias_decision(ctx, helped, ("rainn.org.cdn.example",)) is None

    assert traces(everything_on_disk(patched_db)) == []
    messages = "\n".join(logging.Formatter().format(r) for r in caplog.records)
    assert "got no answer from outside" in messages, "the failures were logged, without the name"
    assert "decision failed" in messages and "redirect failed" in messages
    assert traces(messages.lower().encode()) == []


def no_such_name(request):
    reply = request.reply()
    reply.header.rcode = RCODE.NXDOMAIN
    return reply.pack()


@pytest.mark.parametrize("why", ["internet down", "danger list", "paused"])
@pytest.mark.parametrize("ending", [
    "lan", "home", "local", "localdomain", "home.arpa", "internal", "hub.fritz.box",
    "attlocal.net", "hsd1.nv.provider.example"])
def test_the_second_try_under_the_networks_own_ending_is_not_recorded(
        make_proxy, patched_db, caplog, monkeypatch, why, ending):
    """A device whose lookup failed asks again with the router's search domain added."""
    caplog.set_level(logging.DEBUG)
    add_child(patched_db, internet_enabled=0 if why == "paused" else 1)
    proxy = make_proxy(threats="988lifeline.org" if why == "danger list" else "",
                       answer=no_such_name)
    if why == "internet down":
        def down(payload):
            raise OSError("no route")
        monkeypatch.setattr(proxy, "_forward", down)
    for name in ("988lifeline.org", f"988lifeline.org.{ending}", f"Chat.988LifeLine.org.{ending}",
                 f"games.example.{ending}"):
        assert lookup(proxy, name).header.rcode in (RCODE.NXDOMAIN, RCODE.SERVFAIL)
    assert proxy.flush_logs()
    blob = everything_on_disk(patched_db)
    assert f"games.example.{ending}".encode() in blob
    assert traces(blob) == []
    assert traces("\n".join(r.getMessage() for r in caplog.records).lower().encode()) == []


def test_the_networks_own_ending_gets_no_exception_from_the_rules(make_proxy, patched_db):
    add_child(patched_db, internet_enabled=0)
    proxy = make_proxy()  # would answer anything
    for name in ("988lifeline.org.lan", "988lifeline.org.example.com"):
        assert essential.match(name) is None
        assert lookup(proxy, name).header.rcode == RCODE.NXDOMAIN


def test_a_lookalike_that_opens_or_is_dangerous_is_recorded(make_proxy, patched_db):
    add_child(patched_db)
    proxy = make_proxy(threats="evil.example")  # answers everything else
    assert lookup(proxy, "988lifeline.org.fake.example").rr
    assert lookup(proxy, "988lifeline.org.evil.example").header.rcode == RCODE.NXDOMAIN
    assert proxy.flush_logs()
    with get_conn(patched_db) as conn:
        rows = [tuple(r) for r in conn.execute("SELECT domain, was_blocked FROM traffic_logs")]
        alerts = [r[0] for r in conn.execute("SELECT title FROM alerts")]
    assert rows == [("988lifeline.org.fake.example", 0), ("988lifeline.org.evil.example", 1)]
    assert alerts == ["Blocked a dangerous website: 988lifeline.org.evil.example"]


def test_a_site_stopped_for_leading_to_a_help_site_does_not_name_it(make_proxy, patched_db):
    add_child(patched_db)
    proxy = make_proxy(threats="rainn.org", answer=alias_to("www.rainn.org"))
    assert lookup(proxy, "go.example").header.rcode == RCODE.NXDOMAIN
    assert proxy.flush_logs()
    assert traces(everything_on_disk(patched_db)) == []


def test_udp_any_and_shed_lookups_are_not_recorded(make_proxy, patched_db, fake_socket_factory):
    add_child(patched_db)
    proxy = make_proxy()
    proxy._socket = fake_socket_factory()
    proxy._handle(DNSRecord.question("988lifeline.org", "ANY").pack(), (CHILD_IP, 5555))
    proxy._handle(DNSRecord.question("games.example", "ANY").pack(), (CHILD_IP, 5555))
    assert proxy.flush_logs()
    blob = everything_on_disk(patched_db)
    assert b"games.example" in blob and traces(blob) == []


def test_household_settings_cannot_change_the_answer(make_proxy, patched_db):
    add_child(patched_db)
    with get_conn(patched_db) as conn:
        models.set_settings(conn, {
            "custom_dns_records": '{"988lifeline.org": "192.168.1.9", "nas.home": "192.168.1.9"}',
            "safesearch_enabled": "1", "youtube_restricted": "strict", "block_public_doh": "true",
            "block_bypass_canaries": "true",
        })
    proxy = make_proxy(ads="988lifeline.org rainn.org")
    assert str(lookup(proxy, "nas.home").rr[0].rdata) == "192.168.1.9"
    for name in ("988lifeline.org", "www.rainn.org"):
        assert str(lookup(proxy, name).rr[0].rdata) == "203.0.113.7"


def alias_to(target):
    def answer(request):
        reply = request.reply()
        reply.add_answer(RR(request.q.qname, QTYPE.CNAME, rdata=CNAME(target), ttl=300))
        reply.add_answer(RR(target, QTYPE.A, rdata=A("203.0.113.9"), ttl=300))
        return reply.pack()
    return answer


@pytest.mark.parametrize("authorized", [1, 2])
def test_only_a_dangerous_redirect_is_screened(make_proxy, patched_db, authorized):
    add_child(patched_db, authorized=authorized, internet_enabled=0,
              blocked_domains='["cdn.example"]')
    name = "ss.epdg.epc.mnc260.mcc310.pub.3gppnetwork.org"
    proxy = make_proxy(ads="cdn.example", answer=alias_to("x.cdn.example"))
    for _ in range(2):  # fresh, then cached
        assert lookup(proxy, name).header.rcode == RCODE.NOERROR
    proxy = make_proxy(threats="cdn.example", answer=alias_to("x.cdn.example"))
    for _ in range(2):
        assert lookup(proxy, name).header.rcode == RCODE.NXDOMAIN
    assert traces(everything_on_disk(patched_db)) == []


def test_a_device_waiting_for_approval(make_proxy, patched_db, monkeypatch):
    device = add_child(patched_db, authorized=0)
    with get_conn(patched_db) as conn:
        models.set_settings(conn, {"quarantine_mode": "block"})
        conn.execute("INSERT INTO device_quarantine (device_id, quarantined, quarantined_at)"
                     " VALUES (?, 1, ?)", (device, models._now()))
    proxy = make_proxy()
    assert lookup(proxy, "988lifeline.org").header.rcode == RCODE.NXDOMAIN
    assert lookup(proxy, "wo.vzwwo.com").header.rcode == RCODE.NOERROR

    def unreadable(*args, **kwargs):
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(proxy_mod.quarantine, "dns_decision", unreadable)
    assert lookup(proxy, "wo.vzwwo.com").header.rcode == RCODE.NOERROR
    assert lookup(proxy, "games.example").header.rcode == RCODE.SERVFAIL


def test_help_works_while_the_database_does_not(make_proxy, monkeypatch):
    proxy = make_proxy()

    def unreadable(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(proxy_mod, "get_conn", unreadable)
    assert lookup(proxy, "988lifeline.org").header.rcode == RCODE.NOERROR
    assert lookup(proxy, "games.example").header.rcode == RCODE.SERVFAIL


# --- the optional traffic monitor ----------------------------------------------------

def test_traffic_monitor_skips_the_addresses_of_help_sites(
        make_proxy, patched_db, monkeypatch):
    from backend.monitor import traffic_analyzer

    monkeypatch.setattr(config, "TRAFFIC_MONITOR_ENABLED", True)
    checked = []
    monkeypatch.setattr(traffic_analyzer, "prefetch", lambda ips, conn: checked.extend(ips))
    add_child(patched_db)
    proxy = make_proxy()
    lookup(proxy, "988lifeline.org")          # answered with 203.0.113.7
    monitor = traffic_analyzer.PassiveTrafficMonitor()
    monitor._flows[(CHILD_IP, "203.0.113.7")] = [900, 900]
    monitor._flows[(CHILD_IP, "198.51.100.4")] = [900, 900]
    monitor._flush()
    with get_conn(patched_db) as conn:
        stored = [r[0] for r in conn.execute("SELECT dest_ip FROM traffic_logs")]
    assert stored == ["198.51.100.4"] == checked
    assert b"203.0.113.7" not in everything_on_disk(patched_db)


def test_the_monitor_knows_help_addresses_before_anyone_visits(
        make_proxy, patched_db, monkeypatch):
    """After a restart, or from a phone that uses another DNS service."""
    from backend import services
    from backend.monitor import traffic_analyzer

    proxy = make_proxy()
    monkeypatch.setattr(services, "dns_proxy", proxy)
    monitor = traffic_analyzer.PassiveTrafficMonitor()
    monkeypatch.setattr(monitor._stop, "wait", lambda seconds: monitor._stop.set())
    monitor._learn_help_addresses()
    assert essential.is_help_address("203.0.113.7")
    asked = set(proxy.asked)
    assert {"988lifeline.org", "www.rainn.org", "chat.trvr.org"} <= asked
    assert not any(essential.group_of(essential.match(n)) == essential.WIFI_CALLING for n in asked)
    assert "challenges.cloudflare.com" not in asked, "it shares addresses with ordinary sites"
    assert all(essential.covers(name) for name in asked)
    assert proxy.flush_logs() and traces(everything_on_disk(patched_db)) == []


def test_learning_addresses_survives_no_internet_and_stops_when_told():
    def offline(name):
        raise OSError("no route")
    assert essential.learn_addresses(offline) == 0
    asked = []
    essential.learn_addresses(lambda name: asked.append(name) or [], lambda: len(asked) >= 3)
    assert len(asked) == 3


def test_remembered_addresses_expire_and_stay_bounded(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(essential.time, "monotonic", lambda: clock[0])
    essential.remember_addresses(["203.0.113.7", "junk"])
    assert essential.is_help_address("203.0.113.7") and not essential.is_help_address("junk")
    clock[0] += essential._ADDRESS_SECONDS + 1
    assert not essential.is_help_address("203.0.113.7")
    essential.remember_addresses(f"10.0.{i // 256}.{i % 256}" for i in range(3000))
    assert len(essential._addresses) == essential._MAX_ADDRESSES


# --- history from before -------------------------------------------------------------

def test_older_history_of_help_sites_is_forgotten_once(patched_db):
    device = add_child(patched_db)
    with get_conn(patched_db) as conn:
        for domain in ("988lifeline.org", "chat.988lifeline.org", "games.example",
                       "not988lifeline.org"):
            models.log_traffic(conn, device_id=device, domain=domain)
            conn.execute("INSERT INTO seen_domains VALUES (?, ?, ?)",
                         (device, domain, models._now()))
        for domain in ("rainn.org", "evil.example"):
            alert = models.create_alert_once(
                conn, device_id=device, severity="warning",
                title=f"Blocked a dangerous website: {domain}", description=f"kid tried {domain}",
                alert_key=f"blocked-dns:threat:{domain}")
            assert alert
            conn.execute("INSERT INTO events (device_id, event_type, detail, created_at)"
                         " VALUES (?, 'alert_resolved', ?, ?)",
                         (device, f"Blocked a dangerous website: {domain}", models._now()))
        conn.commit()
        assert maintenance.forget_help_history(conn) >= 6
        for table in ("traffic_logs", "seen_domains"):
            left = [row[0] for row in conn.execute(f"SELECT domain FROM {table} ORDER BY domain")]
            assert left == ["games.example", "not988lifeline.org"], table
        for table, column in (("alerts", "title"), ("events", "detail")):
            left = {row[0] for row in conn.execute(f"SELECT {column} FROM {table}")}
            assert left == {"Blocked a dangerous website: evil.example"}, table
        dump = "\n".join(conn.iterdump())
        assert "'988lifeline.org'" not in dump and "chat.988lifeline.org" not in dump
        assert "rainn.org" not in dump
        assert maintenance.forget_help_history(conn) == 0
    blob = everything_on_disk(patched_db)
    assert b"rainn.org" not in blob and b"chat.988lifeline" not in blob


def test_history_with_the_home_networks_ending_is_forgotten_too(patched_db):
    device = add_child(patched_db)
    kept = [("988lifeline.org.evil.example", "warning"), ("shop.org.example", "none")]
    gone = [("988lifeline.org.lan", "none"), ("Chat.988lifeline.org.attlocal.net.", "none"),
            ("rainn.org", "warning")]
    with get_conn(patched_db) as conn:
        for domain, level in kept + gone:
            models.log_traffic(conn, device_id=device, domain=domain, threat_level=level)
        assert maintenance.forget_help_history(conn) == len(gone)
        left = [row[0] for row in conn.execute("SELECT domain FROM traffic_logs ORDER BY id")]
    assert left == [domain for domain, _ in kept]


def test_the_history_is_searched_again_only_when_the_list_changes(patched_db, monkeypatch):
    device = add_child(patched_db)

    def visit_and_forget(domain):
        with get_conn(patched_db) as conn:
            models.log_traffic(conn, device_id=device, domain=domain)
            return maintenance.forget_help_history(conn)
    assert visit_and_forget("rainn.org") == 1
    monkeypatch.setattr(essential, "CHECKED", "2031-01-01")
    assert visit_and_forget("rainn.org") == 0, "checking the list again changes nothing"
    monkeypatch.setattr(essential, "EDITION", "another list")
    assert visit_and_forget("911.gov") == 2


def test_the_first_backup_after_an_update_holds_no_help_visit(patched_db, tmp_path, monkeypatch):
    import backend.main as main

    device = add_child(patched_db)
    with get_conn(patched_db) as conn:
        for domain in ("chat.988lifeline.org", "games.example"):
            models.log_traffic(conn, device_id=device, domain=domain)
    folder = tmp_path / "backups"
    monkeypatch.setattr(
        main, "backup_if_due", lambda: maintenance.backup_if_due(str(patched_db), folder))
    main._maintenance_pass()
    (backup,) = folder.glob("homeradar-*.db")
    blob = backup.read_bytes()
    assert b"games.example" in blob and b"988lifeline" not in blob


# --- the API -------------------------------------------------------------------------

def test_the_list_is_open_and_read_only(client, auth_headers, patched_blocklists):
    body = client.get("/dns/always-reachable").json()
    listed = [d for g in body["groups"] for s in g["services"] for d in s["domains"] + s["chat"]]
    assert sorted(listed) == ALL
    assert body["removable"] is False and body["logged"] is False
    assert not any(s["stopped_as_dangerous"] for g in body["groups"] for s in g["services"])
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)("/dns/always-reachable", headers=auth_headers).status_code == 405


def test_the_list_says_when_the_danger_list_stops_an_entry(client, monkeypatch, make_proxy):
    from backend import services

    monkeypatch.setattr(services, "dns_proxy", make_proxy(threats="rainn.org", ads="911.gov"))
    stopped = [d for g in client.get("/dns/always-reachable").json()["groups"]
               for s in g["services"] for d in s["stopped_as_dangerous"]]
    assert stopped == ["rainn.org"]


def stopped_names(client):
    return {s["domains"][0]: s["stopped_as_dangerous"]
            for g in client.get("/dns/always-reachable").json()["groups"]
            for s in g["services"] if s["stopped_as_dangerous"]}


def test_a_stopped_chat_is_shown_too(client, monkeypatch, make_proxy, patched_db):
    from backend import services

    proxy = make_proxy(
        threats="chat.988lifeline.org hotline.rainn.org challenges.cloudflare.com "
                "thehotline.org a.thehotline.org rainn.org.evil.example notpoison.org "
                + " ".join(f"p{n}.p3campus.com" for n in range(9)),
        ads="chat.trvr.org")
    monkeypatch.setattr(services, "dns_proxy", proxy)
    assert stopped_names(client) == {
        "988lifeline.org": ["chat.988lifeline.org", "challenges.cloudflare.com"],
        "thehotline.org": ["thehotline.org"],                       # covers what is below it
        "rainn.org": ["hotline.rainn.org"],
        "safevoicenv.org": [f"p{n}.p3campus.com" for n in range(5)],  # a readable few
    }
    for name in ("chat.988lifeline.org", "hotline.rainn.org"):
        assert lookup(proxy, name).header.rcode == RCODE.NXDOMAIN

    # What the family confirmed despite the warning is open again, and a new list counts at once.
    monkeypatch.setattr(allowlist, "_cache", [{
        "id": 1, "domain": "chat.988lifeline.org", "scope": "household", "device_id": None,
        "expires_at": None, "_expires": None, "threat_confirmed": 1, "note": None,
        "created_at": "2026-01-01"}])
    proxy.categories.replace(categories.THREAT, {"chat.988lifeline.org", "chat.trvr.org"})
    assert stopped_names(client) == {"thetrevorproject.org": ["chat.trvr.org"]}


def test_nothing_is_stopped_while_home_radar_answers_no_lookups(client, monkeypatch, patched_db):
    from backend import services

    monkeypatch.setattr(services, "dns_proxy", None)
    assert stopped_names(client) == {}


def test_check_a_website_explains_it(client, patched_db, patched_blocklists):
    device = add_child(patched_db, internet_enabled=0)
    result = client.get(f"/dns/check?domain=chat.988lifeline.org&device_id={device}").json()
    assert (result["blocked"], result["allowed_by"], result["matched_rule"]) == (
        False, "always reachable", "988lifeline.org")
    assert client.get(f"/dns/check?domain=games.example&device_id={device}").json()["blocked"]
    assert traces(everything_on_disk(patched_db)) == []


def test_a_custom_record_for_a_help_name_is_refused(client, auth_headers):
    reply = client.patch("/settings", headers=auth_headers,
                         json={"custom_dns_records": '{"www.988lifeline.org": "10.0.0.1"}'})
    assert reply.status_code == 422 and "always reachable" in reply.text


def test_checked_websites_stay_out_of_the_access_log(caplog):
    from backend.security import _RedactTokenFilter

    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s"', (
        "127.0.0.1", "GET", "/dns/check?domain=988lifeline.org&device_id=1"), None)
    _RedactTokenFilter().filter(record)
    assert "988" not in record.getMessage() and "device_id=1" in record.getMessage()


def test_a_block_rule_that_would_do_nothing_is_refused(client, auth_headers, patched_db):
    device = add_child(patched_db, blocked_domains='["rainn.org"]')
    url = f"/devices/{device}/policy"

    def save(*domains):
        return client.put(url, headers=auth_headers, json={"blocked_domains": list(domains)})
    assert save("games.example", "rainn.org").status_code == 200, "an old entry must not lock the form"
    refused = save("games.example", "rainn.org", "www.988lifeline.org")
    assert refused.status_code == 422
    assert refused.json()["detail"] == (
        "www.988lifeline.org is always reachable, so it can't be blocked. "
        "Nothing was saved. Remove it, then save again.")
    assert client.get(url).json()["blocked_domains"] == ["games.example", "rainn.org"]


def test_everything_the_list_says_has_a_spanish_wording():
    import json
    from pathlib import Path

    dictionaries = Path(__file__).parent.parent / "frontend/src/i18n/es"
    spanish = "".join((dictionaries / name).read_text("utf-8") for name in ("always-reachable.js", "backend-help.js"))
    said = {label for _, label in essential.GROUPS}
    for service in essential.SERVICES:
        said |= {service.name, service.contact, service.spanish, service.note} - {None}
        assert service.contact or service.phone or not service.spanish
    missing = [text for text in sorted(said) if f"{json.dumps(text, ensure_ascii=False)}: " not in spanish]
    assert missing == []


# --- demo mode -----------------------------------------------------------------------

def test_demo_visitors_can_read_it_and_demo_data_never_shows_a_help_visit(
        app, patched_db, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.insights.demo_household import seed_household_activity

    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    monkeypatch.setattr("backend.security.is_local_host", lambda host: False)
    with TestClient(app) as visitor:
        assert visitor.get("/dns/always-reachable").status_code == 200
        assert visitor.post("/dns/always-reachable").status_code in (403, 405)
    with get_conn(patched_db) as conn:
        seed_household_activity(conn)
        rows = [r[0] for r in conn.execute("SELECT DISTINCT domain FROM traffic_logs")]
    assert rows and not any(essential.covers(d) for d in rows)


def test_remote_phones_need_the_token(app, auth_headers, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr("backend.security.is_local_host", lambda host: False)
    with TestClient(app) as remote:
        assert remote.get("/dns/always-reachable").status_code == 401
        assert remote.get("/dns/always-reachable", headers=auth_headers).status_code == 200


def test_matching_costs_one_probe_per_label():
    """The hot path: work grows with the labels of the name, never with the list."""
    probes = []

    class Counting(dict):
        def __contains__(self, key):
            probes.append(key)
            return super().__contains__(key)

    index = Counting(essential._GROUP_OF)
    original, essential._GROUP_OF = essential._GROUP_OF, index
    try:
        assert essential.match("a.b.c.example.com") is None
    finally:
        essential._GROUP_OF = original
    assert probes == ["a.b.c.example.com", "b.c.example.com", "c.example.com", "example.com", "com"]


def test_a_pending_lookup_carries_the_reason(make_proxy, patched_db):
    add_child(patched_db, internet_enabled=0)
    pending = make_proxy()._prepare(DNSRecord.question("988lifeline.org").pack(), CHILD_IP)
    assert isinstance(pending, _Pending) and pending.decision.source == essential.SOURCE
