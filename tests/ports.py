"""Loopback port numbers for tests that start real servers.

A DNS server needs the same number for UDP and TCP. Asking the system for a free
UDP port says nothing about TCP, so tests that did only that failed now and then
with "Address already in use" on a busy machine.
"""
from __future__ import annotations

import socket


def bind_pair(host: str = "127.0.0.1") -> tuple[socket.socket, socket.socket]:
    """A UDP and a TCP socket holding the same free port number."""
    for _ in range(500):
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            udp.bind((host, 0))
            tcp.bind((host, udp.getsockname()[1]))
        except OSError:
            udp.close()
            tcp.close()
            continue
        return udp, tcp
    raise RuntimeError("no port number is free for both UDP and TCP")


def free_port(host: str = "127.0.0.1") -> int:
    """A number free for both right now, for a server that binds it itself."""
    udp, tcp = bind_pair(host)
    port = udp.getsockname()[1]
    udp.close()
    tcp.close()
    return port
