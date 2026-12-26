"""Outbound URL validation preventing SSRF against metadata and unsafe targets."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import typing
from urllib.parse import urlparse

import httpcore
import httpx

from app.domain.errors import policy_denied

_LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
# IPv6-only mobile networks put the IPv4 address in the last 32 bits (NAT64, RFC 6052).
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
# Carrier-grade NAT shared space (RFC 6598); Python marks it neither private nor global.
_CGNAT = ipaddress.IPv4Network("100.64.0.0/10")


def _check_ip(ip_text: str, allow_loopback: bool, allow_private: bool) -> None:
    ip = ipaddress.ip_address(ip_text)
    if ip in _NAT64:
        ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        raise policy_denied("URL resolves to a blocked non-routable or metadata address.")
    if ip.is_loopback and not allow_loopback:
        raise policy_denied("Loopback URLs are blocked for this endpoint.")
    if (ip.is_private or ip in _CGNAT) and not ip.is_loopback and not allow_private:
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


class _CheckedBackend(httpcore.AsyncNetworkBackend):
    """Resolves the host itself and connects only to an address that passes ``_check_ip``.

    Closes the DNS-rebinding window between ``validate_outbound_url`` and the
    connect: the checked IP is the one dialled. TLS still uses the hostname for
    SNI and certificate checks (httpcore passes it to ``start_tls``).
    """

    def __init__(self, *, allow_loopback: bool, allow_private: bool) -> None:
        self._inner = httpcore.AnyIOBackend()
        self._allow_loopback = allow_loopback
        self._allow_private = allow_private

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: typing.Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            )
        except OSError as exc:
            raise httpcore.ConnectError(f"Hostname could not be resolved: {exc}") from exc
        addresses = list(dict.fromkeys(str(info[4][0]) for info in infos))
        for address in addresses:
            _check_ip(address, self._allow_loopback, self._allow_private)
        last_error: Exception = httpcore.ConnectError("No address to connect to.")
        for address in addresses:
            try:
                return await self._inner.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_error = exc
        raise last_error

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: typing.Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("Unix sockets are not permitted for outbound URLs.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def guarded_transport(
    *, allow_loopback: bool = False, allow_private: bool = False
) -> httpx.AsyncHTTPTransport:
    """httpx transport whose connections re-check the resolved IP at connect time."""
    transport = httpx.AsyncHTTPTransport()
    # shortcut: httpx 0.28/0.29 has no public network_backend option, so we set the pool's;
    # tests/unit/test_security.py fails if an httpx upgrade drops it.
    pool = typing.cast(typing.Any, transport)._pool
    pool._network_backend = _CheckedBackend(
        allow_loopback=allow_loopback, allow_private=allow_private
    )
    return transport
