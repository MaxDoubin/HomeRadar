"""A phone's own test of the Wi-Fi, which a pause and a bedtime leave alone.

A phone asks its maker for a tiny page to find out whether the Wi-Fi it is on reaches the
internet. When it gets no answer it may decide that the Wi-Fi is broken and use mobile data
instead, where no rule of this home can reach it. So a pause or a bedtime does not stop the
names below: the phone stays on the Wi-Fi, and everything else on it is closed.

The pages behind them say "it works" and nothing more. Each name was checked on the date in
``CHECKED`` against the page beside it, and only the exact name counts: nothing under it and
nothing that looks like it. Every other rule still applies to these names (a device the
household blocked, its own blocked websites, the malware list).

This is not a cure for every phone. Android runs a second test with www.google.com, which is
Google's search and has to stay closed, so an Android phone may still leave. The family
guide says so. Do not add names that do anything besides this test.
"""
from __future__ import annotations

SOURCE = "connection test"        # Decision.source; also what /dns/check reports
REASON = "a phone's own test of the Wi-Fi"
CHECKED = "2026-12-23"

NAMES = {
    # "Internet connectivity validation for networks that use captive portals"
    "captive.apple.com": "https://support.apple.com/en-us/101555",
    # default_captive_portal_http_url
    "connectivitycheck.gstatic.com": (
        "https://android.googlesource.com/platform/packages/modules/NetworkStack/+/"
        "refs/heads/main/res/values/config.xml"
    ),
}
