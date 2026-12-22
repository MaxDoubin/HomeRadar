"""One ordered decision for every DNS lookup.

``decide()`` is the only place that answers "what do we do with this lookup?".
The proxy calls it once and acts on the result, so logging, alerts, statistics
and the dashboard all agree about *why* something was blocked.

Order (first stage that has an opinion wins):

 1. device blocked by the household (quarantine)      -> block, POLICY
 2. device's internet paused                          -> block, POLICY   (never overridable)
 3. device's own allowed domains                      -> allow (beats everything below,
                                                         except a THREAT list hit)
 4. household allowlist                               -> allow (same exception)
 5. device's own blocked domains                      -> block, POLICY
 6. device's scheduled quiet hours (bedtime)          -> block, POLICY
 7. bypass canaries / public encrypted-DNS resolvers  -> block, BYPASS
 8. community and category block lists                -> block, THREAT / ADS_TRACKERS / ...
 9. SafeSearch / YouTube Restricted Mode              -> rewrite
10. otherwise                                         -> allow

Stages 3-4 are "overrides": they only cancel stages 5, 6 and 8 (and 7) when the block
isn't a THREAT; a threat-list hit needs an explicit, confirmed allowlist entry
(``Allow.threat_confirmed``).  When a site is on both the device's own allowed domains and
a confirmed allowlist entry, the confirmed entry is the one that applies.  Stages for later tracks (allowlist, bypass, categories,
safe search) are plain functions in their own modules that this file imports lazily so a
missing optional module never breaks DNS.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from backend.dns import categories
from backend.dns.policy import _domain_matches, _entry_set, active_span, pause_active

logger = logging.getLogger("homeradar.dns.decision")

ALLOW = "allow"
BLOCK = "block"
REWRITE = "rewrite"

# Plain-English names for the "reason" shown to a household.
REASON_QUARANTINE = "device blocked by household"
REASON_PAUSED = "internet paused for device"


@dataclass(frozen=True)
class Decision:
    action: str = ALLOW                      # allow | block | rewrite
    category: str | None = None              # a value from backend.dns.categories
    reason: str | None = None                # short plain-English reason
    source: str | None = None                # which list / rule set decided
    matched_rule: str | None = None          # the exact domain/suffix that matched
    rewrite: dict[str, Any] | None = None    # for action == rewrite, e.g. {"cname": "..."}

    @property
    def blocked(self) -> bool:
        return self.action == BLOCK

    @property
    def is_threat(self) -> bool:
        return self.blocked and categories.is_threat(self.category)

    def as_dict(self) -> dict:
        return {
            "action": self.action,
            "category": self.category,
            "reason": self.reason,
            "source": self.source,
            "matched_rule": self.matched_rule,
        }


@dataclass(frozen=True)
class BlockMatch:
    category: str
    source: str
    matched_rule: str


class BlockSource(Protocol):
    def match(self, domain: str) -> BlockMatch | None: ...


@dataclass
class QueryContext:
    domain: str
    query_type: str = "A"
    device: dict | None = None
    policy: dict | None = None
    now: datetime | None = None
    settings: dict[str, str] = field(default_factory=dict)
    block_sources: list[BlockSource] = field(default_factory=list)
    conn: Any = None
    category_modes: dict[str, str] = field(default_factory=dict)  # device's on/off overrides
    quarantine: Any = None  # Group C: family; a blocking decision from backend.quarantine


@dataclass(frozen=True)
class Override:
    """An allow decision from a device or household allowlist."""
    source: str                    # "device allowlist" | "household allowlist"
    matched_rule: str
    threat_confirmed: bool = False


def _device_allow(ctx: QueryContext) -> Override | None:
    allowed = (ctx.policy or {}).get("allowed_domains") or []
    if allowed and _domain_matches(ctx.domain, allowed):
        return Override("device allowlist", _matched_entry(ctx.domain, allowed))
    return None


def _household_allow(ctx: QueryContext) -> Override | None:
    try:
        import importlib

        allowlist = importlib.import_module("backend.dns.allowlist")  # B1
    except ImportError:
        return None
    result: Override | None = allowlist.lookup(ctx)
    return result


def _pick_override(ctx: QueryContext) -> Override | None:
    """The allow entry that applies to this lookup, if any.

    The device's own allowed domains name the override, but they are never
    threat-confirmed.  A household (or per-device) allowlist entry that *is*
    confirmed must still count, otherwise listing a site on the device would
    quietly cancel the household's explicit "yes, allow this risky site".
    """
    device = _device_allow(ctx)
    listed = _household_allow(ctx)
    if device is None:
        return listed
    if listed is not None and listed.threat_confirmed:
        return listed
    return device


def _matched_entry(domain: str, entries: list[str]) -> str:
    """The rule that matched, read with the same normaliser that decided it matched
    (so a stored ``*.x.com`` is named ``x.com``, not whatever was looked up)."""
    from backend.dns.blocklists import query_suffixes

    wanted = _entry_set(entries)
    return next((parent for parent in query_suffixes(domain) if parent in wanted), domain)


def _optional_stage(module: str, ctx: QueryContext) -> Decision | None:
    """Run a later track's stage if its module exists and has a ``stage`` function."""
    try:
        import importlib

        mod = importlib.import_module(f"backend.dns.{module}")
    except ImportError:
        return None
    stage = getattr(mod, "stage", None)
    return stage(ctx) if stage else None


def decide(ctx: QueryContext) -> Decision:
    policy = ctx.policy or {}

    # 1. quarantine / household-blocked device
    if ctx.device and ctx.device.get("is_authorized") == 2:
        return Decision(BLOCK, categories.POLICY, REASON_QUARANTINE, "device status")

    # 1b. new device waiting for approval (Group C: family)
    # (guest-limited mode hands over a plain policy decision with no category; the
    # device's own rules are applied by the stages below, so it is not an error here)
    if (ctx.quarantine is not None and ctx.quarantine.blocked
            and getattr(ctx.quarantine, "block_category", None) == categories.QUARANTINE):
        return Decision(BLOCK, categories.QUARANTINE, ctx.quarantine.reason, "quarantine")

    # 2. paused internet (hard switch or timed pause): nothing may override this
    if policy and (not policy.get("internet_enabled", True) or pause_active(policy, ctx.now)):
        return Decision(BLOCK, categories.POLICY, REASON_PAUSED, "device policy")

    override = _pick_override(ctx)

    # 5-6. device's own custom blocks and bedtime (an allow entry cancels these)
    if override is None:
        blocked_domains = policy.get("blocked_domains") or []
        if blocked_domains and _domain_matches(ctx.domain, blocked_domains, lenient=True):
            return Decision(
                BLOCK, categories.POLICY, "custom device domain rule", "device policy",
                _matched_entry(ctx.domain, blocked_domains),
            )
        span = active_span(policy, ctx.now) if ctx.now is not None else None  # weekly-aware (Group C)
        if span:
            start, end = span[2]
            return Decision(
                BLOCK, categories.POLICY,
                f"scheduled pause {start.isoformat()}-{end.isoformat()}", "device schedule",
            )

    # 7. bypass canaries and public encrypted-DNS resolvers (B4)
    if override is None:
        bypass = _optional_stage("bypass", ctx)
        if bypass is not None:
            return bypass

    # 8. block lists, one category at a time
    for source in ctx.block_sources:
        wants_ctx: Any = source  # category sources also take the context (device overrides)
        match = (wants_ctx.match(ctx.domain, ctx) if getattr(source, "wants_context", False)
                 else source.match(ctx.domain))
        if match is None:
            continue
        if override is not None and not (
            categories.is_threat(match.category) and not override.threat_confirmed
        ):
            return Decision(ALLOW, None, f"allowed by {override.source}", override.source,
                            override.matched_rule)
        return Decision(BLOCK, match.category, _block_reason(match), match.source,
                        match.matched_rule)

    # 9. SafeSearch / YouTube Restricted Mode (B3)
    rewrite = _optional_stage("safesearch", ctx)
    if rewrite is not None:
        return rewrite

    if override is not None:
        return Decision(ALLOW, None, f"allowed by {override.source}", override.source,
                        override.matched_rule)
    return Decision()


_CATEGORY_REASON = {
    categories.THREAT: "known malware, phishing or scam site",
    categories.ADS_TRACKERS: "advertising or tracking domain",
    categories.ADULT: "adult content",
    categories.GAMBLING: "gambling site",
    categories.SOCIAL: "social media",
    categories.GAMING: "gaming",
    categories.STREAMING: "streaming service",
}


def _block_reason(match: BlockMatch) -> str:
    return _CATEGORY_REASON.get(match.category, "blocked by Home Radar")
