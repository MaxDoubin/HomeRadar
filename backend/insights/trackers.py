"""'Who's tracking you?': map a household's DNS lookups to known tracking companies.

Every DNS lookup the proxy answers is stored in ``traffic_logs`` (``domain``,
``device_id``, ``was_blocked``, ``created_at``). This module matches those
domains against a small, curated table of well-known advertising, analytics,
telemetry, and smart-TV viewing-data (automatic content recognition, "ACR")
endpoints and summarizes which companies each device talked to.

The table is deliberately conservative. Entries are the long-standing, widely
documented collection hosts of each company, the same domains that appear in
the major public privacy blocklists (EasyPrivacy, Disconnect's tracker list,
the Steven Black and OISD hosts lists) and in the companies' own SDK and
tag documentation. Domains that mostly serve a product's own content (for
example a streaming service's video CDN or an app's main API) are left out on
purpose, so a match means "this lookup goes to a data-collection or ad
endpoint", never "this device is compromised". A domain matches an entry
when it equals the entry or is a subdomain of it.
"""
from __future__ import annotations

from collections import defaultdict

from backend.db.timeutil import cutoff_iso
from backend.insights import device_display_name
from backend.insights.naming import friendly_vendor, identity_fields

ADVERTISING = "Advertising"
ANALYTICS = "Analytics"
TELEMETRY = "Device telemetry"
TV_VIEWING = "TV viewing data"
SOCIAL = "Social media tracking"
NEEDED_FOR_APP = "Needed for the app to work"

# Hosts that look like telemetry but carry an app's own functionality. Blocking
# them breaks the app, so they are *not* counted as tracking. host -> (company, category)
APP_HOSTS: dict[str, tuple[str, str]] = {
    "graph.facebook.com": ("Meta", NEEDED_FOR_APP),  # the Facebook / Instagram app API
    "ichnaea.netflix.com": ("Netflix", NEEDED_FOR_APP),  # playback reporting
}

# domain suffix -> (company, category)
TRACKERS: dict[str, tuple[str, str]] = {
    # Google
    "doubleclick.net": ("Google", ADVERTISING),
    "googlesyndication.com": ("Google", ADVERTISING),
    "googleadservices.com": ("Google", ADVERTISING),
    "googletagservices.com": ("Google", ADVERTISING),
    "adservice.google.com": ("Google", ADVERTISING),
    "2mdn.net": ("Google", ADVERTISING),
    "admob.com": ("Google", ADVERTISING),
    "google-analytics.com": ("Google", ANALYTICS),
    "googletagmanager.com": ("Google", ANALYTICS),
    "app-measurement.com": ("Google", ANALYTICS),
    "firebaselogging.googleapis.com": ("Google", TELEMETRY),
    "firebaselogging-pa.googleapis.com": ("Google", TELEMETRY),
    "crashlytics.com": ("Google", TELEMETRY),
    # Meta
    "facebook.net": ("Meta", SOCIAL),
    "an.facebook.com": ("Meta", ADVERTISING),
    "pixel.facebook.com": ("Meta", ADVERTISING),
    # Amazon
    "amazon-adsystem.com": ("Amazon", ADVERTISING),
    "device-metrics-us.amazon.com": ("Amazon", TELEMETRY),
    "device-metrics-us-2.amazon.com": ("Amazon", TELEMETRY),
    "unagi.amazon.com": ("Amazon", TELEMETRY),
    "unagi-na.amazon.com": ("Amazon", TELEMETRY),
    # Microsoft
    "events.data.microsoft.com": ("Microsoft", TELEMETRY),
    "vortex.data.microsoft.com": ("Microsoft", TELEMETRY),
    "telemetry.microsoft.com": ("Microsoft", TELEMETRY),
    "bat.bing.com": ("Microsoft", ADVERTISING),
    "clarity.ms": ("Microsoft", ANALYTICS),
    "adnxs.com": ("Xandr (Microsoft)", ADVERTISING),
    # Apple
    "iadsdk.apple.com": ("Apple", ADVERTISING),
    "xp.apple.com": ("Apple", TELEMETRY),
    "metrics.icloud.com": ("Apple", TELEMETRY),
    # Smart TVs and streaming boxes
    "samsungads.com": ("Samsung", ADVERTISING),
    "samsungadhub.com": ("Samsung", ADVERTISING),
    "samsungacr.com": ("Samsung", TV_VIEWING),
    "lgsmartad.com": ("LG", ADVERTISING),
    "alphonso.tv": ("LG (Alphonso)", TV_VIEWING),
    "tvinteractive.tv": ("Vizio (Inscape)", TV_VIEWING),
    "samba.tv": ("Samba TV", TV_VIEWING),
    "ads.roku.com": ("Roku", ADVERTISING),
    "logs.roku.com": ("Roku", TELEMETRY),
    # Phone and tablet makers
    "tracking.miui.com": ("Xiaomi", TELEMETRY),
    "mistat.xiaomi.com": ("Xiaomi", TELEMETRY),
    "metrics.data.hicloud.com": ("Huawei", TELEMETRY),
    # Social networks
    "ads-twitter.com": ("X (Twitter)", ADVERTISING),
    "analytics.twitter.com": ("X (Twitter)", ANALYTICS),
    "analytics.tiktok.com": ("TikTok", ANALYTICS),
    "ads.tiktok.com": ("TikTok", ADVERTISING),
    "log.byteoversea.com": ("TikTok", TELEMETRY),
    "tr.snapchat.com": ("Snap", ADVERTISING),
    "ct.pinterest.com": ("Pinterest", ADVERTISING),
    "px.ads.linkedin.com": ("LinkedIn", ADVERTISING),
    "snap.licdn.com": ("LinkedIn", ANALYTICS),
    # Yahoo
    "ads.yahoo.com": ("Yahoo", ADVERTISING),
    "analytics.yahoo.com": ("Yahoo", ANALYTICS),
    "data.flurry.com": ("Yahoo (Flurry)", ANALYTICS),
    "proton.flurry.com": ("Yahoo (Flurry)", ANALYTICS),
    # Ad exchanges and ad tech
    "adsrvr.org": ("The Trade Desk", ADVERTISING),
    "rubiconproject.com": ("Magnite", ADVERTISING),
    "ads.pubmatic.com": ("PubMatic", ADVERTISING),
    "image2.pubmatic.com": ("PubMatic", ADVERTISING),
    "simage2.pubmatic.com": ("PubMatic", ADVERTISING),
    "openx.net": ("OpenX", ADVERTISING),
    "casalemedia.com": ("Index Exchange", ADVERTISING),
    "gum.criteo.com": ("Criteo", ADVERTISING),
    "bidder.criteo.com": ("Criteo", ADVERTISING),
    "sslwidget.criteo.com": ("Criteo", ADVERTISING),
    "criteo.net": ("Criteo", ADVERTISING),
    "trc.taboola.com": ("Taboola", ADVERTISING),
    "cdn.taboola.com": ("Taboola", ADVERTISING),
    "api.taboola.com": ("Taboola", ADVERTISING),
    "widgets.outbrain.com": ("Outbrain", ADVERTISING),
    "log.outbrain.com": ("Outbrain", ADVERTISING),
    "tr.outbrain.com": ("Outbrain", ADVERTISING),
    "bidswitch.net": ("Bidswitch", ADVERTISING),
    "moatads.com": ("Oracle (Moat)", ADVERTISING),
    "bluekai.com": ("Oracle (BlueKai)", ADVERTISING),
    "cdn.doubleverify.com": ("DoubleVerify", ADVERTISING),
    "tps.doubleverify.com": ("DoubleVerify", ADVERTISING),
    "adsafeprotected.com": ("Integral Ad Science", ADVERTISING),
    "crwdcntrl.net": ("Lotame", ADVERTISING),
    "rlcdn.com": ("LiveRamp", ADVERTISING),
    "demdex.net": ("Adobe", ADVERTISING),
    "everesttech.net": ("Adobe", ADVERTISING),
    "omtrdc.net": ("Adobe", ANALYTICS),
    "2o7.net": ("Adobe", ANALYTICS),
    "quantserve.com": ("Quantcast", ADVERTISING),
    "quantcount.com": ("Quantcast", ANALYTICS),
    # In-app ad networks (common in kids' games)
    "a.applovin.com": ("AppLovin", ADVERTISING),
    "d.applovin.com": ("AppLovin", ADVERTISING),
    "rt.applovin.com": ("AppLovin", ADVERTISING),
    "ms.applovin.com": ("AppLovin", ADVERTISING),
    "applvn.com": ("AppLovin", ADVERTISING),
    "mopub.com": ("MoPub", ADVERTISING),
    "unityads.unity3d.com": ("Unity Ads", ADVERTISING),
    "supersonicads.com": ("ironSource", ADVERTISING),
    "api.vungle.com": ("Vungle", ADVERTISING),
    "ads.api.vungle.com": ("Vungle", ADVERTISING),
    "live.chartboost.com": ("Chartboost", ADVERTISING),
    "da.chartboost.com": ("Chartboost", ADVERTISING),
    "ads.inmobi.com": ("InMobi", ADVERTISING),
    "i.l.inmobicdn.net": ("InMobi", ADVERTISING),
    "smaato.net": ("Smaato", ADVERTISING),
    # Mobile attribution and product analytics
    "t.appsflyer.com": ("AppsFlyer", ANALYTICS),
    "launches.appsflyer.com": ("AppsFlyer", ANALYTICS),
    "register.appsflyer.com": ("AppsFlyer", ANALYTICS),
    "events.appsflyer.com": ("AppsFlyer", ANALYTICS),
    "sdk-services.appsflyer.com": ("AppsFlyer", ANALYTICS),
    "appsflyersdk.com": ("AppsFlyer", ANALYTICS),
    "api.branch.io": ("Branch", ANALYTICS),
    "api2.branch.io": ("Branch", ANALYTICS),
    "app.adjust.com": ("Adjust", ANALYTICS),
    "app.adjust.io": ("Adjust", ANALYTICS),
    "control.kochava.com": ("Kochava", ANALYTICS),
    "kvinit-prod.api.kochava.com": ("Kochava", ANALYTICS),
    "sdk.iad-01.braze.com": ("Braze", ANALYTICS),
    "sdk.iad-02.braze.com": ("Braze", ANALYTICS),
    "sdk.iad-03.braze.com": ("Braze", ANALYTICS),
    "sdk.iad-05.braze.com": ("Braze", ANALYTICS),
    "sdk.iad-06.braze.com": ("Braze", ANALYTICS),
    "sdk.iad-07.braze.com": ("Braze", ANALYTICS),
    "sdk.iad-08.braze.com": ("Braze", ANALYTICS),
    "sdk.fra-01.braze.eu": ("Braze", ANALYTICS),
    "sdk.fra-02.braze.eu": ("Braze", ANALYTICS),
    "api.mixpanel.com": ("Mixpanel", ANALYTICS),
    "api-js.mixpanel.com": ("Mixpanel", ANALYTICS),
    "api-eu.mixpanel.com": ("Mixpanel", ANALYTICS),
    "decide.mixpanel.com": ("Mixpanel", ANALYTICS),
    "segment.io": ("Segment", ANALYTICS),
    "api.amplitude.com": ("Amplitude", ANALYTICS),
    "api2.amplitude.com": ("Amplitude", ANALYTICS),
    "api.eu.amplitude.com": ("Amplitude", ANALYTICS),
    "regionconfig.amplitude.com": ("Amplitude", ANALYTICS),
    "cdn.heapanalytics.com": ("Heap", ANALYTICS),
    "script.hotjar.com": ("Hotjar", ANALYTICS),
    "static.hotjar.com": ("Hotjar", ANALYTICS),
    "in.hotjar.com": ("Hotjar", ANALYTICS),
    "vars.hotjar.com": ("Hotjar", ANALYTICS),
    "insights.hotjar.com": ("Hotjar", ANALYTICS),
    "hotjar.io": ("Hotjar", ANALYTICS),
    "rs.fullstory.com": ("FullStory", ANALYTICS),
    "edge.fullstory.com": ("FullStory", ANALYTICS),
    "script.crazyegg.com": ("Crazy Egg", ANALYTICS),
    "trk.crazyegg.com": ("Crazy Egg", ANALYTICS),
    "logx.optimizely.com": ("Optimizely", ANALYTICS),
    "cdn.optimizely.com": ("Optimizely", ANALYTICS),
    "static.chartbeat.com": ("Chartbeat", ANALYTICS),
    "chartbeat.net": ("Chartbeat", ANALYTICS),
    "tiqcdn.com": ("Tealium", ANALYTICS),
    "go-mpulse.net": ("Akamai", ANALYTICS),
    "scorecardresearch.com": ("Comscore", ANALYTICS),
    "imrworldwide.com": ("Nielsen", ANALYTICS),
    "mc.yandex.ru": ("Yandex", ANALYTICS),
    "hm.baidu.com": ("Baidu", ANALYTICS),
    # Crash and performance reporting
    "nr-data.net": ("New Relic", TELEMETRY),
    "ingest.sentry.io": ("Sentry", TELEMETRY),
    "notify.bugsnag.com": ("Bugsnag", TELEMETRY),
    "sessions.bugsnag.com": ("Bugsnag", TELEMETRY),
}


def match_tracker(domain: str | None) -> tuple[str, str] | None:
    """Return ``(company, category)`` when ``domain`` is a known tracking host."""
    if not domain:
        return None
    labels = domain.strip().strip(".").lower().split(".")
    for index in range(len(labels) - 1):
        hit = TRACKERS.get(".".join(labels[index:]))
        if hit:
            return hit
    return None


def match_app_host(domain: str | None) -> tuple[str, str] | None:
    """Return ``(company, NEEDED_FOR_APP)`` for a functional app host, else None."""
    if not domain:
        return None
    labels = domain.strip().strip(".").lower().split(".")
    for index in range(len(labels) - 1):
        hit = APP_HOSTS.get(".".join(labels[index:]))
        if hit:
            return hit
    return None


def _clamp_hours(hours: int) -> int:
    return max(1, min(int(hours), 24 * 30))


def _domain_counts(conn, hours: int, device_id: int | None = None) -> list[dict]:
    # ``ad_blocked`` counts ad/tracker blocks only (legacy rows have no category);
    # bedtime, paused-internet and similar policy blocks are not ad blocks.
    query = """SELECT device_id, domain, COUNT(*) AS requests,
                      COALESCE(SUM(was_blocked), 0) AS blocked,
                      COALESCE(SUM(CASE WHEN was_blocked = 1
                                        AND (block_category IS NULL OR block_category = 'ads_trackers')
                                        THEN 1 ELSE 0 END), 0) AS ad_blocked
               FROM traffic_logs
               WHERE domain IS NOT NULL
                 AND created_at >= ?"""
    params: list = [cutoff_iso(hours=_clamp_hours(hours))]
    if device_id is not None:
        query += " AND device_id = ?"
        params.append(device_id)
    query += " GROUP BY device_id, domain"
    return [dict(row) for row in conn.execute(query, params).fetchall()]


def _summarize(rows: list[dict]) -> dict:
    """Fold per-domain counts into per-company totals for one device."""
    companies: dict[str, dict] = {}
    tracker_requests = blocked = dns_queries = 0
    other_blocked_requests = needed_for_app = 0
    other_blocked_domains: set[str] = set()
    for row in rows:
        dns_queries += row["requests"]
        hit = match_tracker(row["domain"])
        if not hit:
            if match_app_host(row["domain"]):
                needed_for_app += row["requests"]
            elif row.get("ad_blocked"):
                # Blocked by a blocklist but not in the curated company table.
                other_blocked_requests += row["ad_blocked"]
                other_blocked_domains.add(row["domain"])
            continue
        company, category = hit
        entry = companies.setdefault(
            company,
            {"company": company, "requests": 0, "blocked": 0, "domains": [], "by_category": {}},
        )
        entry["by_category"][category] = entry["by_category"].get(category, 0) + row["requests"]
        entry["requests"] += row["requests"]
        entry["blocked"] += row["blocked"]
        entry["domains"].append(row["domain"])
        tracker_requests += row["requests"]
        blocked += row["blocked"]
    ordered = sorted(companies.values(), key=lambda item: (-item["requests"], item["company"]))
    for entry in ordered:
        entry["domains"] = sorted(set(entry["domains"]))[:5]
        by_category = entry.pop("by_category")
        ranked = sorted(by_category, key=lambda name: (-by_category[name], name))
        entry["category"] = ranked[0]
        entry["categories"] = ranked
    return {
        "dns_queries": dns_queries,
        "tracker_requests": tracker_requests,
        "blocked_requests": blocked,
        "companies": ordered,
        "other_blocked_requests": other_blocked_requests,
        "other_blocked_domains": len(other_blocked_domains),
        "needed_for_app_requests": needed_for_app,
    }


def _devices_by_id(conn) -> dict[int, dict]:
    return {row["id"]: dict(row) for row in conn.execute("SELECT * FROM devices").fetchall()}


def build_privacy_report(conn, hours: int = 24) -> dict:
    hours = _clamp_hours(hours)
    by_device: dict[int | None, list[dict]] = defaultdict(list)
    for row in _domain_counts(conn, hours):
        by_device[row["device_id"]].append(row)
    devices = _devices_by_id(conn)
    other_domains = {
        row["domain"]
        for rows in by_device.values()
        for row in rows
        if row["ad_blocked"] and match_tracker(row["domain"]) is None and match_app_host(row["domain"]) is None
    }

    device_reports = []
    company_totals: dict[str, dict] = {}
    totals = {
        "dns_queries": 0,
        "tracker_requests": 0,
        "blocked_requests": 0,
        "other_blocked_requests": 0,
        "needed_for_app_requests": 0,
    }
    for device_id, rows in by_device.items():
        summary = _summarize(rows)
        for key in totals:
            totals[key] += summary[key]
        if not summary["tracker_requests"]:
            continue
        device = devices.get(device_id) if device_id is not None else None
        device_reports.append(
            {
                **(identity_fields(device) if device else {}),
                "device_id": device_id,
                "name": device_display_name(device),
                "vendor": friendly_vendor(device.get("vendor")) if device else None,
                "device_type": device.get("device_type") if device else None,
                **summary,
            }
        )
        for company in summary["companies"]:
            total = company_totals.setdefault(
                company["company"],
                {
                    "company": company["company"],
                    "category": company["category"],
                    "requests": 0,
                    "blocked": 0,
                    "devices": 0,
                },
            )
            total["requests"] += company["requests"]
            total["blocked"] += company["blocked"]
            total["devices"] += 1

    device_reports.sort(key=lambda item: (-item["tracker_requests"], item["name"]))
    top_companies = sorted(company_totals.values(), key=lambda item: (-item["requests"], item["company"]))
    return {
        "hours": hours,
        "devices": device_reports,
        "top_companies": top_companies[:15],
        "totals": {
            **totals,
            "companies": len(company_totals),
            "other_blocked_domains": len(other_domains),
            "devices_tracked": len(device_reports),
        },
    }


def build_device_privacy(conn, device: dict, hours: int = 24) -> dict:
    hours = _clamp_hours(hours)
    summary = _summarize(_domain_counts(conn, hours, device_id=device["id"]))
    return {
        "device_id": device["id"],
        "name": device_display_name(device),
        "hours": hours,
        **summary,
    }
