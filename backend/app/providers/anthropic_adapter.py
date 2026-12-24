"""Anthropic Messages API adapter (native & Anthropic-compatible custom endpoints)."""

from __future__ import annotations

import json
import time
import uuid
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
)
from app.providers.http_utils import (
    is_retryable_status,
    make_client,
    request_json_with_retry,
    sanitize_provider_error,
)

_ANTHROPIC_VERSION = "2023-06-01"


def _serialize_anthropic_messages(
    request: CompletionRequest,
) -> tuple[str | None, list[dict[str, Any]]]:
    system_parts: list[str] = []
    messages: list[dict[str, Any]] = []
    for msg in request.messages:
        if msg.role == "system":
            if msg.content.strip():
                system_parts.append(msg.content)
        elif msg.role == "tool":
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": msg.tool_call_id or "tool_0",
                            "content": msg.content,
                        }
                    ],
                }
            )
        elif msg.role == "assistant" and msg.tool_calls:
            blocks: list[dict[str, Any]] = []
            if msg.content:
                blocks.append({"type": "text", "text": msg.content})
            for tc in msg.tool_calls:
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": tc.id,
                        "name": tc.name,
                        "input": tc.arguments,
                    }
                )
            messages.append({"role": "assistant", "content": blocks})
        else:
            messages.append({"role": msg.role, "content": msg.content})
    return ("\n\n".join(system_parts) if system_parts else None), messages


def _serialize_anthropic_tools(request: CompletionRequest) -> list[dict[str, Any]] | None:
    if not request.tools:
        return None
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "input_schema": tool.input_schema,
        }
        for tool in request.tools
    ]


class AnthropicAdapter(ProviderAdapter):
    """Adapter for Anthropic Messages API (https://api.anthropic.com)."""

    def __init__(
        self,
        provider_type: ProviderType = ProviderType.ANTHROPIC,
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
            "anthropic-version": _ANTHROPIC_VERSION,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if api_key:
            headers["x-api-key"] = api_key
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
                lambda: client.get("/v1/models", headers=self._headers(api_key)),
                api_key=api_key,
                max_retries=self._max_retries,
            )
        raw_items = data.get("data", [])
        if not isinstance(raw_items, list):
            return []
        result: list[ModelInfo] = []
        for item in raw_items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            model_id = str(item["id"])
            result.append(
                ModelInfo(
                    id=model_id,
                    name=str(item.get("display_name") or model_id),
                    provider_type=self._provider_type,
                )
            )
        return result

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
            return ProviderTestResult(
                status="ok",
                latency_ms=int((time.monotonic() - started) * 1000),
                message=f"Connection verified ({len(models)} model(s) available).",
                model_count=len(models),
            )
        except AppError as exc:
            return ProviderTestResult(
                status="error",
                latency_ms=int((time.monotonic() - started) * 1000),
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
        system_prompt, messages = _serialize_anthropic_messages(request)
        body: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": False,
        }
        if system_prompt:
            body["system"] = system_prompt
        tools = _serialize_anthropic_tools(request)
        if tools:
            body["tools"] = tools

        async with self._client(base_url, request.timeout_sec) as client:
            data = await request_json_with_retry(
                lambda: client.post("/v1/messages", headers=self._headers(api_key), json=body),
                api_key=api_key,
                max_retries=self._max_retries,
            )

        text_parts: list[str] = []
        tool_calls: list[ToolCallRequest] = []
        for block in data.get("content", []):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and block.get("text") is not None:
                text_parts.append(str(block["text"]))
            elif block.get("type") == "tool_use" and block.get("name"):
                raw_input = block.get("input")
                tool_calls.append(
                    ToolCallRequest(
                        id=str(block.get("id") or f"call_{uuid.uuid4().hex[:10]}"),
                        name=str(block["name"]),
                        arguments=dict(raw_input) if isinstance(raw_input, dict) else {},
                    )
                )

        usage_raw = data.get("usage", {})
        in_tok = usage_raw.get("input_tokens") if isinstance(usage_raw, dict) else None
        out_tok = usage_raw.get("output_tokens") if isinstance(usage_raw, dict) else None
        total = (
            (int(in_tok) + int(out_tok))
            if isinstance(in_tok, int) and isinstance(out_tok, int)
            else None
        )
        return CompletionResponse(
            text="".join(text_parts),
            model=str(data.get("model") or request.model),
            provider_type=self._provider_type,
            usage=TokenUsage(
                prompt_tokens=int(in_tok) if isinstance(in_tok, int) else None,
                completion_tokens=int(out_tok) if isinstance(out_tok, int) else None,
                total_tokens=total,
            ),
            finish_reason=str(data["stop_reason"]) if data.get("stop_reason") else None,
            tool_calls=tool_calls,
        )

    async def stream(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> AsyncIterator[StreamChunk]:
        system_prompt, messages = _serialize_anthropic_messages(request)
        body: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": True,
        }
        if system_prompt:
            body["system"] = system_prompt
        tools = _serialize_anthropic_tools(request)
        if tools:
            body["tools"] = tools

        headers = self._headers(api_key)
        headers["Accept"] = "text/event-stream"
        pending_tools: dict[int, dict[str, str]] = {}
        in_tok: int | None = None
        out_tok: int | None = None

        try:
            async with (
                self._client(base_url, request.timeout_sec) as client,
                client.stream("POST", "/v1/messages", headers=headers, json=body) as response,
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
                    if not data_text:
                        continue
                    try:
                        evt = json.loads(data_text)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(evt, dict):
                        continue

                    etype = evt.get("type")
                    if etype == "message_start":
                        msg_usage = (evt.get("message") or {}).get("usage")
                        if isinstance(msg_usage, dict) and isinstance(
                            msg_usage.get("input_tokens"), int
                        ):
                            in_tok = int(msg_usage["input_tokens"])
                    elif etype == "content_block_start":
                        cb = evt.get("content_block")
                        idx = int(evt.get("index", 0))
                        if isinstance(cb, dict) and cb.get("type") == "tool_use" and cb.get("name"):
                            pending_tools[idx] = {
                                "id": str(cb.get("id") or f"call_{idx}"),
                                "name": str(cb["name"]),
                                "json": "",
                            }
                    elif etype == "content_block_delta":
                        delta = evt.get("delta")
                        idx = int(evt.get("index", 0))
                        if isinstance(delta, dict):
                            if delta.get("type") == "text_delta" and delta.get("text"):
                                yield StreamChunk(type="text_delta", delta=str(delta["text"]))
                            elif delta.get("type") == "input_json_delta" and idx in pending_tools:
                                pending_tools[idx]["json"] += str(delta.get("partial_json", ""))
                    elif etype == "content_block_stop":
                        idx = int(evt.get("index", 0))
                        slot = pending_tools.pop(idx, None)
                        if slot:
                            try:
                                parsed_args = json.loads(slot["json"] or "{}")
                            except json.JSONDecodeError:
                                parsed_args = {}
                            if not isinstance(parsed_args, dict):
                                parsed_args = {}
                            yield StreamChunk(
                                type="tool_call",
                                tool_call=ToolCallRequest(
                                    id=slot["id"],
                                    name=slot["name"],
                                    arguments=parsed_args,
                                ),
                            )
                    elif etype == "message_delta":
                        u = evt.get("usage")
                        if isinstance(u, dict) and isinstance(u.get("output_tokens"), int):
                            out_tok = int(u["output_tokens"])
                        total = (
                            (in_tok + out_tok)
                            if in_tok is not None and out_tok is not None
                            else None
                        )
                        if in_tok is not None or out_tok is not None:
                            yield StreamChunk(
                                type="usage",
                                usage=TokenUsage(
                                    prompt_tokens=in_tok,
                                    completion_tokens=out_tok,
                                    total_tokens=total,
                                ),
                            )
                        stop = (evt.get("delta") or {}).get("stop_reason")
                        if stop:
                            yield StreamChunk(type="done", finish_reason=str(stop))
                    elif etype == "error":
                        err_obj = evt.get("error")
                        msg = (
                            str(err_obj.get("message", "Anthropic stream error."))
                            if isinstance(err_obj, dict)
                            else "Anthropic stream error."
                        )
                        err = sanitize_provider_error(msg, api_key=api_key)
                        yield StreamChunk(
                            type="error", error_code=err.code, error_message=err.message
                        )
                        return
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
