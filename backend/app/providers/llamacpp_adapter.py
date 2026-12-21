"""Extensible stub adapter for future local llama.cpp integration (Milestone M10)."""

from __future__ import annotations

from collections.abc import AsyncIterator

from app.domain.enums import ProviderType
from app.domain.errors import not_implemented
from app.providers.base import (
    CompletionRequest,
    CompletionResponse,
    ModelInfo,
    ProviderAdapter,
    ProviderTestResult,
    StreamChunk,
)


class LlamaCppAdapter(ProviderAdapter):
    """Reserved slot for local llama.cpp inference — implemented separately in M10."""

    @property
    def provider_type(self) -> ProviderType:
        return ProviderType.LLAMACPP

    async def list_models(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float = 20.0,
    ) -> list[ModelInfo]:
        raise not_implemented("Local llama.cpp adapter is scheduled for Milestone M10.")

    async def test_connection(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float = 15.0,
    ) -> ProviderTestResult:
        return ProviderTestResult(
            status="error",
            latency_ms=0,
            message="Local llama.cpp integration is scheduled for Milestone M10.",
            model_count=None,
        )

    async def complete(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> CompletionResponse:
        raise not_implemented("Local llama.cpp adapter is scheduled for Milestone M10.")

    async def stream(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> AsyncIterator[StreamChunk]:
        yield StreamChunk(
            type="error",
            error_code="NOT_IMPLEMENTED",
            error_message="Local llama.cpp adapter is scheduled for Milestone M10.",
        )
