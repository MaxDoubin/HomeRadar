""""Show how this was decided": the steps are those of the real decision, by one clock.

That collecting them never changes a decision is checked for every row of
tests/test_decision_matrix.py, in its own ``run``.
"""
from __future__ import annotations

import random
from datetime import timedelta, timezone
from pathlib import Path

import pytest
from dnslib import CNAME, QTYPE, RR, A, DNSRecord

from backend import quarantine, services
from backend.db import models
from backend.dns import allowlist, categories
from backend.dns.decision import BLOCK, STAGES, BlockMatch, Decision
from backend.dns.hooks import DnsHooks
from backend.dns.policy import PAUSE_FOREVER
from tests.helpers_features import (
    EVENING, NIGHT, NOON, ask, check_matches_proxy, clock_at, make_home, plant, real_proxy,
)


class Listed:
    def __init__(self, category, *names):
        self.category, self.names = category, names

    def match(self, domain):
        for name in self.names:
            if domain == name or domain.endswith("." + name):
                return BlockMatch(self.category, f"{self.category} list", name)
        return None


LISTS = [Listed(categories.THREAT, "danger.example"), Listed(categories.ADS_TRACKERS, "doubleclick.net", "danger.example")]


@pytest.fixture
def home(patched_db, monkeypatch):
    with models.get_conn(patched_db) as conn:
        found = make_home(conn)
        real_proxy(monkeypatch, LISTS)
        yield conn, found


def stages(said, *outcomes):
    return [step["stage"] for step in said["steps"] if step["outcome"] in (outcomes or ("passed", "skipped", "decided"))]


def step(said, stage):
    return next(step for step in said["steps"] if step["stage"] == stage)


# --- what the steps say -----------------------------------------------------------

def test_an_ordinary_website_passes_every_step_in_order(home):
    conn, found = home
    said = check_matches_proxy(conn, found.devices["tablet"], "school.example", NOON)
    assert not said["blocked"] and stages(said) == list(STAGES) == stages(said, "passed")
    assert step(said, "bedtime") == {
        "stage": "bedtime", "outcome": "passed", "code": "bedtime_later",
        "vars": {"start": "20:30", "end": "07:00", "soon": True},
    }
    said = check_matches_proxy(conn, found.devices["phone"], "school.example", NOON)
    assert step(said, "bedtime")["code"] == "no_bedtime"


def test_the_list_of_ads_decides_at_noon_and_the_bedtime_at_night(home):
    conn, found = home
    tablet = found.devices["tablet"]
    said = check_matches_proxy(conn, tablet, "ad.doubleclick.net", NOON)
    assert said["steps"][-1] == {
        "stage": "lists", "outcome": "decided", "code": "list", "vars": {"category": categories.ADS_TRACKERS},
    }
    said = check_matches_proxy(conn, tablet, "ad.doubleclick.net", EVENING)
    assert said["steps"][-1]["stage"] == "bedtime" and said["bedtime_until"] == "07:00"
    assert said["steps"][-1]["vars"] == {"start": "20:30", "end": "07:00"}


def test_an_allowed_website_shows_what_that_skipped(home):
    conn, found = home
    allowlist.add("doubleclick.net", "device", found.devices["tablet"], minutes=60)
    said = check_matches_proxy(conn, found.devices["tablet"], "doubleclick.net")
    assert not said["blocked"]
    assert stages(said, "decided") == ["allowed"]
    assert step(said, "allowed")["vars"]["for"] == "device" and step(said, "allowed")["vars"]["until"]
    assert stages(said, "skipped") == ["own_blocks", "bedtime", "private_dns", "lists"]


def test_an_allowed_website_that_is_dangerous_stays_blocked_and_says_so(home):
    conn, found = home
    models.set_device_policy(conn, found.devices["tv"], allowed_domains=["danger.example"])
    said = check_matches_proxy(conn, found.devices["tv"], "danger.example", NOON)
    assert said["blocked"] and step(said, "allowed")["outcome"] == "passed"
    assert step(said, "allowed")["code"] == "allowed" and said["steps"][-1]["stage"] == "danger_list"


def test_the_first_stages_name_themselves(home):
    conn, found = home
    device = found.devices["tablet"]
    models.set_device_policy(conn, device, internet_enabled=False)
    said = check_matches_proxy(conn, device, "school.example", NOON)
    assert said["steps"][-1] == {"stage": "paused", "outcome": "decided", "code": "paused", "vars": {"until": None}}
    # Help stays open and is not told what comes after it.
    said = check_matches_proxy(conn, device, "988lifeline.org", NOON)
    assert stages(said) == ["wifi_calling", "blocked", "waiting", "help"] and stages(said, "decided") == ["help"]
    # A phone's own test of the Wi-Fi: paused, and open all the same.
    said = check_matches_proxy(conn, device, "captive.apple.com", NOON)
    assert not said["blocked"] and step(said, "paused")["code"] == "paused"
    assert said["steps"][-1] == {"stage": "wifi_test", "outcome": "decided", "code": "wifi_test", "vars": {}}
    models.set_device_authorization(conn, device, 2)
    said = check_matches_proxy(conn, device, "school.example", NOON)
    assert stages(said) == ["wifi_calling", "blocked"]


def test_a_redirect_to_a_blocked_website_is_the_last_step(home, monkeypatch):
    conn, found = home

    def outside(payload):
        request = DNSRecord.parse(payload)
        reply = request.reply()
        reply.add_answer(RR(request.q.qname, QTYPE.CNAME, rdata=CNAME("ad.doubleclick.net"), ttl=60))
        reply.add_answer(RR("ad.doubleclick.net", QTYPE.A, rdata=A("203.0.113.10"), ttl=60))
        return reply.pack()

    monkeypatch.setattr(services.dns_proxy, "_forward", outside)
    said = check_matches_proxy(conn, found.devices["phone"], "photos.example", NOON)
    assert said["blocked"] and stages(said) == [*STAGES, "redirect"] and stages(said, "decided") == ["redirect"]
    assert said["steps"][-1]["vars"] == {"category": categories.ADS_TRACKERS, "domain": "ad.doubleclick.net"}


# --- one clock --------------------------------------------------------------------

def test_every_step_goes_by_the_time_that_was_asked_about(client, home, auth_headers):
    """An allowance that ends at 9 PM is over at 10 PM, and so is a guest pass and a pause."""
    conn, found = home
    nine = NOON.replace(hour=21)
    until = nine.astimezone(timezone.utc).isoformat()

    def at(time, device, domain="doubleclick.net"):
        conn.commit()
        with clock_at(NOON):
            answer = client.get(
                "/dns/check", params={"domain": domain, "device_id": device, "trace": 1, "at": time},
                headers=auth_headers,
            )
        assert answer.status_code == 200, answer.text
        return answer.json()

    phone = found.devices["phone"]  # no bedtime
    allowlist.add("doubleclick.net", "device", phone, minutes=5)
    conn.execute("UPDATE dns_allowlist SET expires_at = ?", (until,))
    conn.commit()
    allowlist.invalidate()
    assert not at("20:59", phone)["blocked"]
    late = at("22:00", phone)
    assert late["blocked"] and late["steps"][-1]["stage"] == "lists" and late["at"] == "22:00"
    assert step(late, "allowed")["code"] is None

    models.set_device_policy(conn, phone, internet_enabled=True)
    conn.execute("UPDATE device_policies SET paused_until = ? WHERE device_id = ?", (until, phone))
    assert at("20:59", phone, "school.example")["steps"][-1]["code"] == "paused"
    assert not at("22:00", phone, "school.example")["blocked"]

    models.set_settings(conn, {"quarantine_mode": "block"})
    guest = found.devices["tv"]
    conn.execute(
        "INSERT INTO device_quarantine (device_id, quarantined, quarantined_at, guest_pass_until) VALUES (?, 1, ?, ?)",
        (guest, "2026-03-01T00:00:00+00:00", until),
    )
    conn.commit()
    assert quarantine.is_quarantined(conn, guest, nine + timedelta(hours=1))
    assert not at("20:59", guest, "school.example")["blocked"]
    assert at("22:00", guest, "school.example")["steps"][-1]["stage"] == "waiting"


@pytest.mark.parametrize("time", ["24:00", "9:00", "21:60", "21:00:00", "21:00Z", "now", "", "1２:00"])
def test_a_time_that_is_none_is_refused(client, patched_db, auth_headers, time):
    answer = client.get("/dns/check", params={"domain": "school.example", "at": time}, headers=auth_headers)
    assert answer.status_code == 422


def test_without_trace_nothing_is_added(client, patched_db, auth_headers):
    said = client.get("/dns/check", params={"domain": "school.example"}, headers=auth_headers).json()
    assert "steps" not in said and "at" not in said


# --- features ----------------------------------------------------------------------

def test_a_feature_stands_at_its_place_and_never_opens_a_dangerous_website(home, monkeypatch):
    conn, found = home
    tablet = found.devices["tablet"]
    until = "2026-03-11T19:30:00+00:00"

    def dinner(ctx):
        return Decision(BLOCK, categories.POLICY, "dinner time", "dinner", code="dinner", vars={"until": until})

    plant(monkeypatch, conn, "dinner_test", DNS=DnsHooks(before_pause=dinner))
    said = check_matches_proxy(conn, tablet, "school.example", NOON)
    assert stages(said) == ["wifi_calling", "blocked", "waiting", "help", "dinner_test"]
    assert said["steps"][-1]["vars"] == {"until": "2026-03-11T12:30:00-07:00"}, "on the household's own clock"
    said = check_matches_proxy(conn, tablet, "captive.apple.com", NOON)
    assert not said["blocked"] and step(said, "dinner_test")["code"] == "dinner", "a phone keeps the Wi-Fi"
    assert not check_matches_proxy(conn, tablet, "988lifeline.org", NOON)["blocked"]

    everything = Decision(code="opened_test")
    plant(monkeypatch, conn, "dinner_test", DNS=DnsHooks(
        before_pause=lambda ctx: everything if ctx.domain.startswith("a.") else None,
        quiet_time=lambda ctx: everything if ctx.domain.startswith("b.") else None,
        before_lists=lambda ctx: everything if ctx.domain.startswith("c.") else None,
        skip_match=lambda ctx, match: True,
    ))
    for place in "abc":
        said = check_matches_proxy(conn, tablet, f"{place}.danger.example", NOON)
        assert said["blocked"] and said["steps"][-1]["stage"] == "danger_list"
        said = check_matches_proxy(conn, tablet, f"{place}.doubleclick.net", NOON)
        assert not said["blocked"] and said["steps"][-1]["stage"] == "dinner_test"
    assert check_matches_proxy(conn, tablet, "danger.example", NOON)["blocked"]
    said = check_matches_proxy(conn, tablet, "doubleclick.net", NOON)
    assert not said["blocked"] and any(s["code"] == "opened" for s in said["steps"])


# --- the check and the real filter, 5,000 times ---------------------------------------

DOMAINS = (
    "school.example", "ad.doubleclick.net", "danger.example", "x.danger.example", "www.google.com", "www.youtube.com",
    "988lifeline.org", "captive.apple.com", "dns.google", "mask.icloud.com", "games.example", "chat.games.example",
    "printer.lan", "epdg.epc.mnc260.mcc310.pub.3gppnetwork.org",
)


def _shake(conn, dice, devices, moment):
    """Another household: rules, allowances and choices thrown together at random."""
    conn.execute("DELETE FROM dns_allowlist")
    conn.execute("DELETE FROM device_quarantine")
    conn.execute("DELETE FROM device_safesearch_overrides")
    for device in devices:
        models.set_device_authorization(conn, device, dice.choices((0, 1, 2), (2, 8, 1))[0])
        clock = dice.choice((None, ("20:30", "07:00"), ("13:00", "14:00"), ("00:30", "06:00")))
        models.set_device_policy(
            conn, device, internet_enabled=dice.random() > 0.1,
            blocked_domains=dice.choice(([], ["games.example"], ["youtube.com"])),
            allowed_domains=dice.choice(([], ["doubleclick.net"], ["chat.games.example", "danger.example"])),
            block_start=clock and clock[0], block_end=clock and clock[1],
        )
        paused = dice.choice((None, None, None, PAUSE_FOREVER, _iso(moment, dice)))
        conn.execute("UPDATE device_policies SET paused_until = ? WHERE device_id = ?", (paused, device))
        if dice.random() < 0.2:
            conn.execute(
                "INSERT INTO device_quarantine (device_id, quarantined, quarantined_at, guest_pass_until)"
                " VALUES (?, 1, '2026-03-01T00:00:00+00:00', ?)", (device, dice.choice((None, _iso(moment, dice)))),
            )
        if dice.random() < 0.3:
            conn.execute(
                "INSERT INTO device_safesearch_overrides VALUES (?, ?, ?)",
                (device, dice.choice((None, 0, 1)), dice.choice((None, "off", "moderate", "strict"))),
            )
    for _ in range(dice.randrange(4)):
        whose = dice.choice((None, *devices))
        conn.execute(
            "INSERT OR IGNORE INTO dns_allowlist (domain, scope, device_id, expires_at, threat_confirmed, note, created_at)"
            " VALUES (?, ?, ?, ?, ?, NULL, '2026-01-01')",
            (dice.choice(("doubleclick.net", "danger.example", "games.example", "dns.google")),
             "device" if whose else "household", whose, dice.choice((None, _iso(moment, dice))), dice.random() < 0.4),
        )
    models.set_settings(conn, {
        "quarantine_mode": dice.choice(("off", "block", "guest_limited")),
        "safesearch_enabled": dice.choice(("0", "1")), "youtube_restricted": dice.choice(("off", "moderate")),
        "block_public_doh": dice.choice(("true", "false")), "block_bypass_canaries": dice.choice(("true", "false")),
    })
    conn.commit()
    allowlist.invalidate()


def _iso(moment, dice):
    return (moment + timedelta(minutes=dice.randint(-90, 90))).astimezone(timezone.utc).isoformat()


def test_the_check_and_the_real_filter_agree_in_5000_random_homes(home, monkeypatch):
    conn, found = home
    dice = random.Random(20261223)
    devices = list(found.devices.values())
    proxy = services.dns_proxy
    proxy.async_logs = True
    monkeypatch.setattr(proxy, "_record", lambda *_: None)  # the answers count here, not the history
    asked = blocked = 0
    decided: set[str] = set()
    while asked < 5000:
        moment = NOON.replace(hour=dice.randrange(24), minute=dice.randrange(60)) + timedelta(days=dice.randrange(7))
        _shake(conn, dice, devices, moment)
        for _ in range(40):
            said = check_matches_proxy(conn, dice.choice((*devices, None)), dice.choice(DOMAINS), moment)
            asked += 1
            blocked += said["blocked"]
            decided |= {step["stage"] for step in said["steps"] if step["outcome"] == "decided"}
    assert 1000 < blocked < 4000, "the homes are a fair mix"
    assert decided == {*STAGES, "wifi_test"}, "every stage had its turn"


def test_the_helper_notices_a_difference(home, monkeypatch):
    conn, found = home
    monkeypatch.setattr(services.dns_proxy, "_process", lambda payload, _address: DNSRecord.parse(payload).reply().pack())
    with pytest.raises(AssertionError):
        check_matches_proxy(conn, found.devices["tablet"], "doubleclick.net", NIGHT)


def test_one_question_as_a_device_asks_it(home):
    conn, found = home
    reply = ask(services.dns_proxy, found.addresses["phone"], "school.example")
    assert str(reply.rr[0].rdata) == "203.0.113.10"


def test_the_dashboard_has_words_for_every_step():
    page = (Path(__file__).resolve().parent.parent / "frontend/src/components/DecisionSteps.jsx").read_text("utf-8")
    assert [stage for stage in (*STAGES, "wifi_test", "redirect") if f"\n  {stage}: (" not in page] == []
