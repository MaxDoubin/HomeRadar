"""Why a DNS lookup was blocked.

Every blocked lookup is logged in ``traffic_logs.block_category`` with one of these
values, so statistics, alerts, trust scores and the dashboard can tell a real threat
apart from an ad tracker or a bedtime pause. Allowed lookups store ``NULL``.

Only ``THREAT`` means "something dangerous was stopped". Everything else is a
household choice (privacy, parental controls, schedules) and must never be counted
or described as a threat.
"""
from __future__ import annotations

THREAT = "threat"              # malware, phishing, threat-intel matches
ADS_TRACKERS = "ads_trackers"  # advertising, analytics and device telemetry
ADULT = "adult"
GAMBLING = "gambling"
SOCIAL = "social"
GAMING = "gaming"
STREAMING = "streaming"
POLICY = "policy"              # bedtime, paused internet, a household's custom block list
QUARANTINE = "quarantine"      # a new device waiting for approval
BYPASS = "bypass"              # encrypted-DNS / private-relay bypass canaries and resolvers

ALL = (THREAT, ADS_TRACKERS, ADULT, GAMBLING, SOCIAL, GAMING, STREAMING, POLICY, QUARANTINE, BYPASS)
CONTENT_CATEGORIES = (ADS_TRACKERS, ADULT, GAMBLING, SOCIAL, GAMING, STREAMING)


def is_threat(category: str | None) -> bool:
    """True only for blocks that stopped something dangerous."""
    return category == THREAT
