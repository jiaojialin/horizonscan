"""Network address order: IPv4 first on machines where IPv6 does not connect.

Python connects to a site's addresses in the order the system lists them, usually IPv6 first, and moves on
only when an attempt times out. Browsers and curl try both at once, so a broken IPv6 route goes unnoticed
there; in Python every site with an IPv6 address stalls, about a minute per new connection (measured on the
Mac mini: the Gemini API 61 s, a Hugging Face feed 57 s, Gmail SMTP 22 s; 0.2 s each over IPv4).

prefer_ipv4_if_needed() checks once whether IPv6 connects. If not, it wraps socket.getaddrinfo so IPv4
addresses come first. That covers every library (httpx, the Anthropic and Gemini SDKs, smtplib, urllib),
and IPv6 addresses stay in the list, so a site with only IPv6 still works. Setting http.ip_family: "ipv4"
always puts IPv4 first; "any" leaves the system order alone.
"""
from __future__ import annotations

import logging
import socket

log = logging.getLogger("horizonscan.net")

# Public IPv6 addresses to test with (Cloudflare and Google DNS, port 443).
IPV6_PROBES = [("2606:4700:4700::1111", 443), ("2001:4860:4860::8888", 443)]

_original_getaddrinfo = socket.getaddrinfo
_installed = False


def ipv6_works(timeout: float = 1.5) -> bool:
    """Whether this machine can open an IPv6 connection at all."""
    for host, port in IPV6_PROBES:
        try:
            socket.create_connection((host, port), timeout=timeout).close()
            return True
        except OSError:
            continue
    return False


def _ipv4_first(*args, **kwargs):
    infos = _original_getaddrinfo(*args, **kwargs)
    return sorted(infos, key=lambda info: 0 if info[0] == socket.AF_INET else 1)  # stable: keeps each family's order


def install_ipv4_first() -> None:
    global _installed
    if not _installed:
        socket.getaddrinfo = _ipv4_first
        _installed = True


def prefer_ipv4_if_needed(family: str | None = None) -> bool:
    """Put IPv4 first when IPv6 does not connect (or always, for "ipv4"). Returns whether it did."""
    if family is None:
        from .config import get_config

        family = str(get_config().http.get("ip_family", "auto"))
    family = family.lower()
    if family == "any":
        return False
    if family != "ipv4" and ipv6_works():
        return False
    install_ipv4_first()
    log.info("IPv6 %s: connecting over IPv4 first", "set off in config" if family == "ipv4" else "does not connect")
    return True
