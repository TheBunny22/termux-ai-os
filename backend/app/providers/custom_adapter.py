"""Extensible Custom Provider adapter delegating to OpenAI- or Anthropic-compatible protocols."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.domain.enums import ProviderType
from app.providers.anthropic_adapter import AnthropicAdapter
from app.providers.base import (
    CompletionRequest,
    CompletionResponse,
    ModelInfo,
    ProviderAdapter,
    ProviderTestResult,
    StreamChunk,
)
from app.providers.openai_compatible import OpenAICompatibleAdapter

_FORBIDDEN_CUSTOM_HEADERS = frozenset(
    {
        "host",
        "content-length",
        "transfer-encoding",
        "connection",
        "authorization",
        "x-api-key",
        "x-goog-api-key",
        "cookie",
        "proxy-authorization",
    }
)


def sanitize_custom_headers(raw: Any) -> dict[str, str]:
    """Keep only safe non-auth string headers."""
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, str] = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not isinstance(v, str):
            continue
        name = k.strip()
        if not name or name.lower() in _FORBIDDEN_CUSTOM_HEADERS or len(name) > 80:
            continue
        if "\r" in name or "\n" in name or "\r" in v or "\n" in v:
            continue
        clean[name] = v[:256]
    return clean


def build_custom_adapter(
    options: dict[str, Any],
    *,
    allow_private: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ProviderAdapter:
    """Instantiate the protocol-specific adapter for a user-defined custom provider."""
    protocol = str(options.get("protocol", "openai_compatible")).strip().lower()
    allow_loopback_http = bool(options.get("allow_loopback_http", False))
    extra_headers = sanitize_custom_headers(options.get("custom_headers"))
    if protocol == "anthropic_compatible":
        return AnthropicAdapter(
            ProviderType.CUSTOM,
            extra_headers=extra_headers,
            transport=transport,
            allow_loopback_http=allow_loopback_http,
            allow_private=allow_private,
            max_retries=1,
        )
    return OpenAICompatibleAdapter(
        ProviderType.CUSTOM,
        extra_headers=extra_headers,
        transport=transport,
        allow_loopback_http=allow_loopback_http,
        allow_private=allow_private,
        max_retries=1,
    )


class CustomProviderAdapter(ProviderAdapter):
    """Default registry slot for custom providers (real options injected by ProviderService)."""

    def __init__(
        self,
        *,
        options: dict[str, Any] | None = None,
        allow_private: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._delegate = build_custom_adapter(
            options or {},
            allow_private=allow_private,
            transport=transport,
        )

    @property
    def provider_type(self) -> ProviderType:
        return ProviderType.CUSTOM

    async def list_models(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float = 20.0,
    ) -> list[ModelInfo]:
        return await self._delegate.list_models(
            base_url=base_url, api_key=api_key, timeout_sec=timeout_sec
        )

    async def test_connection(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float = 15.0,
    ) -> ProviderTestResult:
        return await self._delegate.test_connection(
            base_url=base_url, api_key=api_key, timeout_sec=timeout_sec
        )

    async def complete(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> CompletionResponse:
        return await self._delegate.complete(request, base_url=base_url, api_key=api_key)

    async def embed(
        self, texts: list[str], *, model: str, base_url: str, api_key: str
    ) -> list[list[float]]:
        return await self._delegate.embed(texts, model=model, base_url=base_url, api_key=api_key)

    async def stream(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> AsyncIterator[StreamChunk]:
        async for chunk in self._delegate.stream(request, base_url=base_url, api_key=api_key):
            yield chunk
