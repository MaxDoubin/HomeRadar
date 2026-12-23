"""Process-wide service objects shared by API and background workers."""
from __future__ import annotations

from typing import TYPE_CHECKING

from backend.dns.blocklists import BlocklistManager

if TYPE_CHECKING:
    from backend.dns.proxy import DNSProxy

from backend.dns.category_lists import CategoryManager  # noqa: E402
from backend.wake import Wake  # noqa: E402

blocklists = BlocklistManager()
categories = CategoryManager()
dns_proxy: DNSProxy | None = None
# Woken when a choice needs a list that is not here yet (see main._blocklist_loop).
list_downloads = Wake()


def block_sources() -> list:
    """The block lists in force: the running filter's own, or the ones it would use."""
    if dns_proxy is not None:
        return dns_proxy.block_sources()
    from backend.dns.proxy import household_sources

    return household_sources(blocklists, categories)
