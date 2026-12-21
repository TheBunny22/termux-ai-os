"""Unified provider adapter contract and normalized request/response DTOs."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Literal

from pydantic import BaseModel, Field

from app.domain.enums import ProviderType


class ModelInfo(BaseModel):
    """Normalized model metadata returned by dynamic discovery."""

    id: str
    name: str
    provider_type: ProviderType
    context_window: int | None = None


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class CompletionRequest(BaseModel):
    model: str = Field(min_length=1, max_length=160)
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=1, le=128000)
    timeout_sec: float = Field(default=60.0, ge=1.0, le=300.0)


class TokenUsage(BaseModel):
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class CompletionResponse(BaseModel):
    text: str
    model: str
    provider_type: ProviderType
    usage: TokenUsage = Field(default_factory=TokenUsage)
    finish_reason: str | None = None


class StreamChunk(BaseModel):
    type: Literal["text_delta", "usage", "done", "error"]
    delta: str = ""
    usage: TokenUsage | None = None
    finish_reason: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class ProviderTestResult(BaseModel):
    status: Literal["ok", "error"]
    latency_ms: int
    message: str
    model_count: int | None = None


class ProviderAdapter(ABC):
    """Interchangeable adapter protocol for all LLM providers."""

    @property
    @abstractmethod
    def provider_type(self) -> ProviderType:
        """Canonical provider identifier."""

    @abstractmethod
    async def list_models(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float = 20.0,
    ) -> list[ModelInfo]:
        """Discover models exposed by the configured provider."""

    @abstractmethod
    async def test_connection(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float = 15.0,
    ) -> ProviderTestResult:
        """Validate connectivity and API credentials safely."""

    @abstractmethod
    async def complete(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> CompletionResponse:
        """Execute a single-shot completion request."""

    @abstractmethod
    def stream(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> AsyncIterator[StreamChunk]:
        """Stream normalized completion chunks asynchronously."""
