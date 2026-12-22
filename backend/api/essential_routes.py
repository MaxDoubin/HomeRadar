"""The "always reachable" list, shown openly to the household (backend/dns/essential.py)."""
from __future__ import annotations

from fastapi import APIRouter

from backend import services
from backend.dns import categories, essential
from backend.dns.decision import QueryContext, decide

router = APIRouter(tags=["DNS protection"])


def _stopped_as_dangerous(domains: tuple[str, ...]) -> list[str]:
    """Entries the malware and phishing list stops right now.

    Worked out from the lists alone. A blocked help lookup is never recorded, so this is
    the only way a family can find out, and it says nothing about who tried.
    """
    proxy = services.dns_proxy
    sources = proxy.block_sources() if proxy is not None else [services.blocklists]
    return [
        domain for domain in domains
        if categories.is_threat(decide(QueryContext(domain=domain, block_sources=sources)).category)
    ]


@router.get(
    "/dns/always-reachable",
    summary="Help sites and Wi-Fi calling names that no pause, bedtime or block can stop",
)
def always_reachable():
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
                        "domains": list(service.domains),
                        "source": service.source,
                        "checked": service.checked,
                        "stopped_as_dangerous": _stopped_as_dangerous(service.domains),
                    }
                    for service in essential.SERVICES if service.group == group
                ],
            }
            for group, label in essential.GROUPS
        ],
    }
