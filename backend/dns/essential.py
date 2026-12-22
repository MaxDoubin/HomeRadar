"""Help that is always reachable, and never written down.

A child in trouble has to be able to reach help while their phone is paused, in bedtime
or filtered, and nobody at home should find that visit in a list later. This module holds
one short, hand-checked list of names. ``decide()`` lets them through before a pause,
bedtime, category or custom block can answer, and the proxy keeps no record of them.

What is on the list, and what is not
------------------------------------
Only services a person in danger would turn to, plus the names a phone looks up to start
Wi-Fi calling (at home with no mobile signal, a 911 call depends on them). Every entry was
checked by hand on the date in ``checked`` against the page in ``source``: the service's
own site, or a government or standards page that names it. Anything that could not be
confirmed was left out. When you add one, check it the same way.

A few entries are not a service's front door but something it needs, and say so in a
comment: a second name its site sends people to, or the name its chat runs on.

Matching
--------
An entry covers itself and everything under it, whole labels only: ``988lifeline.org``
covers ``chat.988lifeline.org`` but never ``not988lifeline.org``,
``988lifeline.org.example.com`` or ``988-lifeline.org``. A lookup costs one dictionary
probe per label and touches no database, file or network.

Two limits are deliberate:

* A name on the malware and phishing list is still blocked (see ``decision.py``).
* A device the household blocked, or one still waiting for approval, gets only the Wi-Fi
  calling names. Those lead to the phone company's own gateway, which talks to nothing but
  a phone with a working SIM, so they give a stranger no way to browse. A visitor's phone
  may still need to call 911.

The list is fixed in the code. There is no setting to remove an entry, so nobody can
switch help off for someone else.
"""
from __future__ import annotations

import ipaddress
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

SOURCE = "always reachable"        # Decision.source; also what /dns/check reports
REASON = "help that is always reachable"
UNLOGGED = "a name that is never logged"

CRISIS = "crisis"
ABUSE = "abuse"
CHILD_ABUSE = "child_abuse"
SEXUAL_ASSAULT = "sexual_assault"
MISSING = "missing"
LGBTQ = "lgbtq"
TRAFFICKING = "trafficking"
POISON = "poison"
VETERANS = "veterans"
EMERGENCY = "emergency"
NEVADA = "nevada"
WIFI_CALLING = "wifi_calling"

# In the order the dashboard shows them.
GROUPS: tuple[tuple[str, str], ...] = (
    (CRISIS, "Crisis and suicide prevention"),
    (ABUSE, "Domestic violence and dating abuse"),
    (CHILD_ABUSE, "Child abuse"),
    (SEXUAL_ASSAULT, "Sexual assault"),
    (MISSING, "Runaway, missing and exploited children"),
    (LGBTQ, "Support for LGBTQ young people"),
    (TRAFFICKING, "Human trafficking"),
    (POISON, "Poison control"),
    (VETERANS, "Veterans"),
    (EMERGENCY, "Emergency information"),
    (NEVADA, "Help in Nevada"),
    (WIFI_CALLING, "Wi-Fi calling"),
)

CHECKED = "2026-12-22"  # when the whole list was last gone through


@dataclass(frozen=True)
class Service:
    group: str
    name: str
    domains: tuple[str, ...]
    source: str                    # the page that confirms the domains
    phone: str | None = None       # how to reach it without the internet
    contact: str | None = None     # the same as a sentence, when "Call ..." isn't enough
    spanish: str | None = None     # a Spanish-language option that was confirmed, else None
    checked: str = CHECKED


SERVICES: tuple[Service, ...] = (
    Service(
        CRISIS, "988 Suicide & Crisis Lifeline",
        (
            "988lifeline.org",             # chat runs at chat.988lifeline.org
            "linea988.org",                # Spanish name, leads to 988lifeline.org/es
            "988.gov",                     # leads to samhsa.gov
            "suicidepreventionlifeline.org",  # name before 2022, still leads to 988lifeline.org
        ),
        "https://988lifeline.org/ and https://www.samhsa.gov/mental-health/988",
        phone="988",
        contact="Call or text 988.",
        spanish="Call 988 and press 2, or text AYUDA to 988.",
    ),
    Service(
        # The browser check that stands in front of the 988 chat. Without it the chat can
        # stop at "Just a moment...". It opens no website by itself.
        CRISIS, "Browser check used by the 988 chat",
        ("challenges.cloudflare.com",),
        "https://chat.988lifeline.org/ (loads it) and "
        "https://developers.cloudflare.com/turnstile/get-started/mobile-implementation/",
    ),
    Service(
        CRISIS, "Substance Abuse and Mental Health Services Administration (SAMHSA)",
        ("samhsa.gov",),                   # where 988.gov leads
        "https://www.samhsa.gov/mental-health/988",
    ),
    Service(
        CRISIS, "Crisis Text Line",
        ("crisistextline.org",),           # web chat at connect.crisistextline.org
        "https://www.crisistextline.org/",
        contact="Text HOME to 741741.",
        spanish="Text HOLA to 741741.",
    ),
    Service(
        ABUSE, "National Domestic Violence Hotline",
        ("thehotline.org", "thehotline.us"),  # chat runs at chat.thehotline.us
        "https://www.thehotline.org/ and "
        "https://acf.gov/ofvps/programs-services/hotlines-helplines",
        phone="1-800-799-7233",
        spanish="Visit espanol.thehotline.org.",
    ),
    Service(
        ABUSE, "love is respect (dating abuse, for teens)",
        ("loveisrespect.org",),
        "https://www.loveisrespect.org/about/",
        phone="1-866-331-9474",
        spanish="Visit espanol.loveisrespect.org.",
    ),
    Service(
        ABUSE, "StrongHearts Native Helpline",
        ("strongheartshelpline.org",),
        "https://acf.gov/ofvps/programs-services/hotlines-helplines",
        phone="1-844-762-8483",
    ),
    Service(
        CHILD_ABUSE, "Childhelp National Child Abuse Hotline",
        ("childhelphotline.org", "childhelp.org"),
        "https://childhelp.org/hotline/ and "
        "https://www.childwelfare.gov/topics/responding/reporting/",
        phone="1-800-422-4453",
        spanish="Call the same number.",
    ),
    Service(
        SEXUAL_ASSAULT, "National Sexual Assault Hotline (RAINN)",
        ("rainn.org",),                    # chat runs at hotline.rainn.org
        "https://rainn.org/help-and-healing/hotline/",
        phone="1-800-656-4673",
        spanish="Call the same number.",
    ),
    Service(
        MISSING, "National Runaway Safeline",
        ("1800runaway.org",),
        "https://www.1800runaway.org/get-help",
        phone="1-800-786-2929",
    ),
    Service(
        MISSING, "National Center for Missing & Exploited Children",
        (
            "missingkids.org",
            "ncmec.org",                   # Take It Down is takeitdown.ncmec.org
            "cybertip.org",                # the report form, report.cybertip.org
            "cybertipline.org",            # leads to report.cybertip.org
        ),
        "https://www.missingkids.org/gethelpnow/cybertipline",
        phone="1-800-843-5678",
        spanish="Call the same number. The report form is in Spanish too.",
    ),
    Service(
        LGBTQ, "The Trevor Project",
        ("thetrevorproject.org", "trevorchat.org", "trvr.org"),  # chat runs at chat.trvr.org
        "https://www.thetrevorproject.org/get-help/",
        phone="1-866-488-7386",
    ),
    Service(
        LGBTQ, "Trans Lifeline",
        ("translifeline.org",),
        "https://translifeline.org/",
        phone="1-877-565-8860",
        spanish="The website has a Spanish version.",
    ),
    Service(
        TRAFFICKING, "National Human Trafficking Hotline",
        ("humantraffickinghotline.org",),
        "https://humantraffickinghotline.org/ and https://acf.gov/acf-hotlines",
        phone="1-888-373-7888",
        contact="Call 1-888-373-7888 or text 233733.",
        spanish="Call the same number.",
    ),
    Service(
        POISON, "Poison Control",
        ("poison.org", "webpoisoncontrol.org"),  # the online tool
        "https://www.poison.org/",
        phone="1-800-222-1222",
        spanish="Call and ask for Spanish. The online tool is only in English.",
    ),
    Service(
        POISON, "Poison Help",
        ("poisonhelp.org", "poisoncenters.org", "poisonhelp.hrsa.gov"),
        "https://poisonhelp.hrsa.gov/ and https://poisoncenters.org/get-poison-help",
        phone="1-800-222-1222",
        spanish="Visit poisonhelp.hrsa.gov, which has a Spanish version.",
    ),
    Service(
        VETERANS, "Veterans Crisis Line",
        ("veteranscrisisline.net", "my.vavet.sites.va.gov"),  # the second is its chat
        "https://www.veteranscrisisline.net/get-help-now/chat/",
        phone="988",
        contact="Call 988 and press 1, or text 838255.",
        spanish="Visit veteranscrisisline.net/es.",
    ),
    Service(
        EMERGENCY, "911.gov, how to use 911",
        ("911.gov",),
        "https://www.911.gov/about",
        phone="911",
        contact="In an emergency, call 911. This website only explains how 911 works.",
    ),
    Service(
        NEVADA, "Nevada 211",
        ("nevada211.org",),
        "https://www.nevada211.org/about-2-1-1 and https://adsd.nv.gov/programs/2-1-1/",
        phone="211",
        contact="Dial 211 or call 1-866-535-5654.",
    ),
    Service(
        NEVADA, "SafeVoice, anonymous reports about school safety",
        (
            "safevoicenv.org",             # leads to the page below
            "doe.nv.gov",                  # Nevada Department of Education, which runs it
            "p3campus.com",                # the report form that page links to
        ),
        "https://doe.nv.gov/offices/osrle/school-safety/safe-voice",
        phone="1-833-216-7233",
    ),
    Service(
        # 3GPP TS 23.003, clause 19.4.2.9: a phone builds the name of its carrier's Wi-Fi
        # calling gateway under this zone ("epdg.epc.mnc<MNC>.mcc<MCC>."), with "sos." in
        # front for an emergency call. T-Mobile's names resolved into 208.54.0.0/16, the
        # block its corporate-network page lists for Wi-Fi calling.
        WIFI_CALLING, "The shared name phones use for Wi-Fi calling",
        ("pub.3gppnetwork.org",),
        "https://www.3gpp.org/ftp/specs/PDF/2026-09/Rel-19/23_series/23003-j80.pdf",
    ),
    Service(
        # The two names AT&T says Wi-Fi calling must reach: the gateway, and the check that
        # the line may use it. (It also lists its voicemail server, which no call needs.)
        WIFI_CALLING, "AT&T Wi-Fi calling",
        ("epdg.epc.att.net", "sentitlement2.mobile.att.net"),
        "https://www.att.com/support/article/wireless/KM1114459/",
    ),
    Service(
        # Verizon publishes no list. Confirmed two ways: Aruba's product documentation names
        # it as Verizon's gateway, and it resolved to 141.207.0.0/16, registered to Verizon,
        # through Verizon's own name servers.
        WIFI_CALLING, "Verizon Wi-Fi calling",
        ("wo.vzwwo.com",),
        "https://www.arubanetworks.com/techdocs/ArubaOS_6_5_3_X_Web_Help/Content/"
        "ArubaFrameStyles/1CommandList/voice_wificalling.htm",
    ),
)

_GROUP_OF: dict[str, str] = {
    domain: service.group for service in SERVICES for domain in service.domains
}
DOMAINS: frozenset[str] = frozenset(_GROUP_OF)


def match(domain: str) -> str | None:
    """The entry that covers ``domain``, or None. Runs for every single lookup."""
    name = domain
    while name not in _GROUP_OF:
        dot = name.find(".")
        if dot < 0:
            return None
        name = name[dot + 1:]
    return name


def group_of(entry: str | None) -> str | None:
    return _GROUP_OF.get(entry) if entry is not None else None


def covers(domain: str | None) -> bool:
    """``match()`` for names that did not come through the DNS proxy (any case, any dot)."""
    return bool(domain) and match(str(domain).strip().lower().rstrip(".")) is not None


def loggable(domain: str) -> str:
    """What a log line may say about ``domain``: help names are never written out."""
    return UNLOGGED if covers(domain) else domain


# --- the addresses behind those names ------------------------------------------------
#
# The optional traffic monitor (off by default) stores which outside address each device
# talked to. Right after someone opens a help site, that address would say the same thing
# the lookup does, so the addresses we just handed out for these names are kept here, in
# memory only, and the monitor skips them.

_ADDRESS_SECONDS = 24 * 3600
_MAX_ADDRESSES = 1024
_addresses: OrderedDict[str, float] = OrderedDict()
_addresses_lock = threading.Lock()


def remember_addresses(addresses) -> None:
    until = time.monotonic() + _ADDRESS_SECONDS
    with _addresses_lock:
        for value in addresses:
            try:
                address = str(ipaddress.ip_address(str(value)))
            except ValueError:
                continue
            _addresses[address] = until
            _addresses.move_to_end(address)
        while len(_addresses) > _MAX_ADDRESSES:
            _addresses.popitem(last=False)


def is_help_address(address: str) -> bool:
    with _addresses_lock:
        until = _addresses.get(address)
        if until is None:
            return False
        if until <= time.monotonic():
            del _addresses[address]
            return False
        return True


def forget_addresses() -> None:
    with _addresses_lock:
        _addresses.clear()
