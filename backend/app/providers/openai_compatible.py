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
    ToolCallRequest,
    parse_vectors,
)
from app.providers.http_utils import (
    is_retryable_status,
    make_client,
    request_json_with_retry,
    sanitize_provider_error,
)


def _serialize_openai_messages(request: CompletionRequest) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for msg in request.messages:
        if msg.role == "tool":
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id or "call_0",
                    "content": msg.content,
                }
            )
        elif msg.role == "assistant" and msg.tool_calls:
            out.append(
                {
                    "role": "assistant",
                    "content": msg.content or None,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments),
                            },
                        }
                        for tc in msg.tool_calls
                    ],
                }
            )
        else:
            out.append({"role": msg.role, "content": msg.content})
    return out


def _serialize_openai_tools(request: CompletionRequest) -> list[dict[str, Any]] | None:
    if not request.tools:
        return None
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.input_schema,
            },
        }
        for t in request.tools
    ]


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
    """Shared implementation for OpenAI, OpenRouter, DeepSeek, and NVIDIA APIs."""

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
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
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
            "messages": _serialize_openai_messages(request),
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": False,
        }
        serialized_tools = _serialize_openai_tools(request)
        if serialized_tools:
            body["tools"] = serialized_tools
        async with self._client(base_url, request.timeout_sec) as client:
            data = await request_json_with_retry(
                lambda: client.post("/chat/completions", headers=self._headers(api_key), json=body),
                api_key=api_key,
                max_retries=self._max_retries,
            )

        choices = data.get("choices", [])
        first = choices[0] if isinstance(choices, list) and choices else {}
        message = first.get("message", {}) if isinstance(first, dict) else {}
        raw_content = message.get("content") if isinstance(message, dict) else ""
        text = str(raw_content) if isinstance(raw_content, str) else ""
        tool_calls: list[ToolCallRequest] = []
        raw_tcs = message.get("tool_calls", []) if isinstance(message, dict) else []
        if isinstance(raw_tcs, list):
            for idx, item in enumerate(raw_tcs):
                if not isinstance(item, dict):
                    continue
                fn = item.get("function", {})
                if not isinstance(fn, dict) or not fn.get("name"):
                    continue
                raw_args = fn.get("arguments", "{}")
                try:
                    parsed_args = (
                        json.loads(raw_args)
                        if isinstance(raw_args, str)
                        else dict(raw_args)
                        if isinstance(raw_args, dict)
                        else {}
                    )
                except json.JSONDecodeError:
                    parsed_args = {}
                if not isinstance(parsed_args, dict):
                    parsed_args = {}
                tool_calls.append(
                    ToolCallRequest(
                        id=str(item.get("id") or f"call_{idx}"),
                        name=str(fn["name"]),
                        arguments=parsed_args,
                    )
                )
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
            tool_calls=tool_calls,
        )

    async def embed(
        self, texts: list[str], *, model: str, base_url: str, api_key: str
    ) -> list[list[float]]:
        async with self._client(base_url, 20.0) as client:
            data = await request_json_with_retry(
                lambda: client.post(
                    "/embeddings",
                    headers=self._headers(api_key),
                    json={"model": model, "input": texts, "encoding_format": "float"},
                ),
                api_key=api_key,
                max_retries=self._max_retries,
            )
        items = data.get("data")
        if isinstance(items, list):
            items = sorted(items, key=lambda i: i.get("index", 0) if isinstance(i, dict) else 0)
        return parse_vectors(items, "embedding", len(texts))

    async def stream(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> AsyncIterator[StreamChunk]:
        body: dict[str, Any] = {
            "model": request.model,
            "messages": _serialize_openai_messages(request),
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        serialized_tools = _serialize_openai_tools(request)
        if serialized_tools:
            body["tools"] = serialized_tools
        headers = self._headers(api_key)
        headers["Accept"] = "text/event-stream"
        pending_tool_calls: dict[int, dict[str, str]] = {}

        def _flush_tool_calls() -> list[ToolCallRequest]:
            flushed: list[ToolCallRequest] = []
            for idx in sorted(pending_tool_calls):
                entry = pending_tool_calls[idx]
                name = entry.get("name", "")
                if not name:
                    continue
                try:
                    args = json.loads(entry.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                if not isinstance(args, dict):
                    args = {}
                flushed.append(
                    ToolCallRequest(
                        id=entry.get("id") or f"call_{idx}",
                        name=name,
                        arguments=args,
                    )
                )
            pending_tool_calls.clear()
            return flushed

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
                        retryable=is_retryable_status(response.status_code),
                    )
                    return

                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data_text = line[5:].strip()
                    if not data_text or data_text == "[DONE]":
                        if data_text == "[DONE]":
                            for tc in _flush_tool_calls():
                                yield StreamChunk(type="tool_call", tool_call=tc)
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
                        delta_tcs = delta.get("tool_calls") if isinstance(delta, dict) else None
                        if isinstance(delta_tcs, list):
                            for tc_delta in delta_tcs:
                                if not isinstance(tc_delta, dict):
                                    continue
                                idx = int(tc_delta.get("index", 0))
                                slot = pending_tool_calls.setdefault(
                                    idx, {"id": "", "name": "", "arguments": ""}
                                )
                                if tc_delta.get("id"):
                                    slot["id"] = str(tc_delta["id"])
                                fn = tc_delta.get("function")
                                if isinstance(fn, dict):
                                    if fn.get("name"):
                                        slot["name"] += str(fn["name"])
                                    if fn.get("arguments"):
                                        slot["arguments"] += str(fn["arguments"])
                        if isinstance(first, dict) and first.get("finish_reason"):
                            for tc in _flush_tool_calls():
                                yield StreamChunk(type="tool_call", tool_call=tc)
                            yield StreamChunk(
                                type="done",
                                finish_reason=str(first["finish_reason"]),
                            )
        except httpx.TimeoutException:
            yield StreamChunk(
                type="error",
                error_code="PROVIDER_TIMEOUT",
                error_message=f"Provider request timed out after {request.timeout_sec:.0f}s.",
            )
        except httpx.HTTPError as exc:
            err = sanitize_provider_error(str(exc) or type(exc).__name__, api_key=api_key)
            yield StreamChunk(
                type="error",
                error_code=err.code,
                error_message=err.message,
                retryable=True,
            )
