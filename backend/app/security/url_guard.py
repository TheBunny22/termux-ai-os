"""Outbound URL validation preventing SSRF against metadata and unsafe targets."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from app.domain.errors import policy_denied

_LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
# IPv6-only mobile networks put the IPv4 address in the last 32 bits (NAT64, RFC 6052).
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")


def _check_ip(ip_text: str, allow_loopback: bool, allow_private: bool) -> None:
    ip = ipaddress.ip_address(ip_text)
    if ip in _NAT64:
        ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        raise policy_denied("URL resolves to a blocked non-routable or metadata address.")
    if ip.is_loopback and not allow_loopback:
        raise policy_denied("Loopback URLs are blocked for this endpoint.")
    if ip.is_private and not ip.is_loopback and not allow_private:
        raise policy_denied("Private network URLs are blocked by SSRF policy.")


def validate_outbound_url(
    url: str,
    *,
    allow_loopback_http: bool = False,
    allow_public_http: bool = False,
    allow_private: bool = False,
    resolve_dns: bool = False,
) -> str:
    """Validate provider/MCP/research URLs against scheme and IP SSRF rules.

    DNS resolution (resolve_dns=True) uses blocking socket.getaddrinfo and runs
    at provider/MCP registration time (admin-only, infrequent) — not on the
    per-request hot path.
    """
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()

    if not host:
        raise policy_denied("URL must include a valid hostname.")

    is_loopback_host = host in _LOOPBACK_NAMES
    allowed_http = scheme == "http" and (
        allow_public_http or (allow_loopback_http and is_loopback_host)
    )
    if scheme != "https" and not allowed_http:
        raise policy_denied(
            "Only https:// URLs are permitted (loopback http:// allowed only where configured)."
        )

    if parsed.username or parsed.password:
        raise policy_denied("Embedded URL credentials are not permitted.")

    try:
        _check_ip(host, allow_loopback=allow_loopback_http, allow_private=allow_private)
    except ValueError:
        if is_loopback_host and not allow_loopback_http:
            raise policy_denied("Loopback URLs are blocked for this endpoint.") from None
        if resolve_dns:
            try:
                infos = socket.getaddrinfo(host, parsed.port or (443 if scheme == "https" else 80))
            except OSError:
                raise policy_denied("Hostname could not be resolved.") from None
            for info in infos:
                sockaddr = info[4]
                if sockaddr:
                    _check_ip(
                        str(sockaddr[0]),
                        allow_loopback=allow_loopback_http,
                        allow_private=allow_private,
                    )

    return cleaned
