"""Process-wide service objects shared by API and background workers."""
from __future__ import annotations

from typing import TYPE_CHECKING

from backend.dns.blocklists import BlocklistManager

if TYPE_CHECKING:
    from backend.dns.proxy import DNSProxy

from backend.dns.category_lists import CategoryManager  # noqa: E402

blocklists = BlocklistManager()
categories = CategoryManager()
dns_proxy: DNSProxy | None = None
