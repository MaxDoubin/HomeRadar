"""Shared helpers for the DNS fuzz harness: packet builders, mutators, reference oracles."""

from __future__ import annotations

import random
import socket
import string
import struct
import sys
from pathlib import Path

from dnslib import DNSRecord, QTYPE, EDNS0

ROOT = Path(__file__).resolve().parents[2]
FINDINGS = Path(__file__).resolve().parent / "findings"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ALL_QTYPES = sorted(set(QTYPE.reverse.values())) + [0, 65, 64, 99, 255, 256, 32768, 65535]
LDH = string.ascii_lowercase + string.digits + "-_"


def hexdump(b: bytes) -> str:
    return b.hex()


def rand_label(rng: random.Random, n: int | None = None) -> str:
    n = n or rng.choice([1, 2, 3, 5, 8, 12, 20, 40])
    return "".join(rng.choice(LDH) for _ in range(n)).strip("-") or "a"


def rand_domain(rng: random.Random, parents: list[str] | None = None) -> str:
    """A random LDH domain, often a subdomain of one of ``parents``."""
    base = (
        rng.choice(parents)
        if parents and rng.random() < 0.6
        else f"{rand_label(rng)}.{rng.choice(['com', 'net', 'test', 'org', 'io'])}"
    )
    for _ in range(rng.choice([0, 0, 1, 2, 5])):
        base = f"{rand_label(rng)}.{base}"
    return base


def case_scramble(rng: random.Random, name: str) -> str:
    return "".join(c.upper() if rng.random() < 0.5 else c for c in name)


def build_query(
    name: str,
    qtype: int | str = "A",
    qid: int | None = None,
    rd: int = 1,
    edns: int | None = None,
    do: bool = False,
) -> bytes:
    q = DNSRecord.question(name, "A")
    q.questions[0].qtype = qtype if isinstance(qtype, int) else QTYPE.reverse.get(qtype, 1)
    q.header.id = qid if qid is not None else random.getrandbits(16)
    q.header.rd = rd
    if edns is not None:
        q.add_ar(EDNS0(udp_len=edns, flags="do" if do else ""))
    return q.pack()


def raw_name(labels: list[bytes]) -> bytes:
    out = b""
    for lab in labels:
        out += bytes([len(lab)]) + lab
    return out + b"\x00"


def raw_query(
    labels: list[bytes],
    qtype: int = 1,
    qclass: int = 1,
    qid: int = 0x1234,
    flags: int = 0x0100,
    qd: int | None = None,
    extra: bytes = b"",
    ar: int = 0,
) -> bytes:
    """Hand-built packet that dnslib's builder would never emit (odd label bytes, lying counts)."""
    hdr = struct.pack("!HHHHHH", qid, flags, 1 if qd is None else qd, 0, 0, ar)
    return hdr + raw_name(labels) + struct.pack("!HH", qtype, qclass) + extra


# ---------------------------------------------------------------- mutator
def mutate(rng: random.Random, pkt: bytes) -> bytes:
    """Structure-aware mutation of a DNS packet (header fields, labels, pointers, counts, EDNS)."""
    b = bytearray(pkt)
    for _ in range(rng.choice([1, 1, 2, 3, 6])):
        op = rng.randrange(14)
        if not b:
            b = bytearray(rng.randbytes(rng.randrange(0, 40)))
            continue
        if op == 0:  # flip a bit
            i = rng.randrange(len(b))
            b[i] ^= 1 << rng.randrange(8)
        elif op == 1:  # random byte
            b[rng.randrange(len(b))] = rng.randrange(256)
        elif op == 2:  # truncate
            del b[rng.randrange(len(b)) :]
        elif op == 3:  # header count lies
            if len(b) >= 12:
                off = rng.choice([4, 6, 8, 10])
                b[off : off + 2] = rng.choice(
                    [0, 1, 2, 3, 255, 0xFFFF, rng.getrandbits(16)]
                ).to_bytes(2, "big")
        elif op == 4:  # flags: QR / opcode / TC / rcode
            if len(b) >= 4:
                b[2] = rng.randrange(256)
                b[3] = rng.randrange(256)
        elif op == 5:  # insert compression pointer (self loops, forward, backward)
            if len(b) > 14:
                i = rng.randrange(12, len(b))
                target = rng.choice([12, i, i + 1, 0, 0x3FFF, rng.randrange(len(b))])
                b[i : i + 2] = (0xC000 | target).to_bytes(2, "big")
        elif op == 6:  # label length abuse
            if len(b) > 12:
                b[12] = rng.choice([0, 63, 64, 0x40, 0x80, 0xBF, 0xC0, 0xFF, rng.randrange(256)])
        elif op == 7:  # insert random bytes
            i = rng.randrange(len(b) + 1)
            b[i:i] = rng.randbytes(rng.randrange(1, 32))
        elif op == 8:  # delete a span
            i = rng.randrange(len(b))
            del b[i : i + rng.randrange(1, 16)]
        elif op == 9:  # append junk
            b += rng.randbytes(rng.randrange(1, 600))
        elif op == 10:  # duplicate body
            b += bytes(b[12:])
        elif op == 11:  # qtype/class
            if len(b) >= 17:
                b[-4:] = struct.pack(
                    "!HH",
                    rng.choice(ALL_QTYPES),
                    rng.choice([1, 3, 4, 254, 255, rng.getrandbits(16)]),
                )
        elif op == 12:  # huge EDNS payload size field in an appended OPT
            b += b"\x00" + struct.pack(
                "!HHIH", 41, rng.choice([512, 4096, 65535, 0, 1]), rng.getrandbits(32), 0
            )
        else:  # NUL / high bytes inside the name
            if len(b) > 13:
                i = rng.randrange(13, min(len(b), 40))
                b[i] = rng.choice([0, 0x2E, 0x5C, 0x2A, 0xFF, 0xE9])
    return bytes(b[: rng.choice([4096, 70000])])


def seed_packet(rng: random.Random, parents: list[str] | None = None) -> bytes:
    name = rand_domain(rng, parents)
    while len(name) > 200:
        name = name.split(".", 1)[1]
    if rng.random() < 0.3:
        name = case_scramble(rng, name)
    if rng.random() < 0.2:
        name += "."
    return build_query(
        name,
        rng.choice(["A", "AAAA", "TXT", "ANY", "HTTPS", "SVCB", "MX", "NS", "CNAME", "SOA", "PTR"]),
        edns=rng.choice([None, None, 512, 1232, 4096, 65535]),
        do=rng.random() < 0.3,
    )


def hostile_label_name(rng: random.Random, parent: str) -> bytes:
    """A query for a subdomain of ``parent`` whose first label holds bytes outside [a-z0-9-_]."""
    bad = rng.choice(
        [
            b"*",
            b"a b",
            b"+",
            b"=",
            b"/",
            b"\xe9",
            b"\xff\xfe",
            b"\x00",
            b"\x01",
            b"%41",
            b"a\\b",
            b"a.b",
            b"\xe2\x84\xaa",
        ]
    )
    labels = [bad + rand_label(rng).encode()] + [p.encode() for p in parent.split(".")]
    return raw_query(labels, qid=rng.getrandbits(16))


# ---------------------------------------------------------------- reference oracle
def ref_blocked(domain_wire: str, blocked: set[str]) -> bool:
    """Spec-level truth: a name is blocked when any suffix (>= 2 labels) is in the set. Case-insensitive, trailing dot ignored."""
    d = domain_wire.lower().rstrip(".")
    labels = d.split(".")
    return any(".".join(labels[i:]) in blocked for i in range(len(labels) - 1))


def udp_roundtrip(
    pkt: bytes, addr: tuple[str, int], timeout: float = 2.0, src: str = "127.0.0.1"
) -> bytes | None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind((src, 0))
        s.settimeout(timeout)
        s.sendto(pkt, addr)
        try:
            return s.recvfrom(65535)[0]
        except OSError:
            return None


def tcp_roundtrip(
    pkt: bytes, addr: tuple[str, int], timeout: float = 3.0, src: str = "127.0.0.1"
) -> bytes | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind((src, 0))
            s.settimeout(timeout)
            s.connect(addr)
            s.sendall(len(pkt).to_bytes(2, "big") + pkt)
            hdr = b""
            while len(hdr) < 2:
                c = s.recv(2 - len(hdr))
                if not c:
                    return None
                hdr += c
            n = int.from_bytes(hdr, "big")
            body = b""
            while len(body) < n:
                c = s.recv(n - len(body))
                if not c:
                    return None
                body += c
            return body
    except OSError:
        return None
