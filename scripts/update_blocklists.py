#!/usr/bin/env python3
"""Download the block lists and the website categories the household uses, then exit.

The daily systemd timer runs this; the running service notices the new files by itself.
It fails only when there is still nothing to block with afterwards: a source that is
briefly unreachable keeps its earlier copy.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import config  # noqa: E402
from backend.db import get_conn, init_db  # noqa: E402
from backend.monitor import blocklist_status  # noqa: E402
from backend.services import blocklists, categories  # noqa: E402


def main() -> int:
    if not config.LIST_DOWNLOADS:
        print("HOMERADAR_LIST_DOWNLOADS=false: nothing was downloaded")
        return 0
    init_db()
    with get_conn() as connection:
        wanted = categories.wanted(connection)
    results = blocklists.update() + categories.update(wanted)
    with get_conn() as connection:
        blocklist_status.record_results(connection, results)
    for result in results:
        print(f"{result.status:5} {result.domain_count:8} {result.source}")
    print(f"active domains: {blocklists.count}")
    if not blocklists.count:
        print("No blocklist could be downloaded. Is this computer online?", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
