"""Launch the unmodified Home Radar app for load tests, with LAN discovery neutered.

backend.main._run_discovery would ARP-scan, send mDNS/SSDP multicast and port-probe real
hosts, which violates the loopback-only rule (and would overwrite the seeded 127.0.x.y device
IPs). The only change made here is replacing that one function with a no-op in-process; the
application source is untouched. Everything else (DNS proxy, trust loop, maintenance loop,
WebSocket, middleware) is the real code.
"""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import uvicorn
from backend import config, main

main._run_discovery = lambda: None
uvicorn.run(main.app, host=config.API_HOST, port=config.API_PORT, reload=False, log_level="warning")
