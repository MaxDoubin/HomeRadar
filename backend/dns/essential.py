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

That decides what is *let through*. What is *kept out of the records* is a little wider
(``keep_unrecorded``). When a lookup fails or is blocked, most devices ask again with the
home network's own ending stuck on, ``988lifeline.org.lan``, and that name says just as
much. It gets no exception from any rule, but it is not written down either.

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

import hashlib
import ipaddress
import re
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
    phone: str | None = None       # the number to call; the dashboard makes it a link
    contact: str | None = None     # how to reach it as a sentence, when "Call ..." isn't enough
    spanish: str | None = None     # a Spanish-language option that was confirmed, else None.
    #                                A full sentence: Spanish readers see it first, on its own.
    texts: bool = False            # it answers text messages (``contact`` says how)
    note: str | None = None        # one plain line, for an entry whose name doesn't explain it
    chat: tuple[str, ...] = ()     # names outside its own site that its chat can't do without
    checked: str = CHECKED

    @property
    def names(self) -> tuple[str, ...]:
        return self.domains + self.chat


SERVICES: tuple[Service, ...] = (
    Service(
        CRISIS, "988 Suicide & Crisis Lifeline",
        (
            "988lifeline.org",             # chat runs at chat.988lifeline.org
            "linea988.org",                # Spanish name, leads to 988lifeline.org/es
            "988.gov",                     # leads to samhsa.gov
            "suicidepreventionlifeline.org",  # name before 2022, still leads to 988lifeline.org
        ),
        "https://988lifeline.org/ and https://www.samhsa.gov/mental-health/988 (the site); "
        "https://chat.988lifeline.org/ (loads the browser check) and "
        "https://developers.cloudflare.com/turnstile/get-started/mobile-implementation/",
        phone="988",
        contact="Call or text 988.",
        spanish="Call 988 and press 2, or text AYUDA to 988.",
        texts=True,
        # The browser check in front of the chat. Without it the chat can stop at "Just a
        # moment...". It opens no website by itself.
        chat=("challenges.cloudflare.com",),
    ),
    Service(
        CRISIS, "Crisis Text Line",
        ("crisistextline.org",),           # web chat at connect.crisistextline.org
        "https://www.crisistextline.org/",
        contact="Text HOME to 741741.",
        spanish="Text HOLA to 741741.",
        texts=True,
    ),
    Service(
        CRISIS, "Substance Abuse and Mental Health Services Administration (SAMHSA)",
        ("samhsa.gov",),                   # where 988.gov leads
        "https://www.samhsa.gov/mental-health/988 and "
        "https://www.samhsa.gov/find-help/helplines/national-helpline",
        phone="1-800-662-4357",
        contact="Call 1-800-662-4357 about mental health, drugs or alcohol.",
        spanish="Call 1-800-662-4357 about mental health, drugs or alcohol.",
        note="The government site that 988.gov opens.",
    ),
    Service(
        ABUSE, "National Domestic Violence Hotline",
        ("thehotline.org", "thehotline.us"),  # chat runs at chat.thehotline.us
        "https://www.thehotline.org/get-help/, https://espanol.thehotline.org/ and "
        "https://acf.gov/ofvps/programs-services/hotlines-helplines",
        phone="1-800-799-7233",
        contact="Call 1-800-799-7233, or text START to 88788.",
        spanish="Call 1-800-799-7233, or visit espanol.thehotline.org.",
        texts=True,
    ),
    Service(
        ABUSE, "love is respect (dating abuse, for teens)",
        ("loveisrespect.org",),
        "https://www.loveisrespect.org/get-relationship-help/ and "
        "https://espanol.loveisrespect.org/",
        phone="1-866-331-9474",
        contact="Call 1-866-331-9474, or text LOVEIS to 22522.",
        spanish="Call 1-866-331-9474, or visit espanol.loveisrespect.org.",
        texts=True,
    ),
    Service(
        ABUSE, "StrongHearts Native Helpline",
        ("strongheartshelpline.org",),
        "https://strongheartshelpline.org/ and "
        "https://acf.gov/ofvps/programs-services/hotlines-helplines",
        phone="1-844-762-8483",
        contact="Call 1-844-762-8483, or text START to the same number.",
        texts=True,
    ),
    Service(
        CHILD_ABUSE, "Childhelp National Child Abuse Hotline",
        ("childhelphotline.org", "childhelp.org"),
        "https://childhelphotline.org/ and "
        "https://www.childwelfare.gov/topics/responding/reporting/",
        phone="1-800-422-4453",
        contact="Call 1-800-422-4453, or text GO to the same number.",
        spanish="Call 1-800-422-4453.",
        texts=True,
    ),
    Service(
        SEXUAL_ASSAULT, "National Sexual Assault Hotline (RAINN)",
        ("rainn.org",),                    # chat runs at hotline.rainn.org
        "https://rainn.org/help-and-healing/hotline/, https://rainn.org/contact and "
        "https://rainn.org/es/hhm",
        phone="1-800-656-4673",
        contact="Call 1-800-656-4673, or text HOPE to 64673.",
        spanish="Call 1-800-656-4673, or visit rainn.org/es.",
        texts=True,
    ),
    Service(
        MISSING, "National Runaway Safeline",
        (
            "1800runaway.org",
            "nationalrunawaysafeline.org",  # its second site; some 1800runaway.org pages lead here
        ),
        "https://www.1800runaway.org/get-help and https://www.nationalrunawaysafeline.org/",
        phone="1-800-786-2929",
        contact="Call or text 1-800-786-2929.",
        texts=True,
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
        spanish="Call 1-800-843-5678. The report form is in Spanish too.",
    ),
    Service(
        LGBTQ, "The Trevor Project",
        ("thetrevorproject.org", "trevorchat.org", "trvr.org"),  # chat runs at chat.trvr.org
        "https://www.thetrevorproject.org/get-help/",
        phone="1-866-488-7386",
        contact="Call 1-866-488-7386, or text START to 678678.",
        texts=True,
    ),
    Service(
        LGBTQ, "Trans Lifeline",
        ("translifeline.org",),
        "https://translifeline.org/hotline/",
        phone="1-877-565-8860",
        contact="Call 1-877-565-8860, Monday to Friday, 10 AM to 6 PM Pacific time.",
        spanish="Call 1-877-565-8860 and press 2, Monday to Friday, 10 AM to 6 PM Pacific time.",
    ),
    Service(
        TRAFFICKING, "National Human Trafficking Hotline",
        ("humantraffickinghotline.org",),
        "https://humantraffickinghotline.org/ and https://acf.gov/acf-hotlines",
        phone="1-888-373-7888",
        contact="Call 1-888-373-7888, or text 233733.",
        spanish="Call 1-888-373-7888.",
        texts=True,
    ),
    Service(
        POISON, "Poison Control",
        ("poison.org", "webpoisoncontrol.org"),  # the online tool
        "https://www.poison.org/",
        phone="1-800-222-1222",
        spanish="Call 1-800-222-1222 and ask for Spanish. The online tool is only in English.",
    ),
    Service(
        POISON, "Poison Help",
        ("poisonhelp.org", "poisoncenters.org", "poisonhelp.hrsa.gov"),
        "https://poisonhelp.hrsa.gov/ and https://poisoncenters.org/get-poison-help",
        phone="1-800-222-1222",
        spanish="Call 1-800-222-1222 and ask for Spanish, or visit poisonhelp.hrsa.gov.",
    ),
    Service(
        VETERANS, "Veterans Crisis Line",
        ("veteranscrisisline.net",),
        "https://www.veteranscrisisline.net/get-help-now/chat/",
        phone="988",
        contact="Call 988 and press 1, or text 838255.",
        chat=("my.vavet.sites.va.gov",),
        spanish="Visit veteranscrisisline.net/es.",
        texts=True,
    ),
    Service(
        EMERGENCY, "911.gov, how to use 911",
        ("911.gov",),
        "https://www.911.gov/about",
        phone="911",
        contact="In an emergency, call 911.",
        note="This website only explains how 911 works.",
    ),
    Service(
        NEVADA, "Nevada 211",
        ("nevada211.org",),
        "https://www.nevada211.org/about-2-1-1 and https://adsd.nv.gov/programs/2-1-1/; "
        "Spanish: https://nevada211.org/wp-content/uploads/2024/09/"
        "FY24-Nevada-211-Executive-Summary-8-6-24.pdf",
        phone="211",
        contact="Call 211 or 1-866-535-5654, or text your ZIP code to 898211. "
                "Monday to Friday, 9 AM to 9 PM.",
        spanish="Call 211 and choose Spanish. Monday to Friday, 9 AM to 9 PM.",
        texts=True,
    ),
    Service(
        NEVADA, "SafeVoice, anonymous reports about school safety",
        (
            "safevoicenv.org",             # leads to the page below
            "doe.nv.gov",                  # Nevada Department of Education, which runs it
            "p3campus.com",                # the report form that page links to
        ),
        "https://doe.nv.gov/offices/osrle/school-safety/safe-voice and the form it links to, "
        "https://www.p3campus.com/tipform.aspx?ID=5004",
        phone="1-833-216-7233",
        spanish="Visit safevoicenv.org. The report form has a Spanish version.",
    ),
    Service(
        # 3GPP TS 23.003, clause 19.4.2.9: a phone builds the name of its carrier's Wi-Fi
        # calling gateway under this zone ("epdg.epc.mnc<MNC>.mcc<MCC>."), with "sos." in
        # front for an emergency call. T-Mobile's names resolved into 208.54.0.0/16, the
        # block its corporate-network page lists for Wi-Fi calling.
        WIFI_CALLING, "T-Mobile and other phone companies that use the standard name",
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
    domain: service.group for service in SERVICES for domain in service.names
}
DOMAINS: frozenset[str] = frozenset(_GROUP_OF)

# Changes when a name joins or leaves the list, and only then, so checking the list again
# by hand does not make every home look through its whole history again.
EDITION = hashlib.sha256(" ".join(sorted(DOMAINS)).encode()).hexdigest()[:16]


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


# --- what is kept out of the records --------------------------------------------------

# Endings that exist only inside a home, so nothing but the home's own computers can answer.
_LOCAL_ENDINGS = frozenset({
    "lan", "home", "local", "localdomain", "home.arpa", "internal", "intranet", "private",
    "corp", "router", "fritz.box",
})
# Every entry in the middle of a longer name is followed by one of these (".org.", ".gov.").
_INNER = tuple(sorted({f".{domain.rsplit('.', 1)[1]}." for domain in DOMAINS}))
_FOLLOWED = re.compile(
    r"(?:^|\.)(?:" + "|".join(re.escape(domain) for domain in sorted(DOMAINS)) + r")\.(.+)$"
)


def ending_after(domain: str) -> str | None:
    """What follows an entry inside a longer name: "lan" for ``988lifeline.org.lan``.

    None for nearly every name, after a few substring searches.
    """
    for inner in _INNER:
        if inner in domain:
            found = _FOLLOWED.search(domain)
            return found.group(1) if found else None
    return None


def keep_unrecorded(domain: str, *, answered: bool, dangerous: bool = False) -> bool:
    """May this lookup *not* be written down? For recording only, it never lets one through.

    Covers the entries, and an entry with the home network's own ending stuck on, which is
    what a device asks for when the real lookup failed. That ending is not always a local
    one (some providers hand out their own, such as ``attlocal.net``), so any ending counts
    as long as nothing was there. A look-alike site that really opened, or one stopped
    because the danger list has it, is recorded like any other website.
    """
    if match(domain) is not None:
        return True
    ending = ending_after(domain)
    if ending is None:
        return False
    local = any(ending == end or ending.endswith(f".{end}") for end in _LOCAL_ENDINGS)
    return local or not (answered or dangerous)


def tells(domain: str | None) -> bool:
    """Does a name from an old record or a log line point to help? Any case, any dot."""
    name = str(domain or "").strip().lower().rstrip(".")
    return bool(name) and (match(name) is not None or ending_after(name) is not None)


def loggable(domain: str) -> str:
    """What a log line may say about ``domain``: help names are never written out."""
    return UNLOGGED if tells(domain) else domain


# --- the addresses behind those names ------------------------------------------------
#
# The optional traffic monitor (off by default) stores which outside address each device
# talked to. Right after someone opens a help site, that address would say the same thing
# the lookup does, so the addresses we just handed out for these names are kept here, in
# memory only, and the monitor skips them.
#
# A restart would forget them while a phone still remembers where the site is, and a phone
# that uses another DNS service never asks us at all. So the monitor also has the help sites
# looked up by itself (``learn_addresses``), all of them, whether anyone visited or not.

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


# The front door of every help site, and the names their chats are known to run on.
# Wi-Fi calling is left out (a call is no secret), and so are shared parts such as the
# browser check, whose addresses belong to thousands of ordinary websites.
HELP_SITES: tuple[str, ...] = tuple(
    name for service in SERVICES if service.group != WIFI_CALLING
    for domain in service.domains
    for name in (domain, f"www.{domain}")
) + (
    "chat.988lifeline.org", "connect.crisistextline.org", "chat.thehotline.us",
    "espanol.thehotline.org", "espanol.loveisrespect.org", "hotline.rainn.org",
    "takeitdown.ncmec.org", "report.cybertip.org", "chat.trvr.org", "my.vavet.sites.va.gov",
)


def learn_addresses(resolve, stopped=lambda: False) -> int:
    """Remember where every help site is. ``resolve(name)`` returns its addresses."""
    learned = 0
    for name in HELP_SITES:
        if stopped():
            break
        try:
            addresses = [str(address) for address in resolve(name)]
        except Exception:  # nosec B112 - offline, or this name has no address: try the next
            continue
        remember_addresses(addresses)
        learned += len(addresses)
    return learned
