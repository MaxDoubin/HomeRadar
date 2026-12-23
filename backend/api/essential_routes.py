"""The "always reachable" list, shown openly to the household (backend/dns/essential.py)."""
from __future__ import annotations

from fastapi import APIRouter

from backend import services
from backend.dns import categories, essential
from backend.dns.decision import QueryContext, decide

router = APIRouter(tags=["DNS protection"])


# A page has to stay readable even if a list names hundreds of addresses on one site.
MAX_STOPPED = 5


def _stopped_as_dangerous() -> dict[str, list[str]]:
    """For each entry, the names the malware and phishing list stops right now: the entry
    itself, or parts of it such as the address its chat runs on.

    Worked out from the lists alone. A blocked help lookup is never recorded, so this is
    the only way a family can find out, and it says nothing about who tried. For the same
    reason it can't tell when a site is stopped because it *redirects* to a dangerous
    address: that is only known once somebody in the home has looked it up, and showing it
    would give that away.
    """
    proxy = services.dns_proxy
    if proxy is None or proxy.categories is None:
        return {}  # Home Radar isn't answering lookups, so it stops nothing
    sources = proxy.block_sources()
    parts = proxy.categories.listed_under(categories.THREAT, essential.DOMAINS)
    stopped: dict[str, list[str]] = {}
    for name in [*sorted(essential.DOMAINS), *parts]:
        entry = essential.match(name)
        names = stopped.setdefault(entry, []) if entry else []
        if entry is None or name in names or entry in names or len(names) >= MAX_STOPPED:
            continue  # once the entry is stopped, so is everything under it
        if decide(QueryContext(domain=name, block_sources=sources)).is_threat:
            names.append(name)
    return stopped


@router.get(
    "/dns/always-reachable",
    summary="Help sites and Wi-Fi calling names that no pause, bedtime or block can stop",
)
def always_reachable():
    stopped = _stopped_as_dangerous()
    return {
        "checked": essential.CHECKED,
        "removable": False,
        "logged": False,
        "groups": [
            {
                "id": group,
                "label": label,
                "services": [
                    {
                        "name": service.name,
                        "phone": service.phone,
                        "contact": service.contact,
                        "spanish": service.spanish,
                        "texts": service.texts,
                        "note": service.note,
                        "domains": list(service.domains),
                        "chat": list(service.chat),
                        "source": service.source,
                        "checked": service.checked,
                        "stopped_as_dangerous": [
                            name for entry in service.names for name in stopped.get(entry, [])
                        ],
                    }
                    for service in essential.SERVICES if service.group == group
                ],
            }
            for group, label in essential.GROUPS
        ],
    }
