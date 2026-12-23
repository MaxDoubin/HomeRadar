"""Seed clearly-labeled simulated household activity for demonstrations.

Demo mode only. Adds a smart TV, a kid's tablet, a phone, a laptop, and (if the
inventory has none) a router, with 24 hours of DNS lookups (including real, well-known
tracking hosts from insights.trackers) and four lighter weeks before them, so that "since
the start" is more than today, and, only when the CISA catalog has never been downloaded,
stores a verbatim excerpt of it. Every simulated DNS row carries the same
``threat_reason`` marker so re-seeding replaces it instead of
duplicating it.

It also showcases the 2.0 features: three family profiles (Mom, Leo, Sofia)
with devices assigned, school-night/weekend bedtimes and age-based category
choices for the kids, a few
timeline events (``meta.simulated``), 24 hours of internet-health samples with
one short outage (``"simulated"`` in their JSON detail), and one household
allowlist entry (note starts with "Simulated"). All of it is replaced, never
duplicated, on re-seed.

Device health scores are not seeded. After the data is in, the normal exposure
audit and scorer run over the demo devices, so the tablet (three stopped malware
lookups) and the laptop (file sharing left on) lose points for real reasons and
the rest stay at 100.
"""
from __future__ import annotations

import ipaddress
import json
import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from backend import category_choices, family, features
from backend.activity import record_event
from backend.db import models
from backend.db.blockstats import SIMULATED_REASONS
from backend.dns import categories
from backend.dns.policy import WEEKEND_NIGHTS
from backend.insights.kev_sample import KEV_SAMPLE
from backend.insights.trackers import match_tracker

DEMO_MARKER = SIMULATED_REASONS[0]

# (domain, relative weight, blocked by Home Radar's blocklists)
_TV_DOMAINS = (
    ("log-ingestion.samsungacr.com", 26, False),
    ("acr-us.samsungacr.com", 14, False),
    ("config.samsungads.com", 10, True),
    ("ad.samsungadhub.com", 8, True),
    ("googleads.g.doubleclick.net", 9, True),
    ("ssl.google-analytics.com", 6, True),
    ("ichnaea.netflix.com", 7, False),
    ("www.netflix.com", 30, False),
    ("nflxvideo.net", 34, False),
    ("www.youtube.com", 24, False),
    ("googlevideo.com", 28, False),
    ("www.hulu.com", 9, False),
)
_TABLET_DOMAINS = (
    ("app-measurement.com", 20, False),
    ("googleads.g.doubleclick.net", 14, True),
    ("d.applovin.com", 12, True),
    ("config.unityads.unity3d.com", 10, True),
    ("t.appsflyer.com", 8, False),
    ("analytics.tiktok.com", 6, True),
    ("firebase-settings.crashlytics.com", 7, False),
    ("device-metrics-us.amazon.com", 9, False),
    ("aax.amazon-adsystem.com", 8, True),
    ("www.roblox.com", 30, False),
    ("www.youtube.com", 26, False),
    ("www.khanacademy.org", 18, False),
    ("www.minecraft.net", 14, False),
)
_PHONE_DOMAINS = (
    ("www.google.com", 30, False),
    ("mail.google.com", 18, False),
    ("www.instagram.com", 14, False),
    ("googleads.g.doubleclick.net", 8, True),
    ("app-measurement.com", 8, False),
)
_LAPTOP_DOMAINS = (
    ("classroom.google.com", 26, False),
    ("docs.google.com", 22, False),
    ("www.youtube.com", 20, False),
    ("open.spotify.com", 14, False),
    ("analytics.tiktok.com", 8, True),
    ("googleads.g.doubleclick.net", 8, True),
)

_ROUTER_JOINED_DAYS_AGO = 35
# Earlier days, within the default 30 days that lookups are kept.
_HISTORY_DAYS = 28
_HISTORY_SHARE = (0.25, 0.4)  # of a device's lookups today: quieter, so today stays readable

# 2.0 showcase: family profiles. (name, emoji, color, role, device keys,
# school-night bedtime, weekend bedtime). Adults get no schedule.
_PEOPLE = (
    ("Mom", "\U0001F469", "#7c3aed", "adult", ("phone",), None, None),
    ("Leo", "\U0001F996", "#16a34a", "kid", ("tablet",), ("20:30", "07:00"), ("21:30", "08:00")),
    ("Sofia", "\U0001F984", "#db2777", "teen", ("laptop",), ("22:00", "06:30"), ("23:30", "08:00")),
)
# The same starting points a parent can pick on the Family page.
_PRESETS = {"Leo": "young_child", "Sofia": "teen"}
SIMULATED_META = {"simulated": True}
_SIMULATED_LIKE = '%"simulated"%'
DEMO_ALLOW_DOMAIN = "khanacademy.org"
DEMO_ALLOW_NOTE = "Simulated demo entry: always allow homework help"
_THREAT_DOMAIN = "malware-test.homeradar-demo.invalid"
_HEALTH_STEP_MINUTES = 5
_OUTAGE_START_MINUTES_AGO = 6 * 60
_OUTAGE_SAMPLES = 3


@dataclass(frozen=True)
class _DemoDevice:
    key: str
    mac: str
    hostname: str
    vendor: str
    device_type: str
    last_octet: int
    domains: tuple[tuple[str, int, bool], ...]
    queries: int
    open_ports: tuple[int, ...] = ()
    joined_days_ago: float = 34  # when this simulated home first saw it


# Vendor names are the IEEE registry entries for each MAC prefix.
_DEVICES = (
    _DemoDevice(
        "tv", "8C:79:F5:5E:71:20", "Living room TV", "Samsung Electronics Co.,Ltd", "smart_tv",
        60, _TV_DOMAINS, 320,
    ),
    _DemoDevice(
        "tablet", "FC:A1:83:2B:9C:41", "Kids' tablet", "Amazon Technologies Inc.", "tablet",
        61, _TABLET_DOMAINS, 420,
    ),
    _DemoDevice(
        "phone", "3C:06:30:4A:11:52", "Mom's phone", "Apple, Inc.", "phone",
        62, _PHONE_DOMAINS, 90, joined_days_ago=33,
    ),
    _DemoDevice(
        "laptop", "F8:75:A4:6D:2E:13", "Sofia's laptop", "LCFC(HeFei) Electronics Technology co., ltd",
        "laptop", 63, _LAPTOP_DOMAINS, 140,
        # Windows file sharing left on: the real exposure audit turns this into a
        # finding, so the laptop's health score is not a flat 100.
        open_ports=(445,),
        joined_days_ago=190 / (24 * 60),  # the week's one new device, a few hours ago
    ),
)
_ROUTER = {"mac": "B0:C5:54:4C:21:01", "hostname": "Wi-Fi router", "vendor": "TP-Link"}


@dataclass(frozen=True)
class DemoHome:
    """The simulated household, for everything that fills it or plays in it."""

    people: dict[str, int]   # "Mom", "Leo", "Sofia" -> id
    devices: dict[str, int]  # "tv", "tablet", "phone", "laptop", "router" -> id
    now: datetime
    rng: random.Random


def demo_home(conn, now: datetime | None = None, rng: random.Random | None = None) -> DemoHome:
    """The simulated people and devices as they are now, at any time after the seeding.
    Whoever was removed since then is missing."""
    keys = {spec.mac: spec.key for spec in _DEVICES} | {_ROUTER["mac"]: "router"}
    names = {person[0] for person in _PEOPLE}
    return DemoHome(
        people={row["name"]: row["id"] for row in conn.execute("SELECT id, name FROM people") if row["name"] in names},
        devices={
            keys[row["mac"]]: row["id"]
            for row in conn.execute("SELECT id, mac FROM devices WHERE discovery_sources LIKE '%\"demo\"%'")
            if row["mac"] in keys
        },
        now=now or datetime.now(timezone.utc),
        rng=rng or random.Random(),  # nosec B311: made-up demo data, not security
    )


def _household_network(conn) -> ipaddress.IPv4Network:
    for row in conn.execute("SELECT ip FROM devices WHERE ip IS NOT NULL ORDER BY last_seen DESC"):
        try:
            network = ipaddress.ip_network(f"{row['ip']}/24", strict=False)
        except ValueError:
            continue
        if isinstance(network, ipaddress.IPv4Network) and network.is_private:
            return network
    return ipaddress.IPv4Network("192.168.1.0/24")


def simulate_joined(conn, device_id: int, when: datetime, detail: str | None = None) -> None:
    """Give a simulated device the past it is shown with: first seen at ``when`` and, if
    it is approved, approved a few minutes later. Seeding inserts every device now, and a home whose
    devices all joined this minute contradicts its own weeks of history."""
    device = conn.execute("SELECT hostname, is_authorized FROM devices WHERE id = ?", (device_id,)).fetchone()
    conn.execute("UPDATE devices SET first_seen = ? WHERE id = ?", (when.isoformat(), device_id))
    conn.execute(
        "DELETE FROM events WHERE device_id = ? AND event_type IN ('new_device', 'authorization_changed')",
        (device_id,),
    )
    record_event(conn, "new_device", detail or f"Simulated: {device['hostname']} joined the network",
                 device_id=device_id, meta=SIMULATED_META, created_at=when.isoformat())
    if device["is_authorized"] == 1:
        # The timeline keys approvals off the exact detail text "authorized".
        record_event(conn, "authorization_changed", "authorized", device_id=device_id,
                     meta=SIMULATED_META, created_at=(when + timedelta(minutes=5)).isoformat())


def _block_category(domain: str) -> str:
    """Why a seeded lookup was blocked: a known tracker is an ad/tracker block,
    anything else counts as a threat, the same split the statistics use."""
    return categories.ADS_TRACKERS if match_tracker(domain) else categories.THREAT


def _lookup_times(spec: _DemoDevice, now: datetime, rng: random.Random) -> list[datetime]:
    """When a device looked something up: today, and more quietly on the days before, but
    never before it joined the home. How much it looked up on each earlier day is part of who
    it is, so filling the demo again (at every start) leaves the number of lookups as it was."""
    volume = random.Random(spec.key)  # nosec B311: made-up demo data, not security
    day = 24 * 60.0
    joined = spec.joined_days_ago * day
    minutes = [rng.uniform(1, min(day, joined) - 1) for _ in range(spec.queries)]
    for days_ago in range(1, _HISTORY_DAYS):
        if (days_ago + 1) * day > joined:
            break
        count = round(spec.queries * volume.uniform(*_HISTORY_SHARE))
        minutes += [rng.uniform(days_ago * day, (days_ago + 1) * day) for _ in range(count)]
    return [now - timedelta(minutes=ago) for ago in minutes]


def _seed_queries(conn, device_id: int, spec: _DemoDevice, rng: random.Random) -> tuple[int, int]:
    conn.execute(
        "DELETE FROM traffic_logs WHERE device_id = ? AND threat_reason = ?",
        (device_id, DEMO_MARKER),
    )
    names = [domain for domain, _, _ in spec.domains]
    weights = [weight for _, weight, _ in spec.domains]
    blocked = {domain for domain, _, is_blocked in spec.domains if is_blocked}
    rows = []
    trackers = 0
    for created in _lookup_times(spec, datetime.now(timezone.utc), rng):
        domain = rng.choices(names, weights=weights)[0]
        is_blocked = domain in blocked
        trackers += bool(match_tracker(domain))
        rows.append(
            (
                device_id, domain, rng.randint(60, 90), 0 if is_blocked else rng.randint(90, 400),
                int(is_blocked), "warning" if is_blocked else "none", DEMO_MARKER, "A",
                _block_category(domain) if is_blocked else None, created.isoformat(),
            )
        )
    conn.executemany(
        """INSERT INTO traffic_logs (
               device_id, domain, bytes_sent, bytes_received, was_blocked,
               threat_level, threat_reason, query_type, block_category, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    return len(rows), trackers


def _seed_kev_sample(conn) -> int:
    if conn.execute("SELECT COUNT(*) FROM cisa_kev").fetchone()[0]:
        return 0
    now = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        """INSERT OR IGNORE INTO cisa_kev (
               cve_id, vendor_project, product, vulnerability_name, date_added,
               due_date, ransomware_use, required_action, updated_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                item["cve_id"], item["vendor_project"], item["product"],
                item["vulnerability_name"], item["date_added"], item["due_date"],
                item["ransomware_use"], item["required_action"], now,
            )
            for item in KEV_SAMPLE
        ],
    )
    models.set_settings(conn, {"cisa_kev_demo_sample": "true", "cisa_kev_catalog_is_sample": "true"})
    return len(KEV_SAMPLE)


def _seed_router(conn, network: ipaddress.IPv4Network) -> dict | None:
    """Add a router only when the inventory has none (or only this one), so the
    vulnerability check has the household's most important device to look at."""
    own = conn.execute(
        "SELECT id FROM devices WHERE mac = ? AND discovery_sources LIKE '%\"demo\"%'", (_ROUTER["mac"],)
    ).fetchone()
    if own:  # seeded before: keep it, and let its history be refreshed with the rest
        return {"device_id": own["id"], "name": _ROUTER["hostname"], "key": "router"}
    if conn.execute("SELECT 1 FROM devices WHERE device_type = 'router' LIMIT 1").fetchone():
        return None
    taken = {row["ip"] for row in conn.execute("SELECT ip FROM devices").fetchall()}
    gateway = str(network.network_address + 1)
    ip = gateway if gateway not in taken else str(network.network_address + 254)
    device_id = models.upsert_device(
        conn,
        mac=_ROUTER["mac"],
        ip=ip,
        hostname=_ROUTER["hostname"],
        vendor=_ROUTER["vendor"],
        device_type="router",
        confidence=0.9,
        discovery_sources=["demo"],
        fingerprint={"simulated": True, "evidence": ["Simulated demonstration device"]},
    )
    models.set_device_authorization(conn, device_id, 1)
    return {"device_id": device_id, "name": _ROUTER["hostname"], "key": "router"}


def _seed_people(conn, device_ids: dict[str, int]) -> list[dict]:
    """Create (or reuse, by name) the demo family and give each their devices."""
    out = []
    for name, emoji, color, role, keys, school, weekend in _PEOPLE:
        row = conn.execute("SELECT id FROM people WHERE lower(name) = lower(?)", (name,)).fetchone()
        now = family._now_iso()
        if row is None:
            cur = conn.execute(
                """INSERT INTO people (name, emoji, color, role, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (name, emoji, color, role, now, now),
            )
            person_id = int(cur.lastrowid or 0)
        else:
            person_id = int(row["id"])
        school_start, school_end = school or (None, None)
        weekend_start, weekend_end = weekend or (None, None)
        conn.execute(
            """UPDATE people SET school_start = ?, school_end = ?, weekend_start = ?,
                   weekend_end = ?, updated_at = ? WHERE id = ?""",
            (school_start, school_end, weekend_start, weekend_end, now, person_id),
        )
        # assign_devices also fans the schedule out to each device's policy.
        family.assign_devices(conn, person_id, [device_ids[key] for key in keys])
        if name in _PRESETS:
            family.set_person_categories(
                conn, person_id, {c: "on" for c in category_choices.PRESETS[_PRESETS[name]]}
            )
        out.append({
            "person_id": person_id, "name": name, "emoji": emoji, "role": role,
            "device_ids": [device_ids[key] for key in keys],
            "school_night": {"start": school_start, "end": school_end} if school_start else None,
            "weekend": {"start": weekend_start, "end": weekend_end} if weekend_start else None,
        })
    return out


def _last_school_night(conn, starts: str, now: datetime) -> datetime:
    """The latest school-night evening at ``starts`` ("20:30") on the household's clock."""
    from backend.monitor.habits import household_zone

    zone = household_zone(conn)[0]
    today: date = now.astimezone(zone).date()
    evenings = []
    for days_ago in range(5):  # the longest gap is Thursday night to Sunday night
        night = today - timedelta(days=days_ago)
        wall = datetime.combine(night, time.fromisoformat(starts))
        moment = wall.replace(tzinfo=zone) if zone else wall.astimezone()
        if night.weekday() not in WEEKEND_NIGHTS and moment <= now:
            evenings.append(moment.astimezone(timezone.utc))
    return max(evenings)


def _seed_timeline(conn, device_ids: dict[str, int], now: datetime) -> int:
    """When each device joined, a protection change and a stopped threat.

    Every event carries ``meta.simulated`` so re-seeding replaces the set.
    Returns the number of threat rows."""
    conn.execute("DELETE FROM events WHERE meta LIKE ?", (_SIMULATED_LIKE,))
    tablet = device_ids["tablet"]
    joined = {spec.key: spec.joined_days_ago for spec in _DEVICES} | {"router": _ROUTER_JOINED_DAYS_AGO}
    for key, joined_id in device_ids.items():
        simulate_joined(conn, joined_id, now - timedelta(days=joined[key]))

    def ago(minutes: float) -> str:
        return (now - timedelta(minutes=minutes)).isoformat()

    leo_bedtime = next(school[0] for name, *_, school, _ in _PEOPLE if name == "Leo" and school)
    events = (
        ("protection_changed", "Simulated: Safe search was turned on for the kids' devices", None, ago(300)),
        ("bedtime_started", "Simulated: Leo's school-night bedtime started", tablet,
         _last_school_night(conn, leo_bedtime, now).isoformat()),
    )
    for event_type, detail, device_id, when in events:
        record_event(conn, event_type, detail, device_id=device_id, meta=SIMULATED_META, created_at=when)
    threat_rows = [
        (tablet, _THREAT_DOMAIN, 70, 0, 1, "danger", DEMO_MARKER, "A", categories.THREAT, ago(95))
        for _ in range(3)
    ]
    conn.executemany(
        """INSERT INTO traffic_logs (
               device_id, domain, bytes_sent, bytes_received, was_blocked,
               threat_level, threat_reason, query_type, block_category, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        threat_rows,
    )
    return len(threat_rows)


def last_event_id(conn) -> int:
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]


def label_events(conn, after_id: int) -> int:
    """Mark what the ordinary code recorded for a demonstration since event ``after_id`` (a
    changed bedtime, a device that joined) as made up too. Returns how many there are."""
    return conn.execute(
        "UPDATE events SET meta = json_set(COALESCE(meta, '{}'), '$.simulated', json('true')) WHERE id > ?",
        (after_id,),
    ).rowcount


def _seed_health(conn, network: ipaddress.IPv4Network, now: datetime, rng: random.Random) -> dict:
    """24 hours of internet-health samples with one short simulated outage."""
    conn.execute("DELETE FROM health_samples WHERE dns_detail LIKE ?", (_SIMULATED_LIKE,))
    conn.execute("DELETE FROM health_outages WHERE detail LIKE ?", (_SIMULATED_LIKE,))
    gateway = str(network.network_address + 1)
    outage_minutes = {
        _OUTAGE_START_MINUTES_AGO - i * _HEALTH_STEP_MINUTES for i in range(_OUTAGE_SAMPLES)
    }
    rows = []
    for minutes in range(24 * 60, 0, -_HEALTH_STEP_MINUTES):
        down = minutes in outage_minutes
        dns_ms = None if down else round(rng.uniform(9, 38), 1)
        detail = [{"upstream": "simulated", "ok": not down, "ms": dns_ms}]
        rows.append((
            (now - timedelta(minutes=minutes)).isoformat(), gateway, 1, round(rng.uniform(1, 6), 1),
            int(not down), dns_ms, json.dumps(detail),
            int(not down), None if down else round(rng.uniform(40, 140), 1),
        ))
    conn.executemany(
        """INSERT INTO health_samples
           (created_at, gateway_ip, gateway_ok, gateway_ms, dns_ok, dns_ms, dns_detail, https_ok, https_ms)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    started = now - timedelta(minutes=_OUTAGE_START_MINUTES_AGO)
    ended = started + timedelta(minutes=_OUTAGE_SAMPLES * _HEALTH_STEP_MINUTES)
    conn.execute(
        "INSERT INTO health_outages (kind, cause, started_at, ended_at, detail) VALUES ('outage', 'isp', ?, ?, ?)",
        (started.isoformat(), ended.isoformat(),
         json.dumps({"simulated": True, "note": "Simulated outage for demonstration"})),
    )
    return {
        "samples": len(rows),
        "outage": {
            "cause": "isp", "started_at": started.isoformat(), "ended_at": ended.isoformat(),
            "minutes": _OUTAGE_SAMPLES * _HEALTH_STEP_MINUTES,
        },
    }


def _rescore(conn, device_ids: list[int]) -> dict[int, int]:
    """Run the real exposure audit and health scorer over the seeded devices.

    The scores are whatever the normal scorer makes of the seeded evidence
    (stopped malware lookups, an open file-sharing port); nothing is hard-coded.
    """
    from backend.monitor.exposure_audit import audit_device
    from backend.monitor.trust_scoring import refresh_device_trust

    scores: dict[int, int] = {}
    for device_id in device_ids:
        device = models.get_device(conn, device_id)
        if device is None:
            continue
        audit_device(conn, device)
        result = refresh_device_trust(conn, device_id)
        if result is not None:
            scores[device_id] = result.score
    return scores


def seed_household_allowlist() -> dict:
    """Household "always allow" entry. Opens its own connection (the allowlist
    module owns its cache), so call it after the main seeding has committed."""
    from backend.dns import allowlist

    allowlist.add(DEMO_ALLOW_DOMAIN, "household", note=DEMO_ALLOW_NOTE)
    return {"domain": DEMO_ALLOW_DOMAIN, "scope": "household", "note": DEMO_ALLOW_NOTE}


def seed_household_activity(conn, seed: int | None = None) -> dict:
    rng = random.Random(seed)  # nosec B311: demo data, not security-sensitive
    network = _household_network(conn)
    seeded: list[dict] = []
    dns_total = tracker_total = 0
    before = last_event_id(conn)
    for spec in _DEVICES:
        ip = str(network.network_address + spec.last_octet)
        device_id = models.upsert_device(
            conn,
            mac=spec.mac,
            ip=ip,
            hostname=spec.hostname,
            vendor=spec.vendor,
            device_type=spec.device_type,
            confidence=0.9,
            open_ports=list(spec.open_ports),
            discovery_sources=["demo"],
            fingerprint={"simulated": True, "evidence": ["Simulated demonstration device"]},
        )
        models.set_device_authorization(conn, device_id, 1)
        queries, trackers = _seed_queries(conn, device_id, spec, rng)
        dns_total += queries
        tracker_total += trackers
        seeded.append({"device_id": device_id, "name": spec.hostname, "key": spec.key})

    router = _seed_router(conn, network)
    if router:
        seeded.append(router)

    device_ids = {item["key"]: item["device_id"] for item in seeded}
    now = datetime.now(timezone.utc)
    people = _seed_people(conn, device_ids)
    threat_count = _seed_timeline(conn, device_ids, now)
    dns_total += threat_count
    health = _seed_health(conn, network, now, rng)

    tablet_id: int = next(item["device_id"] for item in seeded if item["key"] == "tablet")
    current = models.stored_device_policy(conn, tablet_id)
    # The tablet's bedtime is Leo's. A second one of its own would only contradict it.
    models.set_device_policy(
        conn,
        tablet_id,
        internet_enabled=True,
        blocked_domains=current.get("blocked_domains") or [],
        allowed_domains=current.get("allowed_domains") or [],
    )
    leo_start, leo_end = next(person[5] for person in _PEOPLE if "tablet" in person[4]) or (None, None)
    features.seed_demo(conn, demo_home(conn, now, rng))
    scores = _rescore(conn, [item["device_id"] for item in seeded])
    return {
        "simulated": True,
        "devices": [
            {"device_id": item["device_id"], "name": item["name"],
             "trust_score": scores.get(item["device_id"])}
            for item in seeded
        ],
        "dns_queries": dns_total,
        "tracker_requests": tracker_total,
        "bedtime": {"device_id": tablet_id, "block_start": leo_start, "block_end": leo_end},
        "kev_sample_added": _seed_kev_sample(conn),
        "people": people,
        "timeline_events": label_events(conn, before),
        "threats_stopped": threat_count,
        "health": health,
        "note": "All data added here is simulated for demonstration.",
    }
