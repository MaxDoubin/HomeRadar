"""Shared definitions for the load-test harness: device roster, domain pools, Zipf sampling."""
from __future__ import annotations

import bisect
import itertools
import random

# (device_type, vendor, hostname-prefix, relative qps weight)
DEVICE_KINDS = [
    ("phone", "Apple", "iphone", 6.0), ("phone", "Samsung", "galaxy", 5.0),
    ("laptop", "Apple", "macbook", 5.0), ("laptop", "Dell", "xps", 4.0),
    ("laptop", "Lenovo", "thinkpad", 3.0), ("desktop", "ASUSTek", "gaming-pc", 5.0),
    ("tv", "Samsung", "tizen-tv", 7.0), ("tv", "LG Electronics", "webos-tv", 6.0),
    ("streaming", "Roku", "roku", 5.0), ("streaming", "Amazon", "firetv", 5.0),
    ("console", "Sony", "ps5", 3.0), ("console", "Nintendo", "switch", 2.0),
    ("speaker", "Amazon", "echo", 2.0), ("speaker", "Google", "nest-mini", 2.0),
    ("speaker", "Sonos", "sonos", 1.0), ("camera", "Ring", "ring-cam", 1.5),
    ("camera", "TP-Link", "tapo-cam", 1.5), ("iot", "TP-Link", "kasa-plug", 0.4),
    ("iot", "Philips", "hue-bridge", 0.5), ("iot", "Espressif", "esp32", 0.3),
    ("thermostat", "Google", "nest-thermo", 0.5), ("printer", "HP", "hp-printer", 0.3),
    ("tablet", "Apple", "ipad", 4.0), ("tablet", "Amazon", "kindle-fire", 2.0),
    ("nas", "Synology", "diskstation", 0.6), ("router", "Netgear", "nighthawk", 0.2),
]


def roster(n: int, seed: int = 7):
    """n devices with IPs 127.0.1.1.. and weights; first N cycle through DEVICE_KINDS."""
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        kind = DEVICE_KINDS[i % len(DEVICE_KINDS)]
        ip = "127.0.%d.%d" % (1 + i // 250, 1 + i % 250)
        mac = "02:00:%02X:%02X:%02X:%02X" % (rnd.randrange(256), rnd.randrange(256), i // 256, i % 256)
        out.append({"i": i, "ip": ip, "mac": mac, "type": kind[0], "vendor": kind[1],
                    "hostname": f"{kind[2]}-{i}", "weight": kind[3] * rnd.uniform(0.6, 1.4)})
    return out


POPULAR_NAMES = ["google.com", "youtube.com", "facebook.com", "netflix.com", "amazon.com", "apple.com",
                 "icloud.com", "microsoft.com", "windowsupdate.com", "spotify.com", "reddit.com",
                 "wikipedia.org", "instagram.com", "tiktok.com", "whatsapp.net", "twitch.tv",
                 "disneyplus.com", "hulu.com", "roblox.com", "steampowered.com", "playstation.net",
                 "samsungcloud.com", "ring.com", "nest.com", "cloudflare.com", "github.com"]


class Zipf:
    def __init__(self, n: int, s: float = 1.05):
        weights = [1.0 / (k ** s) for k in range(1, n + 1)]
        self.cum = list(itertools.accumulate(weights))
        self.total = self.cum[-1]

    def sample(self, rnd: random.Random) -> int:
        return bisect.bisect_left(self.cum, rnd.random() * self.total)


def legit_domain(rank: int) -> str:
    if rank < len(POPULAR_NAMES):
        return POPULAR_NAMES[rank]
    return f"site{rank}.{('com', 'net', 'org', 'io', 'tv')[rank % 5]}"


def tracker_domain(rank: int) -> str:
    """Domains that exist in the generated blocklist (see gen_data.write_blocklist)."""
    return f"track{rank}.adnet{rank % 997}.com"


class QueryMix:
    """~72% popular/legit (Zipf over 30k sites, with www./cdn. subdomains), ~16% trackers
    (blocked), ~8% unique long-tail CDN hostnames (cache-hostile), ~4% AAAA-only/other types."""

    def __init__(self, seed: int):
        self.rnd = random.Random(seed)
        self.site = Zipf(30000)
        self.trk = Zipf(4000, 0.9)

    def next(self):
        r = self.rnd.random()
        rnd = self.rnd
        if r < 0.16:
            return tracker_domain(self.trk.sample(rnd)), "A"
        if r < 0.24:
            return f"e{rnd.randrange(10**7)}.cdn{rnd.randrange(200)}.net", "A"
        dom = legit_domain(self.site.sample(rnd))
        pre = rnd.choice(("", "", "www.", "api.", "cdn.", "static.", "m."))
        return pre + dom, ("AAAA" if rnd.random() < 0.25 else "A")
