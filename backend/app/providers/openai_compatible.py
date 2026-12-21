"""Reusable OpenAI-compatible wire-protocol adapter base."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.domain.enums import ProviderType
from app.domain.errors import AppError
from app.providers.base import (
    CompletionRequest,
    CompletionResponse,
    ModelInfo,
    ProviderAdapter,
    ProviderTestResult,
    StreamChunk,
    TokenUsage,
)
from app.providers.http_utils import make_client, request_json_with_retry, sanitize_provider_error


def _parse_usage(raw: Any) -> TokenUsage:
    if not isinstance(raw, dict):
        return TokenUsage()
    prompt = raw.get("prompt_tokens")
    completion = raw.get("completion_tokens")
    total = raw.get("total_tokens")
    return TokenUsage(
        prompt_tokens=int(prompt) if isinstance(prompt, int) else None,
        completion_tokens=int(completion) if isinstance(completion, int) else None,
        total_tokens=int(total) if isinstance(total, int) else None,
    )


class OpenAICompatibleAdapter(ProviderAdapter):
    """Shared implementation for OpenAI, OpenRouter, and DeepSeek APIs."""

    def __init__(
        self,
        provider_type: ProviderType,
        *,
        extra_headers: dict[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        allow_loopback_http: bool = False,
        allow_private: bool = False,
        max_retries: int = 2,
    ) -> None:
        self._provider_type = provider_type
        self._extra_headers = extra_headers or {}
        self._transport = transport
        self._allow_loopback_http = allow_loopback_http
        self._allow_private = allow_private
        self._max_retries = max_retries

    @property
    def provider_type(self) -> ProviderType:
        return self._provider_type

    def _headers(self, api_key: str) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        headers.update(self._extra_headers)
        return headers

    def _client(self, base_url: str, timeout_sec: float) -> httpx.AsyncClient:
        return make_client(
            base_url=base_url,
            timeout_sec=timeout_sec,
            allow_loopback_http=self._allow_loopback_http,
            allow_private=self._allow_private,
            transport=self._transport,
        )

    async def list_models(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float = 20.0,
    ) -> list[ModelInfo]:
        async with self._client(base_url, timeout_sec) as client:
            data = await request_json_with_retry(
                lambda: client.get("/models", headers=self._headers(api_key)),
                api_key=api_key,
                max_retries=self._max_retries,
            )

        raw_items = data.get("data", [])
        if not isinstance(raw_items, list):
            return []
        models: list[ModelInfo] = []
        for item in raw_items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            model_id = str(item["id"])
            ctx_raw = item.get("context_length") or item.get("context_window")
            models.append(
                ModelInfo(
                    id=model_id,
                    name=str(item.get("name") or model_id),
                    provider_type=self._provider_type,
                    context_window=int(ctx_raw) if isinstance(ctx_raw, int) else None,
                )
            )
        return models

    async def test_connection(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float = 15.0,
    ) -> ProviderTestResult:
        started = time.monotonic()
        try:
            models = await self.list_models(
                base_url=base_url,
                api_key=api_key,
                timeout_sec=timeout_sec,
            )
            elapsed_ms = int((time.monotonic() - started) * 1000)
            return ProviderTestResult(
                status="ok",
                latency_ms=elapsed_ms,
                message=f"Connection verified ({len(models)} model(s) available).",
                model_count=len(models),
            )
        except AppError as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            return ProviderTestResult(
                status="error",
                latency_ms=elapsed_ms,
                message=exc.message,
                model_count=None,
            )

    async def complete(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> CompletionResponse:
        body: dict[str, Any] = {
            "model": request.model,
            "messages": [m.model_dump() for m in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": False,
        }
        async with self._client(base_url, request.timeout_sec) as client:
            data = await request_json_with_retry(
                lambda: client.post("/chat/completions", headers=self._headers(api_key), json=body),
                api_key=api_key,
                max_retries=self._max_retries,
            )

        choices = data.get("choices", [])
        first = choices[0] if isinstance(choices, list) and choices else {}
        message = first.get("message", {}) if isinstance(first, dict) else {}
        text = str(message.get("content", "")) if isinstance(message, dict) else ""
        finish_reason = (
            str(first.get("finish_reason"))
            if isinstance(first, dict) and first.get("finish_reason")
            else None
        )
        return CompletionResponse(
            text=text,
            model=str(data.get("model") or request.model),
            provider_type=self._provider_type,
            usage=_parse_usage(data.get("usage")),
            finish_reason=finish_reason,
        )

    async def stream(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> AsyncIterator[StreamChunk]:
        body: dict[str, Any] = {
            "model": request.model,
            "messages": [m.model_dump() for m in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        headers = self._headers(api_key)
        headers["Accept"] = "text/event-stream"

        try:
            async with (
                self._client(base_url, request.timeout_sec) as client,
                client.stream("POST", "/chat/completions", headers=headers, json=body) as response,
            ):
                if response.status_code >= 400:
                    raw_body = (await response.aread()).decode("utf-8", errors="replace")
                    err = sanitize_provider_error(
                        raw_body[:200],
                        api_key=api_key,
                        status_code=response.status_code,
                    )
                    yield StreamChunk(
                        type="error",
                        error_code=err.code,
                        error_message=err.message,
                    )
                    return

                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data_text = line[5:].strip()
                    if not data_text or data_text == "[DONE]":
                        if data_text == "[DONE]":
                            yield StreamChunk(type="done")
                        continue
                    try:
                        chunk = json.loads(data_text)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    if chunk.get("usage"):
                        yield StreamChunk(type="usage", usage=_parse_usage(chunk["usage"]))
                    choices = chunk.get("choices", [])
                    if isinstance(choices, list) and choices:
                        first = choices[0] if isinstance(choices[0], dict) else {}
                        delta = first.get("delta", {}) if isinstance(first, dict) else {}
                        content = delta.get("content") if isinstance(delta, dict) else None
                        if isinstance(content, str) and content:
                            yield StreamChunk(type="text_delta", delta=content)
                        if isinstance(first, dict) and first.get("finish_reason"):
                            yield StreamChunk(
                                type="done",
                                finish_reason=str(first["finish_reason"]),
                            )
        except httpx.HTTPError as exc:
            err = sanitize_provider_error(str(exc), api_key=api_key)
            yield StreamChunk(type="error", error_code=err.code, error_message=err.message)
