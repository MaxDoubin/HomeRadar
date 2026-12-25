"""Fast fake upstream DNS server (127.0.0.1 only). Answers every A/AAAA instantly.

Multiple SO_REUSEPORT UDP sockets, one thread each. TTL is deterministic per name in
[30, 600] so the proxy's cache sees realistic expiry churn. Optional TCP is not needed.
"""

import argparse
import socket
import threading
import zlib

from dnslib import A, AAAA, DNSRecord, QTYPE, RR

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=15353)
ap.add_argument("--threads", type=int, default=2)
a = ap.parse_args()
count = [0]


def serve():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    s.bind(("127.0.0.1", a.port))
    while True:
        data, peer = s.recvfrom(4096)
        try:
            q = DNSRecord.parse(data)
            qn = q.questions[0]
            h = zlib.crc32(str(qn.qname).encode())
            ttl = 30 + h % 570
            r = q.reply()
            if qn.qtype == QTYPE.AAAA:
                r.add_answer(
                    RR(qn.qname, QTYPE.AAAA, ttl=ttl, rdata=AAAA("2001:db8::%x" % (h & 0xFFFF)))
                )
            else:
                r.add_answer(
                    RR(
                        qn.qname,
                        QTYPE.A,
                        ttl=ttl,
                        rdata=A("93.184.%d.%d" % ((h >> 8) & 255, h & 255)),
                    )
                )
            s.sendto(r.pack(), peer)
            count[0] += 1
        except Exception:
            pass


for _ in range(a.threads):
    threading.Thread(target=serve, daemon=True).start()
print(f"fake upstream on 127.0.0.1:{a.port}", flush=True)
threading.Event().wait()
