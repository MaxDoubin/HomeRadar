"""One ordered decision for every DNS lookup.

``decide()`` is the only place that answers "what do we do with this lookup?".
The proxy calls it once and acts on the result, so logging, alerts, statistics
and the dashboard all agree about *why* something was blocked.

Order (first stage that has an opinion wins):

 0. Wi-Fi calling names (backend/dns/essential.py)    -> allow (except a THREAT list hit)
 1. device blocked by the household, or waiting for
    approval                                          -> block, POLICY / QUARANTINE
 1c. help that is always reachable (essential.py)     -> allow (except a THREAT list hit)
 2. device's internet paused                          -> block, POLICY   (only 0, 1c and a
                                                         phone's own test of the Wi-Fi get past)
 3. device's own allowed domains                      -> allow (beats everything below,
                                                         except a THREAT list hit)
 4. household allowlist                               -> allow (same exception)
 5. device's own blocked domains                      -> block, POLICY
 6. device's scheduled quiet hours (bedtime)          -> block, POLICY   (not that test)
 7. bypass canaries / public encrypted-DNS resolvers  -> block, BYPASS
 8. community and category block lists                -> block, THREAT / ADS_TRACKERS / ...
 9. SafeSearch / YouTube Restricted Mode              -> rewrite
10. otherwise                                         -> allow

A feature file may take part at four places (backend/dns/hooks.py): ``before_pause`` between 1c
and 2, ``quiet_time`` between 5 and 6, ``before_lists`` between 7 and 8, and ``skip_match`` in 8,
which is never asked about a THREAT. None of them can open a website on the THREAT list.

Stages 0 and 1c exist so that a child can reach a crisis line, and a phone can place a
Wi-Fi call to 911, whatever the household's rules say. They end the decision: SafeSearch,
categories, bedtime and custom blocks never see these names. Wi-Fi calling comes first
because it is also allowed for a device the household blocked or has not approved yet: the
names lead only to the phone company's gateway, which serves nothing but a phone with a
working SIM, so a stranger gains no way to browse while a visitor can still call 911.
The help sites come after stage 1: a device nobody in the home vouches for gets no
exception from being blocked. The proxy keeps no record of a lookup for any of them.

Stages 2 and 6 let a phone's own test of the Wi-Fi pass (backend/dns/connection_test.py), so
that the phone does not take the Wi-Fi for broken and leave for mobile data. Every other
stage treats these names like any other.

Stages 3-4 are "overrides": they cancel stages 5 to 8 (so an allowed site opens at bedtime)
when the block isn't a THREAT; a threat-list hit needs an explicit, confirmed allowlist entry
(``Allow.threat_confirmed``).  When a site is on both the device's own allowed domains and
a confirmed allowlist entry, the confirmed entry is the one that applies.  Stages for later tracks (allowlist, bypass, categories,
safe search) are plain functions in their own modules that this file imports lazily so a
missing optional module never breaks DNS.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import cache
from typing import Any, Protocol

from backend.dns import categories, connection_test, essential, hooks
from backend.dns.policy import (
    PAUSE_FOREVER, _domain_matches, _entry_set, active_span, next_window_change, pause_active, upcoming_window,
)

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
    # The same as a code with its facts, for pages that have their own words:
    # "bedtime" {"start", "end"}, "paused" {"until"}, "list" {"category"}... JSON values only;
    # a moment is ISO text in UTC, a time on the household's clock is "HH:MM".
    code: str | None = None
    vars: dict[str, Any] = field(default_factory=dict)
    # A feature opened this website, so behind a redirect only the danger list counts, as with
    # one the family allowed. ``decide()`` fills it in.
    opened: bool = False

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
    # The moment this question is about. ``now`` is None when bedtimes and pauses are not asked
    # (the names behind an allowed website); what ends at some time still ends by this clock.
    clock: datetime | None = None
    # The device's own (SafeSearch, YouTube level); None = like the household.
    safesearch: tuple[int | None, str | None] = (None, None)
    extras: dict[str, Any] = field(default_factory=dict)  # {feature: what its DnsHooks.load returned}
    # A list collects every step for "Show how this was decided"; None in the proxy.
    trace: list[dict] | None = None

    @property
    def moment(self) -> datetime | None:
        """``now``, or the clock when nothing asks for bedtimes, if it says which time zone."""
        moment = self.now or self.clock
        return moment if moment is not None and moment.tzinfo is not None else None


@dataclass(frozen=True)
class Override:
    """An allow decision from a device or household allowlist."""
    source: str                    # "device allowlist" | "household allowlist"
    matched_rule: str
    threat_confirmed: bool = False
    until: str | None = None       # when it ends, as ISO text in UTC


def _device_allow(ctx: QueryContext) -> Override | None:
    allowed = (ctx.policy or {}).get("allowed_domains") or []
    if allowed and _domain_matches(ctx.domain, allowed):
        return Override("device allowlist", _matched_entry(ctx.domain, allowed))
    return None


@cache
def _later() -> tuple[Any, Any, Any]:
    """The modules with stages of their own. They build on the names of this one, so they are
    imported when the first lookup needs them."""
    from backend.dns import allowlist, bypass, safesearch

    return allowlist, bypass, safesearch


def _household_allow(ctx: QueryContext) -> Override | None:
    return _later()[0].lookup(ctx)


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


def _match(source: BlockSource, ctx: QueryContext) -> BlockMatch | None:
    """Category sources also take the context (device overrides); others just the name."""
    wants_ctx: Any = source
    found: BlockMatch | None = (
        wants_ctx.match(ctx.domain, ctx) if getattr(source, "wants_context", False)
        else source.match(ctx.domain)
    )
    return found


# --- the steps, for "Show how this was decided" --------------------------------------------

PASSED, SKIPPED, DECIDED = "passed", "skipped", "decided"
# In the order they run. A feature's own steps carry the feature's name and stand at its place.
STAGES = (
    "wifi_calling", "blocked", "waiting", "help", "paused", "allowed", "own_blocks", "bedtime",
    "private_dns", "danger_list", "lists", "safe_search",
)
_PLACES = {"before_pause": "paused", "quiet_time": "bedtime", "before_lists": "danger_list"}


def add_step(
    trace: list[dict] | None, stage: str, outcome: str, code: str | None = None,
    facts: dict | None = None, *, before: str | None = None,
) -> None:
    """Note a step. The stages before it that nobody noted had nothing to say: passed.

    So a lookup in the proxy, which collects nothing, pays nothing for the steps it passes.
    ``before``: where a step stands that is not a stage itself, or came earlier than its turn.
    """
    if trace is None:
        return
    place = before or stage
    done = {step["stage"] for step in trace}
    for earlier in STAGES[:STAGES.index(place)] if place in STAGES else STAGES:
        if earlier not in done:
            trace.append({"stage": earlier, "outcome": PASSED, "code": None, "vars": {}})
    trace.append({"stage": stage, "outcome": outcome, "code": code, "vars": facts or {}})


def _all_passed(trace: list[dict] | None) -> None:
    if trace is not None:
        add_step(trace, "", PASSED)
        trace.pop()


def _decided(ctx: QueryContext, stage: str, decision: Decision, before: str | None = None) -> Decision:
    add_step(ctx.trace, stage, DECIDED, decision.code, decision.vars, before=before)
    return decision


def _clock(value) -> str:
    return value.strftime("%H:%M")


def _next_bedtime(ctx: QueryContext, policy: dict) -> tuple[str, dict]:
    """What to say when it is not bedtime: when the next one starts, if there is any."""
    window = upcoming_window(policy, ctx.now) if ctx.now else None
    opens = next_window_change(policy, ctx.now) if ctx.now else None
    if window is None or opens is None or ctx.now is None:
        return "no_bedtime", {}
    soon = opens.replace(tzinfo=None) - ctx.now.replace(tzinfo=None) <= timedelta(hours=24)
    return "bedtime_later", {"start": _clock(window[0]), "end": _clock(window[1]), "soon": soon}


# --- the stages ----------------------------------------------------------------------

def _dangerous(ctx: QueryContext) -> Decision | None:
    """The block of a website on the malware and phishing list, unless the household has
    confirmed that it wants it anyway."""
    for source in ctx.block_sources:
        found = _match(source, ctx)
        if found is None or not categories.is_threat(found.category):
            continue
        listed = _household_allow(ctx)
        if listed is not None and listed.threat_confirmed:
            return None
        return _listed(found)
    return None


def danger_alone(ctx: QueryContext) -> Decision | None:
    """What is left when ``decide()`` itself fails: the block of a dangerous website."""
    danger = _dangerous(ctx)
    return None if danger is None else _decided(ctx, "danger_list", danger)


def _listed(match: BlockMatch) -> Decision:
    return Decision(BLOCK, match.category, _block_reason(match), match.source, match.matched_rule,
                    code="list", vars={"category": match.category})


def _always_reachable(ctx: QueryContext, stage: str, entry: str) -> Decision:
    """Stages 0 and 1c: allow, unless the danger list has the name."""
    danger = _dangerous(ctx)
    if danger is not None:
        add_step(ctx.trace, stage, PASSED, "always_open")
        return _decided(ctx, "danger_list", danger, before=stage)
    return _decided(ctx, stage, Decision(
        ALLOW, None, essential.REASON, essential.SOURCE, entry, code="always_open",
    ))


_RESTS = ("before_pause", "quiet_time")  # where a feature can close the internet for a while


def _ask_features(place: str, asked, ctx: QueryContext) -> Decision | None:
    """The first decision of a feature at this place. One that fails is passed over."""
    for name, function in asked:
        try:
            answer = function(ctx)
            if answer is not None and not isinstance(answer, Decision):
                raise TypeError("not a Decision")
        except Exception as error:
            hooks.tell_once(name, place, error)
            continue
        if answer is None:
            add_step(ctx.trace, name, PASSED, before=_PLACES[place])
            continue
        if answer.blocked and place in _RESTS and ctx.domain in connection_test.NAMES:
            add_step(ctx.trace, name, PASSED, answer.code, answer.vars, before=_PLACES[place])
            return answer  # decide() lets a phone's test of the Wi-Fi go on
        # A feature may open a website, never a dangerous one. And whoever is closed out of
        # most websites all day still has a dangerous one told to the family.
        if not answer.blocked or place == "before_lists":
            danger = _dangerous(ctx)
            if danger is not None:
                add_step(ctx.trace, name, PASSED, answer.code, answer.vars, before=_PLACES[place])
                return _decided(ctx, "danger_list", danger, before=_PLACES[place])
        if answer.action == ALLOW:
            answer = replace(answer, opened=True)
        return _decided(ctx, name, answer, before=_PLACES[place])
    return None


def _skipped_by_feature(ctx: QueryContext, match: BlockMatch) -> bool:
    for name, function in hooks.skip_match:
        try:
            skipped = function(ctx, match) is True
        except Exception as error:
            hooks.tell_once(name, "skip_match", error)
            continue
        if skipped:
            add_step(ctx.trace, name, PASSED, "opened", {"category": match.category}, before="lists")
            return True
    return False


def decide(ctx: QueryContext) -> Decision:
    policy = ctx.policy or {}
    trace = ctx.trace
    ask = ctx.now is not None  # features are asked only where bedtimes are

    # 0. Wi-Fi calling, for every device: a 911 call may depend on it
    entry = essential.match(ctx.domain)
    if entry is not None and essential.group_of(entry) == essential.WIFI_CALLING:
        return _always_reachable(ctx, "wifi_calling", entry)

    # 1. quarantine / household-blocked device
    if ctx.device and ctx.device.get("is_authorized") == 2:
        return _decided(ctx, "blocked", Decision(
            BLOCK, categories.POLICY, REASON_QUARANTINE, "device status", code="blocked",
        ))

    # 1b. new device waiting for approval (Group C: family)
    # (guest-limited mode hands over a plain policy decision with no category; the
    # device's own rules are applied by the stages below, so it is not an error here)
    if (ctx.quarantine is not None and ctx.quarantine.blocked
            and getattr(ctx.quarantine, "block_category", None) == categories.QUARANTINE):
        return _decided(ctx, "waiting", Decision(
            BLOCK, categories.QUARANTINE, ctx.quarantine.reason, "quarantine", code="waiting",
        ))

    # 1c. crisis lines and other help: nothing below this line may stop them
    if entry is not None:
        return _always_reachable(ctx, "help", entry)

    # A phone that cannot test the Wi-Fi may leave it for mobile data, so its test gets past
    # a pause and a bedtime, and the later stages still have their say.
    is_test = ctx.domain in connection_test.NAMES
    resting = False

    if ask and hooks.before_pause:
        early = _ask_features("before_pause", hooks.before_pause, ctx)
        if early is not None and not (is_test and early.blocked):
            return early
        resting = early is not None

    # 2. paused internet (hard switch or timed pause): besides that test, only the help above
    # gets past this
    if policy and (not policy.get("internet_enabled", True) or pause_active(policy, ctx.moment)):
        until = policy.get("paused_until") if policy.get("internet_enabled", True) else None
        facts = {"until": None if until == PAUSE_FOREVER else until}
        if not is_test:
            return _decided(ctx, "paused", Decision(
                BLOCK, categories.POLICY, REASON_PAUSED, "device policy", code="paused", vars=facts,
            ))
        resting = True
        add_step(trace, "paused", PASSED, "paused", facts)

    override = _pick_override(ctx)
    if override is not None and trace is not None:
        add_step(trace, "allowed", PASSED, "allowed", _allowed(override).vars)

    # 5-6. device's own custom blocks and bedtime (an allow entry cancels these)
    if override is None:
        blocked_domains = policy.get("blocked_domains") or []
        if blocked_domains and _domain_matches(ctx.domain, blocked_domains, lenient=True):
            return _decided(ctx, "own_blocks", Decision(
                BLOCK, categories.POLICY, "custom device domain rule", "device policy",
                _matched_entry(ctx.domain, blocked_domains), code="own_block",
            ))
        if ask and hooks.quiet_time:
            early = _ask_features("quiet_time", hooks.quiet_time, ctx)
            if early is not None and not (is_test and early.blocked):
                return early
            resting = resting or early is not None
        span = active_span(policy, ctx.now) if ctx.now is not None else None  # weekly-aware (Group C)
        if span:
            start, end = span[2]
            facts = {"start": _clock(start), "end": _clock(end)}
            if not is_test:
                return _decided(ctx, "bedtime", Decision(
                    BLOCK, categories.POLICY,
                    f"scheduled pause {start.isoformat()}-{end.isoformat()}", "device schedule",
                    code="bedtime", vars=facts,
                ))
            resting = True
            add_step(trace, "bedtime", PASSED, "bedtime", facts)
        elif trace is not None:
            add_step(trace, "bedtime", PASSED, *_next_bedtime(ctx, policy))

        # 7. bypass canaries and public encrypted-DNS resolvers (B4)
        bypass = _later()[1].stage(ctx)
        if bypass is not None:
            return _decided(ctx, "private_dns", bypass)
        if ask and hooks.before_lists:
            early = _ask_features("before_lists", hooks.before_lists, ctx)
            if early is not None:
                return early
    elif trace is not None:
        for stage in ("own_blocks", "bedtime", "private_dns"):
            add_step(trace, stage, SKIPPED)

    # 8. block lists, one category at a time
    opened = False
    for source in ctx.block_sources:
        match = _match(source, ctx)
        if match is None:
            continue
        threat = categories.is_threat(match.category)
        if override is not None and not (threat and not override.threat_confirmed):
            if threat:
                add_step(trace, "danger_list", SKIPPED)
            add_step(trace, "lists", SKIPPED, "list", {"category": match.category})
            return _opened(ctx, override)
        if override is None and not threat and ask and hooks.skip_match and _skipped_by_feature(ctx, match):
            opened = True
            continue
        return _decided(ctx, "danger_list" if threat else "lists", _listed(match))

    # 9. SafeSearch / YouTube Restricted Mode (B3)
    rewrite = _later()[2].stage(ctx)
    if rewrite is not None:
        return _decided(ctx, "safe_search", rewrite)

    if override is not None:
        _all_passed(trace)
        return _opened(ctx, override)
    if resting:  # not "opened": the names behind it have rules of their own (alias_decision)
        return _decided(ctx, "wifi_test", Decision(
            ALLOW, None, connection_test.REASON, connection_test.SOURCE, ctx.domain, code="wifi_test",
        ))
    _all_passed(trace)
    return Decision(opened=opened)


def _allowed(override: Override) -> Decision:
    whose = "device" if override.source.startswith("device") else "home"
    return Decision(ALLOW, None, f"allowed by {override.source}", override.source,
                    override.matched_rule, code="allowed", vars={"for": whose, "until": override.until})


def _opened(ctx: QueryContext, override: Override) -> Decision:
    """The allow entry decides after all; nothing after it stood in its way."""
    for step in ctx.trace or ():
        if step["stage"] == "allowed":
            step["outcome"] = DECIDED
    return _allowed(override)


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
