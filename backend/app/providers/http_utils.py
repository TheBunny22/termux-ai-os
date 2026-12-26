"""Shared HTTP retry, timeout, SSRF-guard, and secret-safe error helpers."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from app.domain.errors import AppError
from app.security.redaction import redact_text
from app.security.url_guard import guarded_transport, validate_outbound_url

# 529 is Anthropic's "overloaded" status.
_RETRYABLE_STATUSES = frozenset({429, 502, 503, 504, 529})


def is_retryable_status(status_code: int) -> bool:
    """True for upstream statuses that normally clear up on their own."""
    return status_code in _RETRYABLE_STATUSES


def sanitize_provider_error(
    message: str,
    *,
    api_key: str,
    status_code: int | None = None,
) -> AppError:
    """Map upstream HTTP/network errors to safe normalized AppErrors with redaction."""
    safe_msg = redact_text(message, extra_secrets=(api_key,))[:400]
    if status_code in (401, 403):
        return AppError(
            "PROVIDER_AUTH_ERROR",
            f"Provider rejected API credentials ({status_code}). {safe_msg}".strip(),
            status_code=502,
        )
    if status_code == 429:
        return AppError(
            "PROVIDER_RATE_LIMITED",
            f"Provider rate limit exceeded (429). {safe_msg}".strip(),
            status_code=502,
        )
    if status_code is not None:
        return AppError(
            "PROVIDER_ERROR",
            f"Provider request failed ({status_code}). {safe_msg}".strip(),
            status_code=502,
        )
    return AppError("PROVIDER_ERROR", safe_msg or "Provider request failed.", status_code=502)


def make_client(
    *,
    base_url: str,
    timeout_sec: float,
    allow_loopback_http: bool = False,
    allow_private: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    """Construct a hardened async HTTP client (SSRF checked, redirects disabled)."""
    safe_base = validate_outbound_url(
        base_url,
        allow_loopback_http=allow_loopback_http,
        allow_private=allow_private,
        resolve_dns=True,
    ).rstrip("/")
    timeout = httpx.Timeout(timeout_sec, connect=min(10.0, timeout_sec))
    return httpx.AsyncClient(
        base_url=safe_base,
        timeout=timeout,
        follow_redirects=False,
        transport=transport
        or guarded_transport(allow_loopback=allow_loopback_http, allow_private=allow_private),
    )


async def request_json_with_retry(
    send_once: Callable[[], Awaitable[httpx.Response]],
    *,
    api_key: str,
    max_retries: int = 2,
    backoff_base_sec: float = 0.25,
) -> dict[str, Any]:
    """Execute an upstream HTTP call with bounded retries on transient failures only."""
    last_error: AppError | None = None
    for attempt in range(max_retries + 1):
        try:
            response = await send_once()
        except httpx.TimeoutException:
            last_error = sanitize_provider_error(
                "Provider request timed out.",
                api_key=api_key,
            )
            if attempt < max_retries:
                await asyncio.sleep(backoff_base_sec * (2**attempt))
                continue
            raise last_error from None
        except httpx.HTTPError as exc:
            last_error = sanitize_provider_error(
                str(exc) or type(exc).__name__,
                api_key=api_key,
            )
            if attempt < max_retries:
                await asyncio.sleep(backoff_base_sec * (2**attempt))
                continue
            raise last_error from None

        if is_retryable_status(response.status_code) and attempt < max_retries:
            await asyncio.sleep(backoff_base_sec * (2**attempt))
            continue

        if response.status_code >= 400:
            raw_detail = ""
            try:
                body = response.json()
                if isinstance(body, dict):
                    err = body.get("error")
                    if isinstance(err, dict):
                        raw_detail = str(err.get("message", ""))
                    elif isinstance(err, str):
                        raw_detail = err
            except Exception:
                raw_detail = response.text[:200]
            raise sanitize_provider_error(
                raw_detail,
                api_key=api_key,
                status_code=response.status_code,
            )

        data = response.json()
        if not isinstance(data, dict):
            raise sanitize_provider_error("Provider returned non-object JSON.", api_key=api_key)
        return data

    raise last_error or sanitize_provider_error("Provider request failed.", api_key=api_key)
