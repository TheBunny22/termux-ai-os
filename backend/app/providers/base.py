"""Unified provider adapter contract and normalized request/response DTOs."""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.domain.enums import ProviderType
from app.domain.errors import AppError


class ModelInfo(BaseModel):
    """Normalized model metadata returned by dynamic discovery."""

    id: str
    name: str
    provider_type: ProviderType
    context_window: int | None = None


class ToolSpec(BaseModel):
    """Provider-neutral function/tool schema passed to models."""

    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"})


class ToolCallRequest(BaseModel):
    """Normalized tool invocation emitted by an LLM adapter."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCallRequest] | None = None
    tool_call_id: str | None = None
    tool_name: str | None = None


class CompletionRequest(BaseModel):
    model: str = Field(min_length=1, max_length=160)
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=1, le=128000)
    timeout_sec: float = Field(default=120.0, ge=1.0, le=300.0)
    tools: list[ToolSpec] | None = None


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
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)


class StreamChunk(BaseModel):
    type: Literal["text_delta", "tool_call", "usage", "done", "error"]
    delta: str = ""
    tool_call: ToolCallRequest | None = None
    usage: TokenUsage | None = None
    finish_reason: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False


def with_wire_names(request: CompletionRequest) -> tuple[CompletionRequest, dict[str, str]]:
    """Rename tools for the provider and return ``{sent name: our name}``.

    OpenAI and Claude reject a request whose tool names contain anything but letters, digits,
    ``_`` and ``-``; OpenAI also stops at 64 characters. Ours contain dots.
    """
    ours: dict[str, str] = {}
    sent: dict[str, str] = {}

    def rename(name: str) -> str:
        if name not in sent:
            wire = re.sub(r"[^a-zA-Z0-9_-]", "_", name)
            if len(wire) > 64 or wire in ours:
                wire = f"{wire[:55]}_{hashlib.sha256(name.encode()).hexdigest()[:8]}"
            sent[name] = wire
            ours[wire] = name
        return sent[name]

    tools = [t.model_copy(update={"name": rename(t.name)}) for t in request.tools or []]
    messages = [
        m.model_copy(
            update={
                "tool_name": rename(m.tool_name) if m.tool_name else None,
                "tool_calls": [
                    c.model_copy(update={"name": rename(c.name)}) for c in m.tool_calls or []
                ]
                or None,
            }
        )
        for m in request.messages
    ]
    return request.model_copy(update={"tools": tools or None, "messages": messages}), ours


def parse_vectors(items: Any, field: str, expected: int) -> list[list[float]]:
    """Validate an embeddings response: ``expected`` items, each with numbers in ``field``."""
    try:
        vectors = [[float(x) for x in item[field]] for item in items]
    except (KeyError, TypeError, ValueError):
        vectors = []
    if len(vectors) != expected or not all(vectors):
        raise AppError(
            "PROVIDER_ERROR", "Provider returned an invalid embeddings response.", status_code=502
        )
    return vectors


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

    async def embed(
        self, texts: list[str], *, model: str, base_url: str, api_key: str
    ) -> list[list[float]]:
        """Return one embedding vector per text, in order."""
        raise AppError(
            "EMBEDDINGS_UNSUPPORTED", "This provider does not offer embeddings.", status_code=400
        )

    @abstractmethod
    def stream(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> AsyncIterator[StreamChunk]:
        """Stream normalized completion chunks asynchronously."""
