"""Server-side request guard (SSRF): the crawler only reads the public web.

A research URL can come from the user, from a search API or from a redirect. Without this
check a URL such as ``http://localhost:5434/``, ``http://10.0.0.5/admin`` or the cloud metadata
address ``http://169.254.169.254/`` would be fetched by the server and its content shown back
to the user. Every URL (and every redirect hop) must:

* use http or https on the standard ports (80, 443, or none given);
* carry no user name or password;
* name a host that is not, and does not resolve to, a loopback, private, link-local,
  carrier-grade NAT, multicast, reserved or unspecified address.

A host name that does not resolve is allowed through: the connection then fails by itself.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

ALLOWED_PORTS = {None, 80, 443}
BLOCKED_HOSTS = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback", "metadata.google.internal"}


class BlockedURL(httpx.RequestError):
    """Raised for a request the guard refuses (a subclass of httpx.HTTPError, so callers that
    already handle network errors record it as a failed fetch)."""


def _bad_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified


def blocked_reason(url: str) -> str | None:
    """Why this URL may not be fetched, or None when it is a public web address."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return "malformed URL"
    if parts.scheme not in ("http", "https"):
        return f"scheme {parts.scheme or '(none)'} is not allowed"
    if parts.username or parts.password:
        return "credentials in the URL are not allowed"
    if port not in ALLOWED_PORTS:
        return f"port {port} is not allowed"
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        return "no host"
    if host in BLOCKED_HOSTS or host.endswith((".localhost", ".internal", ".local")):
        return "internal host name"
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        return "private or reserved address" if _bad_ip(literal) else None
    try:
        infos = socket.getaddrinfo(host, port or (443 if parts.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError):
        return None  # does not resolve: the request fails on its own
    for info in infos:
        try:
            if _bad_ip(ipaddress.ip_address(info[4][0].split("%")[0])):
                return "host resolves to a private or reserved address"
        except ValueError:
            continue
    return None


def check_request(request: httpx.Request) -> None:
    """httpx ``request`` event hook: runs for the first request and every redirect hop."""
    reason = blocked_reason(str(request.url))
    if reason:
        raise BlockedURL(f"blocked: {reason}", request=request)
