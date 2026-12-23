"""Coverage-guided fuzzing (libFuzzer via atheris) of the DNS parse/decide/cache path.

python -m tests.fuzz.atheris_dns -max_total_time=300 -fork=4 -timeout=5 -rss_limit_mb=2048
"""

import sys
import tempfile
from pathlib import Path

import atheris

with atheris.instrument_imports():
    from dnslib import DNSRecord
    from backend.dns import proxy as P
    from backend.dns.blocklists import BlocklistManager, parse_blocklist
    from backend.dns.cache import DNSCache, cache_key

_bm = BlocklistManager(Path(tempfile.mkdtemp()) / "bl.txt")
_bm.replace({"blocked.test", "evil.net"})
_cache = DNSCache(8, 60)
OK = {
    "DNSError",
    "DNSLabelError",
    "ValueError",
    "IndexError",
    "error",
    "UnicodeError",
    "UnicodeDecodeError",
    "BufferError",
}


def one(data: bytes):
    fdp = atheris.FuzzedDataProvider(data)
    sel = fdp.ConsumeIntInRange(0, 2)
    raw = fdp.ConsumeBytes(fdp.remaining_bytes())
    try:
        if sel == 0:
            P.inspect_query(raw, _bm)
            P.error_response(raw)
            P.truncate_for_udp(raw, raw)
        elif sel == 1:
            _cache.put(cache_key(raw), raw)
            _cache.get(cache_key(raw), 1)
        else:
            parse_blocklist(raw.decode("utf-8", "replace"))
    except Exception as e:
        if type(e).__name__ not in OK:
            raise


if __name__ == "__main__":
    atheris.Setup(sys.argv, one)
    atheris.Fuzz()
