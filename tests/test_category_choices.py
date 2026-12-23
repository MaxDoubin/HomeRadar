"""What to block for the home, a person and a device: the fan-out and who wins."""
from __future__ import annotations

import asyncio
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from dnslib import RCODE
from fastapi.testclient import TestClient

from backend import category_choices, config, family, main, services
from backend.db import models
from backend.dns import categories as cat
from backend.dns import category_lists as lists
from backend.dns import proxy as proxy_module
from backend.dns.blocklists import BlocklistManager
from backend.wake import Wake
from tests.test_dns_categories import _ask, _enable, manager, wired  # noqa: F401 (fixtures)
from tests.test_family import _device, _person


@pytest.fixture
def lists_ready(monkeypatch, manager, tmp_path):  # noqa: F811
    """The app's own objects, with built-in lists only and nothing downloaded."""
    monkeypatch.setattr(services, "categories", manager)
    monkeypatch.setattr(services, "blocklists", BlocklistManager(tmp_path / "bl.txt"))
    monkeypatch.setattr(services, "dns_proxy", None)
    return manager


@pytest.fixture
def home(client, auth_headers, patched_db, lists_ready):
    return Home(client, auth_headers, patched_db)


class Home:
    def __init__(self, client, headers, db):
        self.client, self.headers, self.db = client, headers, db

    def device(self, n, person=None):
        device_id = _device(self.db, mac=f"AA:BB:CC:00:00:{n:02X}", ip=f"10.0.0.{n}")
        if person:
            self.give(person, *self.devices_of(person), device_id)
        return device_id

    def person(self, name, *device_ids):
        person = _person(self.client, self.headers, name)["id"]
        if device_ids:
            self.give(person, *device_ids)
        return person

    def devices_of(self, person):
        return self.client.get(f"/people/{person}").json()["device_ids"]

    def give(self, person, *device_ids):
        reply = self.client.put(
            f"/people/{person}/devices", json={"device_ids": list(device_ids)}, headers=self.headers
        )
        assert reply.status_code == 200, reply.text

    def choose(self, person, **choices):
        reply = self.client.put(
            f"/people/{person}/categories", json={"choices": choices}, headers=self.headers
        )
        assert reply.status_code == 200, reply.text
        return reply.json()

    def choose_device(self, device, category, mode):
        reply = self.client.put(
            f"/devices/{device}/dns/categories/{category}", json={"mode": mode}, headers=self.headers
        )
        assert reply.status_code == 200, reply.text

    def modes(self, device):
        """What the DNS proxy will read for this device."""
        with models.get_conn(self.db) as conn:
            return lists.device_modes(conn, device)

    def shown(self, device, category):
        rows = self.client.get(f"/devices/{device}/dns/categories").json()["categories"]
        return next(r for r in rows if r["id"] == category)

    def rows(self, table):
        with models.get_conn(self.db) as conn:
            return [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")]  # noqa: S608


# --- the fan-out ----------------------------------------------------------------------

def test_a_persons_choice_reaches_every_device_they_have(home):
    phone, tablet, other = home.device(1), home.device(2), home.device(3)
    mia = home.person("Mia", phone, tablet)
    body = home.choose(mia, social="on", ads_trackers="off")
    assert home.modes(phone) == home.modes(tablet) == {"social": "on", "ads_trackers": "off"}
    assert home.modes(other) == {}
    assert body["person"]["category_choices"] == {"social": "on", "ads_trackers": "off"}
    assert body["person"]["blocked_categories"] == ["social"]
    assert body["device_choices"] == []
    # It is not presented as something the device chose for itself.
    assert home.shown(phone, "social")["mode"] == "inherit"
    assert home.shown(phone, "social")["effective_enabled"] is True


def test_a_device_added_later_gets_the_choice_and_loses_it_when_removed(home):
    mia = home.person("Mia")
    home.choose(mia, gaming="on")
    console = home.device(1, person=mia)
    assert home.modes(console) == {"gaming": "on"}
    home.give(mia)
    assert home.modes(console) == {}
    assert home.rows("device_category_person") == []


def test_moving_a_device_swaps_one_persons_choices_for_the_others(home):
    tablet = home.device(1)
    mia, leo = home.person("Mia", tablet), home.person("Leo")
    home.choose(mia, social="on", gaming="on")
    home.choose(leo, streaming="on", gaming="off")
    home.give(leo, tablet)
    assert home.modes(tablet) == {"streaming": "on", "gaming": "off"}
    assert home.devices_of(mia) == []


def test_deleting_a_person_undoes_everything_and_restores_what_the_device_had(home):
    tablet, laptop = home.device(1), home.device(2)
    home.choose_device(tablet, "social", "off")
    mia = home.person("Mia", tablet, laptop)
    home.choose(mia, social="on", adult="on")
    assert home.modes(tablet) == {"social": "on", "adult": "on"}
    assert home.client.delete(f"/people/{mia}", headers=home.headers).status_code == 200
    assert home.modes(tablet) == {"social": "off"}
    assert home.modes(laptop) == {}
    assert home.rows("person_category_choices") == home.rows("device_category_person") == []


def test_back_to_same_as_home_removes_what_the_person_wrote(home):
    tablet, laptop = home.device(1), home.device(2)
    home.choose_device(tablet, "social", "off")
    mia = home.person("Mia", tablet, laptop)
    home.choose(mia, social="on")
    home.choose(mia, social="inherit")
    assert home.modes(tablet) == {"social": "off"} and home.modes(laptop) == {}


# --- the later choice wins ------------------------------------------------------------

def test_a_later_device_choice_wins_and_survives_other_changes(home):
    tablet, laptop = home.device(1), home.device(2)
    mia = home.person("Mia", tablet, laptop)
    home.choose(mia, social="on")
    home.choose_device(tablet, "social", "off")
    assert home.modes(tablet) == {"social": "off"} and home.modes(laptop) == {"social": "on"}

    # A pause, another category and saving the same devices again must not undo it.
    home.client.post(f"/people/{mia}/pause", json={"duration": "1h"}, headers=home.headers)
    home.client.delete(f"/people/{mia}/pause", headers=home.headers)
    home.choose(mia, gaming="on")
    home.give(mia, tablet, laptop)
    assert home.modes(tablet) == {"social": "off", "gaming": "on"}

    body = home.client.get(f"/people/{mia}/categories").json()
    assert [(c["device_id"], c["category"], c["mode"]) for c in body["device_choices"]] == [
        (tablet, "social", "off")
    ]


def test_choosing_again_for_the_person_is_later_still(home):
    tablet = home.device(1)
    mia = home.person("Mia", tablet)
    home.choose(mia, social="on")
    home.choose_device(tablet, "social", "off")
    # Sending the same choice again is "use Mia's choice on every device".
    assert home.choose(mia, social="on")["device_choices"] == []
    assert home.modes(tablet) == {"social": "on"}


def test_a_device_goes_back_to_its_person_then_to_the_home(home):
    tablet = home.device(1)
    mia = home.person("Mia", tablet)
    home.choose(mia, social="on")
    home.choose_device(tablet, "social", "off")
    home.choose_device(tablet, "social", "inherit")
    assert home.modes(tablet) == {"social": "on"}
    assert home.shown(tablet, "social")["mode"] == "inherit"
    # The device's own choice was forgotten, so it does not come back later.
    home.give(mia)
    assert home.modes(tablet) == {}


def test_changing_the_persons_choice_keeps_the_devices_original_choice_in_reserve(home):
    tablet = home.device(1)
    home.choose_device(tablet, "gaming", "off")
    mia = home.person("Mia", tablet)
    for mode in ("on", "off", "on"):
        home.choose(mia, gaming=mode)
        assert home.modes(tablet) == {"gaming": mode}
    home.give(mia)
    assert home.modes(tablet) == {"gaming": "off"}


def test_choosing_categories_never_lifts_a_pause_or_bedtime_on_one_device(home):
    tablet = home.device(1)
    mia = home.person("Mia", tablet)
    home.client.post(f"/devices/{tablet}/pause", json={"duration": "1h"}, headers=home.headers)
    with models.get_conn(home.db) as conn:
        before = dict(models.get_device_policy(conn, tablet))
    home.choose(mia, social="on")
    with models.get_conn(home.db) as conn:
        assert dict(models.get_device_policy(conn, tablet)) == before


# --- what is refused ------------------------------------------------------------------

@pytest.mark.parametrize("body", [
    {"choices": {"knitting": "on"}},
    {"choices": {"social": "maybe"}},
    {"choices": {"threat": "off"}},
    {"choices": {}},
    {},
    {"choices": {f"c{i}": "on" for i in range(50)}},
    {"choices": ["social"]},
])
def test_bad_choices_are_refused_and_nothing_is_saved(home, body):
    tablet = home.device(1)
    mia = home.person("Mia", tablet)
    reply = home.client.put(f"/people/{mia}/categories", json=body, headers=home.headers)
    assert reply.status_code == 422
    assert home.rows("person_category_choices") == [] and home.modes(tablet) == {}


def test_unknown_person_and_missing_token(home):
    mia = home.person("Mia")
    body = {"choices": {"social": "on"}}
    assert home.client.get("/people/999/categories").status_code == 404
    assert home.client.put("/people/999/categories", json=body, headers=home.headers).status_code == 404
    assert home.client.put(f"/people/{mia}/categories", json=body).status_code == 401
    assert home.client.get(f"/people/{2**70}/categories").status_code == 422


def test_demo_visitors_can_look_but_not_choose(home, monkeypatch):
    mia = home.person("Mia", home.device(1))
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    visitor = TestClient(home.client.app, client=("198.51.100.7", 40000))
    assert visitor.get(f"/people/{mia}/categories").status_code == 200
    refused = visitor.put(f"/people/{mia}/categories", json={"choices": {"social": "on"}})
    assert refused.status_code == 403 and "public demo" in refused.json()["detail"]
    assert home.rows("person_category_choices") == []


def test_the_demo_household_shows_age_presets_on_the_right_devices(home):
    from backend.insights import demo_household

    with models.get_conn(home.db) as conn:
        demo_household.seed_household_activity(conn, seed=1)
        people = {
            r["name"]: category_choices.person_modes(conn, r["id"])
            for r in conn.execute("SELECT id, name FROM people").fetchall()
        }
        owned = conn.execute(
            "SELECT id FROM devices WHERE person_id = (SELECT id FROM people WHERE name = 'Leo')"
        ).fetchall()
        for row in owned:
            assert lists.device_modes(conn, row["id"]) == people["Leo"]
    assert owned and set(people["Leo"]) == set(category_choices.PRESETS["young_child"])
    assert set(people["Sofia"]) == set(category_choices.PRESETS["teen"])
    assert people["Mom"] == {}


def test_a_device_with_its_own_choice_joins_a_person_and_gets_it_back_on_leaving(home):
    tablet = home.device(1)
    home.choose_device(tablet, "social", "off")
    mia = home.person("Mia")
    home.choose(mia, social="on")
    for _ in range(2):  # joining is the later choice; saving the same list again changes nothing
        home.give(mia, tablet)
        assert home.modes(tablet) == {"social": "on"}
    home.give(mia)
    assert home.modes(tablet) == {"social": "off"}


@pytest.mark.parametrize("person_mode, device_mode, preset", [("off", "on", "on"), ("on", "off", "inherit")])
def test_undoing_a_preset_gives_a_device_its_own_choice_back(home, person_mode, device_mode, preset):
    tablet, phone = home.device(1), home.device(2)
    mia = home.person("Mia", tablet, phone)
    home.choose(mia, social=person_mode)
    home.choose_device(tablet, "social", device_mode)
    before = home.client.get(f"/people/{mia}/categories").json()["device_choices"]

    undo = home.choose(mia, social=preset, adult="on")["undo"]
    assert undo == {
        "choices": {"social": person_mode, "adult": "inherit"},
        "device_choices": [{"device_id": tablet, "category": "social", "mode": device_mode}],
    }
    reply = home.client.put(f"/people/{mia}/categories", json=undo, headers=home.headers)
    assert reply.status_code == 200, reply.text
    assert reply.json()["device_choices"] == before
    assert home.modes(tablet) == {"social": device_mode}
    assert home.modes(phone) == {"social": person_mode}


def test_an_undo_only_touches_this_persons_devices_and_the_changed_kinds(home):
    tablet, dads = home.device(1), home.device(2)
    mia = home.person("Mia", tablet)
    reply = home.client.put(
        f"/people/{mia}/categories", headers=home.headers, json={
            "choices": {"social": "on"},
            "device_choices": [
                {"device_id": dads, "category": "social", "mode": "off"},
                {"device_id": tablet, "category": "gaming", "mode": "on"},
            ],
        },
    )
    assert reply.status_code == 200, reply.text
    assert home.modes(dads) == {}
    assert home.modes(tablet) == {"social": "on"}


def test_two_browsers_changing_different_home_switches_both_keep_their_change(home, monkeypatch):
    """Both requests are held between reading the switches and writing them back."""
    both_read = threading.Barrier(2)
    real = lists.household_choices

    def slow(settings):
        choices = real(settings)
        try:
            both_read.wait(timeout=0.4)  # with the lock held, the second one can't get here
        except threading.BrokenBarrierError:
            pass
        return choices

    monkeypatch.setattr(lists, "household_choices", slow)
    codes = []

    def switch_on(category):
        codes.append(home.client.post(
            f"/dns/categories/{category}", json={"enabled": True}, headers=home.headers
        ).status_code)

    threads = [threading.Thread(target=switch_on, args=(c,)) for c in ("adult", "gambling")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    monkeypatch.setattr(lists, "household_choices", real)
    with models.get_conn(home.db) as conn:
        choices = lists.household_choices(models.get_settings(conn))
    assert codes == [200, 200]
    assert (choices["adult"], choices["gambling"]) == (True, True)


# --- fetching a list as soon as it is needed --------------------------------------------

@pytest.fixture
def wakes(monkeypatch):
    calls = []
    monkeypatch.setattr(services, "list_downloads", SimpleNamespace(wake=lambda: calls.append(1)))
    return calls


def test_blocking_something_without_its_list_starts_the_download(home, wakes, monkeypatch):
    tablet = home.device(1)
    mia = home.person("Mia", tablet)
    home.choose(mia, adult="on")
    home.choose_device(tablet, "gambling", "on")
    home.client.post("/dns/categories/social", json={"enabled": True}, headers=home.headers)
    assert len(wakes) == 3
    home.choose(mia, adult="off")  # allowing needs no list
    assert len(wakes) == 3

    monkeypatch.setattr(lists, "_download", lambda url, **kw: "0.0.0.0 bad.example\n")
    monkeypatch.setattr(config, "BLOCKLIST_URLS", [])
    services.categories.update()
    home.choose(mia, gambling="on")
    assert len(wakes) == 3  # everything is here already


def test_the_download_loop_does_not_wait_for_its_hourly_turn(monkeypatch):
    monkeypatch.setattr(services, "list_downloads", Wake())
    monkeypatch.setattr(main.blocklist_schedule, "STARTUP_DELAY_SECONDS", 3600)
    monkeypatch.setattr(main.blocklist_schedule, "WAKE_SETTLE_SECONDS", 0)
    ran = threading.Event()
    monkeypatch.setattr(main, "_blocklist_refresh_sync", lambda: ran.set())

    async def scenario():
        task = asyncio.create_task(main._blocklist_loop())
        await asyncio.sleep(0.05)
        assert not ran.is_set()
        await asyncio.to_thread(services.list_downloads.wake)  # as a request handler does
        woken = await asyncio.to_thread(ran.wait, 10)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return woken

    assert asyncio.run(scenario())
    services.list_downloads.wake()  # after shutdown it is simply ignored


def test_a_wake_during_a_download_is_not_lost():
    async def scenario():
        wake = Wake()
        assert await wake.sleep(0) is False
        wake.wake()
        await asyncio.sleep(0)
        assert await asyncio.wait_for(wake.sleep(3600), 10) is True
        return await wake.sleep(0)

    assert asyncio.run(scenario()) is False


def test_a_person_without_devices_still_gets_their_list(home):
    home.choose(home.person("Mia"), gambling="on")
    with models.get_conn(home.db) as conn:
        assert cat.GAMBLING in services.categories.wanted(conn)


def test_person_and_device_screens_know_how_complete_each_list_is(home):
    tablet = home.device(1)
    mia = home.person("Mia", tablet)
    rows = home.client.get(f"/people/{mia}/categories").json()["categories"]
    states = {r["id"]: r["list_state"] for r in rows}
    assert (states["threat"], states["adult"], states["gaming"]) == ("not_downloaded", "starter", "built_in")
    assert home.shown(tablet, "adult")["list_state"] == "starter"


# --- presets ---------------------------------------------------------------------------

def test_presets_are_listed_and_only_name_things_a_parent_can_change(home):
    body = home.client.get(f"/people/{home.person('Mia')}/categories").json()
    assert {p["id"]: p["blocks"] for p in body["presets"]} == {
        "young_child": ["ads_trackers", "adult", "gambling", "social"],
        "teen": ["adult", "gambling"], "adult": [],
    }
    for blocks in category_choices.PRESETS.values():
        assert set(blocks) <= set(category_choices.CHOICES)
    assert cat.THREAT not in category_choices.CHOICES


# --- the real decision -------------------------------------------------------------------

def _seed_mia(db, category="social", mode="on"):
    with models.get_conn(db) as conn:
        device = models.upsert_device(conn, mac="AA:00:00:00:00:01", ip="10.0.0.9", hostname=None, vendor=None)
        mia = conn.execute(
            "INSERT INTO people (name, role, created_at, updated_at) VALUES ('Mia', 'kid', '', '')"
        ).lastrowid
        family.assign_devices(conn, mia, [device])
        family.set_person_categories(conn, mia, {category: mode})
    return device, mia


def test_a_persons_choice_reaches_decide_through_the_cached_context(wired, patched_db, monkeypatch):  # noqa: F811
    seen = []
    real = proxy_module.decide
    monkeypatch.setattr(proxy_module, "decide", lambda ctx: seen.append(ctx) or real(ctx))
    _seed_mia(patched_db)
    assert _ask(wired, "www.instagram.com").header.rcode == RCODE.NXDOMAIN
    assert seen[-1].category_modes == {"social": "on"}
    # Someone else at home is not affected.
    assert _ask(wired, "www.instagram.com", ip="10.0.0.77").header.rcode == RCODE.NOERROR


def test_a_person_can_be_allowed_what_the_home_blocks(wired, patched_db):  # noqa: F811
    _enable(patched_db, "gaming")
    _seed_mia(patched_db, "gaming", "off")
    assert _ask(wired, "store.steampowered.com").header.rcode == RCODE.NOERROR
    assert _ask(wired, "store.steampowered.com", ip="10.0.0.77").header.rcode == RCODE.NXDOMAIN


def test_lookups_do_not_query_the_choices_again(wired, patched_db, monkeypatch):  # noqa: F811
    _seed_mia(patched_db)
    reads = []
    real = lists.device_modes
    monkeypatch.setattr(lists, "device_modes", lambda *a: reads.append(1) or real(*a))
    _ask(wired, "www.instagram.com")
    after_first = len(reads)
    for i in range(20):
        _ask(wired, f"img{i}.instagram.com")
    assert len(reads) == after_first


def test_a_persons_category_list_gets_downloaded(patched_db, manager):  # noqa: F811
    _seed_mia(patched_db, "gambling")
    with models.get_conn(patched_db) as conn:
        assert cat.GAMBLING in manager.wanted(conn)


# --- the website check --------------------------------------------------------------------

def _check(home, domain, device=None):
    params = {"domain": domain, **({"device_id": device} if device else {})}
    return home.client.get("/dns/check", params=params).json()


def test_the_website_check_names_the_category_and_whose_choice_it_was(home):
    tablet = home.device(1)
    mia = home.person("Mia", tablet)
    assert _check(home, "instagram.com", tablet)["blocked"] is False

    home.choose(mia, social="on")
    result = _check(home, "instagram.com", tablet)
    assert (result["blocked"], result["category"]) == (True, "social")
    assert result["decided_by"] == {"scope": "person", "person_id": mia, "person_name": "Mia"}
    assert _check(home, "instagram.com")["blocked"] is False

    home.choose_device(tablet, "gaming", "on")
    assert _check(home, "roblox.com", tablet)["decided_by"]["scope"] == "device"

    _enable(home.db, "streaming")
    assert _check(home, "netflix.com", tablet)["decided_by"]["scope"] == "home"
    assert _check(home, "netflix.com")["decided_by"]["scope"] == "home"


def test_the_website_check_explains_an_exemption(home):
    tablet = home.device(1)
    mia = home.person("Mia", tablet)
    _enable(home.db, "streaming")
    home.choose(mia, streaming="off")
    result = _check(home, "netflix.com", tablet)
    assert result["blocked"] is False
    assert result["exempt"]["category"] == "streaming"
    assert result["exempt"]["decided_by"]["person_name"] == "Mia"
    assert result["exempt"]["blocked_for"]["scope"] == "home"
    assert _check(home, "example.org", tablet)["exempt"] is None


def test_the_website_check_explains_a_device_that_may_do_what_its_owner_may_not(home):
    tablet = home.device(1)
    mia = home.person("Mia", tablet)
    home.choose(mia, gambling="on")
    home.choose_device(tablet, "gambling", "off")
    result = _check(home, "bet365.com", tablet)
    assert result["blocked"] is False
    assert result["exempt"]["category"] == "gambling"
    assert result["exempt"]["decided_by"]["scope"] == "device"
    assert result["exempt"]["blocked_for"] == {"scope": "person", "person_id": mia, "person_name": "Mia"}
    # The home blocks it too, and the owner's choice is still the nearer one.
    _enable(home.db, "gambling")
    assert _check(home, "bet365.com", tablet)["exempt"]["blocked_for"]["scope"] == "person"
    home.choose(mia, gambling="inherit")
    assert _check(home, "bet365.com", tablet)["exempt"]["blocked_for"]["scope"] == "home"


def test_the_website_check_says_when_bedtime_ends(home):
    tablet = home.device(1)
    now = datetime.now(timezone.utc)
    start, end = now - timedelta(hours=1), now + timedelta(hours=1)
    with models.get_conn(home.db) as conn:
        models.set_settings(conn, {"household_timezone": "UTC"})
        conn.execute(
            """INSERT INTO device_policies (device_id, internet_enabled, block_start, block_end, updated_at)
               VALUES (?, 1, ?, ?, '')""", (tablet, start.strftime("%H:%M"), end.strftime("%H:%M")),
        )
    result = _check(home, "example.org", tablet)
    assert (result["blocked"], result["source_list"]) == (True, "device schedule")
    assert result["bedtime_until"] == end.strftime("%H:%M")
    assert _check(home, "example.org")["bedtime_until"] is None


def test_malware_is_nobodys_choice(home, monkeypatch, tmp_path):
    monkeypatch.setattr(lists, "_download", lambda url, **kw: "0.0.0.0 bad.example\n")
    services.categories.update([cat.THREAT])
    result = _check(home, "bad.example")
    assert result["decided_by"]["scope"] == "always" and result["needs_confirm"] is True


def test_every_screen_says_whether_anything_is_really_blocked(home, monkeypatch):
    tablet = home.device(1)
    mia = home.person("Mia", tablet)
    paths = ("/dns/check?domain=example.org", "/dns/categories", f"/people/{mia}/categories",
             f"/devices/{tablet}/dns/categories")

    def answers():
        return {home.client.get(path).json()["protection_on"] for path in paths}

    assert answers() == {False}
    running = SimpleNamespace(failure=None, block_sources=list)
    monkeypatch.setattr(services, "dns_proxy", running)
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    assert answers() == {True}
    running.failure = "port 53 is taken"
    assert answers() == {False}


def test_the_outside_connections_list_names_the_category_lists(home, monkeypatch):
    """Exactly the lists that are really downloaded, each with its own address."""
    def lists():
        body = home.client.get("/privacy/connections", headers=home.headers).json()
        return {c["id"]: c for c in body["connections"] if c["id"].startswith("category-")}

    before = lists()
    assert "category-threat-1" in before and not any("adult" in name for name in before)
    # The home does not block it, but a person does: that is enough for a download.
    home.choose(home.person("Mia", home.device(1)), adult="on")
    with models.get_conn(home.db) as conn:
        assert cat.ADULT in services.categories.wanted(conn)
    entry = lists()["category-adult-1"]
    assert entry["enabled"] is True and entry["last_used_at"] is None
    assert entry["destination"].startswith("https://raw.githubusercontent.com/")
    monkeypatch.setattr(config, "LIST_DOWNLOADS", False)
    assert not any(c["enabled"] for c in lists().values())


# --- overview numbers and history -----------------------------------------------------------

def _overview(home, category):
    body = home.client.get("/dns/categories").json()
    return body, next(c for c in body["categories"] if c["id"] == category)


def test_the_overview_separates_devices_from_people(home):
    a, b, c = home.device(1), home.device(2), home.device(3)
    mia = home.person("Mia", a, b)
    home.choose(mia, social="on")
    home.choose_device(c, "social", "off")
    body, social = _overview(home, "social")
    assert social["device_overrides_count"] == 1 and social["people_count"] == 1
    assert social["people"] == [{"person_id": mia, "name": "Mia", "mode": "on"}]
    assert body["protection_on"] is False


def test_the_overview_counts_only_the_last_24_hours(home):
    now = datetime.now(timezone.utc)
    with models.get_conn(home.db) as conn:
        for hours, blocked in ((1, 1), (23, 1), (25, 1), (2, 0)):
            conn.execute(
                """INSERT INTO traffic_logs (domain, was_blocked, block_category, created_at)
                   VALUES ('bet365.com', ?, 'gambling', ?)""",
                (blocked, (now - timedelta(hours=hours)).isoformat()),
            )
    assert _overview(home, "gambling")[1]["blocked_24h"] == 2


def test_the_overview_reads_only_the_last_day_of_the_log(home, monkeypatch):
    """The blocked index would make it read every blocked row of the last month."""
    plans = []
    from backend.api import category_routes
    real = category_routes.get_conn

    def traced():
        opened = real()
        conn = opened.__enter__()
        statements = []
        conn.set_trace_callback(statements.append)

        class Traced:
            def __enter__(self):
                return conn

            def __exit__(self, *exc):
                conn.set_trace_callback(None)
                for sql in statements:
                    if "traffic_logs" in sql:
                        plans.extend(r["detail"] for r in conn.execute("EXPLAIN QUERY PLAN " + sql))
                return opened.__exit__(*exc)

        return Traced()

    monkeypatch.setattr(category_routes, "get_conn", traced)
    home.client.get("/dns/categories")
    assert plans and all("idx_traffic_category_created" in p for p in plans if "traffic_logs" in p)


def test_the_family_card_knows_which_devices_differ(home):
    laptop, phone = home.device(1), home.device(2)
    sofia = home.person("Sofia", laptop, phone)
    home.choose(sofia, gambling="on")
    home.choose_device(laptop, "gambling", "off")
    home.choose_device(phone, "gambling", "on")  # its own choice, but the same result
    person = home.client.get(f"/people/{sofia}").json()
    assert [d["device_id"] for d in person["differing_devices"]] == [laptop]
    different = person["differing_devices"][0]
    # The naming fields let the dashboard say a made-up description in Spanish.
    assert different["device_name"] and different["device"]["display_name"] == different["device_name"]


def test_list_state_never_overstates_a_list(home, monkeypatch):
    states = {c["id"]: c["list_state"] for c in home.client.get("/dns/categories").json()["categories"]}
    assert states["threat"] == "not_downloaded"
    assert states["adult"] == states["social"] == "starter"
    assert states["gaming"] == states["streaming"] == "built_in"
    monkeypatch.setattr(lists, "_download", lambda url, **kw: "0.0.0.0 bad.example\n")
    services.categories.update([cat.THREAT, cat.ADULT])
    assert _overview(home, "threat")[1]["list_state"] == "ready"
    assert _overview(home, "adult")[1]["list_state"] == "ready"


def test_choices_are_written_to_the_timeline_once(home):
    tablet = home.device(1)
    mia = home.person("Mia", tablet)
    for _ in range(2):  # the second time nothing changes
        home.client.post("/dns/categories/gaming", json={"enabled": True}, headers=home.headers)
        home.choose_device(tablet, "gaming", "off")
        home.choose(mia, social="on")
    with models.get_conn(home.db) as conn:
        details = [r["detail"] for r in conn.execute(
            "SELECT detail FROM events WHERE event_type = 'protection_changed' ORDER BY id")]
    assert details[0] == "Gaming is now blocked for everyone at home"
    assert details[1].startswith("Gaming is now allowed for ")
    assert details[2] == "Social media is now blocked for Mia"
    assert len(details) == 3


# --- older databases -------------------------------------------------------------------------

def test_a_database_from_before_this_feature_keeps_its_device_choices(tmp_path):
    path = tmp_path / "old.db"
    models.init_db(path)
    with models.get_conn(path) as conn:
        device = models.upsert_device(conn, mac="AA:00:00:00:00:01", ip="10.0.0.9", hostname=None, vendor=None)
        conn.execute("INSERT INTO device_category_overrides VALUES (?, 'social', 'on')", (device,))
        conn.execute("DROP TABLE device_category_person")
        conn.execute("DROP TABLE person_category_choices")
    models.init_db(path)
    with models.get_conn(path) as conn:
        assert category_choices.own_modes(conn, device) == {"social": "on"}
        with pytest.raises(sqlite3.IntegrityError):  # only on or off can be stored
            conn.execute("INSERT INTO person_category_choices VALUES (1, 'social', 'maybe')")
