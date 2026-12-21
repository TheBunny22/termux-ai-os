"""Google Gemini native REST API adapter (API key passed strictly via header)."""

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


def _parse_gemini_usage(raw: Any) -> TokenUsage:
    if not isinstance(raw, dict):
        return TokenUsage()
    prompt = raw.get("promptTokenCount")
    completion = raw.get("candidatesTokenCount")
    total = raw.get("totalTokenCount")
    return TokenUsage(
        prompt_tokens=int(prompt) if isinstance(prompt, int) else None,
        completion_tokens=int(completion) if isinstance(completion, int) else None,
        total_tokens=int(total) if isinstance(total, int) else None,
    )


def _to_gemini_payload(request: CompletionRequest) -> dict[str, Any]:
    system_parts: list[dict[str, str]] = []
    contents: list[dict[str, Any]] = []
    for msg in request.messages:
        if msg.role == "system":
            system_parts.append({"text": msg.content})
        else:
            role = "model" if msg.role == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": msg.content}]})

    payload: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {
            "temperature": request.temperature,
            "maxOutputTokens": request.max_tokens,
        },
    }
    if system_parts:
        payload["systemInstruction"] = {"parts": system_parts}
    return payload


def _extract_gemini_text(data: dict[str, Any]) -> tuple[str, str | None]:
    candidates = data.get("candidates", [])
    if not isinstance(candidates, list) or not candidates:
        return "", None
    first = candidates[0] if isinstance(candidates[0], dict) else {}
    content = first.get("content", {}) if isinstance(first, dict) else {}
    parts = content.get("parts", []) if isinstance(content, dict) else []
    text = "".join(
        str(part.get("text", ""))
        for part in parts
        if isinstance(part, dict) and part.get("text") is not None
    )
    finish = (
        str(first.get("finishReason"))
        if isinstance(first, dict) and first.get("finishReason")
        else None
    )
    return text, finish


class GeminiAdapter(ProviderAdapter):
    """Adapter for Google Gemini (https://generativelanguage.googleapis.com)."""

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        allow_private: bool = False,
        max_retries: int = 2,
    ) -> None:
        self._transport = transport
        self._allow_private = allow_private
        self._max_retries = max_retries

    @property
    def provider_type(self) -> ProviderType:
        return ProviderType.GEMINI

    @staticmethod
    def _headers(api_key: str) -> dict[str, str]:
        # Pass API key strictly via header — NEVER in URL query parameters.
        return {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _client(self, base_url: str, timeout_sec: float) -> httpx.AsyncClient:
        return make_client(
            base_url=base_url,
            timeout_sec=timeout_sec,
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
                lambda: client.get("/v1beta/models", headers=self._headers(api_key)),
                api_key=api_key,
                max_retries=self._max_retries,
            )

        raw_models = data.get("models", [])
        if not isinstance(raw_models, list):
            return []
        result: list[ModelInfo] = []
        for item in raw_models:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            raw_name = str(item["name"])
            model_id = raw_name.removeprefix("models/")
            ctx = item.get("inputTokenLimit")
            result.append(
                ModelInfo(
                    id=model_id,
                    name=str(item.get("displayName") or model_id),
                    provider_type=ProviderType.GEMINI,
                    context_window=int(ctx) if isinstance(ctx, int) else None,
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
        model_id = request.model.removeprefix("models/")
        path = f"/v1beta/models/{model_id}:generateContent"
        body = _to_gemini_payload(request)
        async with self._client(base_url, request.timeout_sec) as client:
            data = await request_json_with_retry(
                lambda: client.post(path, headers=self._headers(api_key), json=body),
                api_key=api_key,
                max_retries=self._max_retries,
            )
        text, finish = _extract_gemini_text(data)
        return CompletionResponse(
            text=text,
            model=model_id,
            provider_type=ProviderType.GEMINI,
            usage=_parse_gemini_usage(data.get("usageMetadata")),
            finish_reason=finish,
        )

    async def stream(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> AsyncIterator[StreamChunk]:
        model_id = request.model.removeprefix("models/")
        path = f"/v1beta/models/{model_id}:streamGenerateContent"
        body = _to_gemini_payload(request)
        headers = self._headers(api_key)
        headers["Accept"] = "text/event-stream"

        try:
            async with (
                self._client(base_url, request.timeout_sec) as client,
                client.stream(
                    "POST",
                    path,
                    params={"alt": "sse"},
                    headers=headers,
                    json=body,
                ) as response,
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
                    if not data_text:
                        continue
                    try:
                        chunk = json.loads(data_text)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    text, finish = _extract_gemini_text(chunk)
                    if text:
                        yield StreamChunk(type="text_delta", delta=text)
                    if chunk.get("usageMetadata"):
                        yield StreamChunk(
                            type="usage",
                            usage=_parse_gemini_usage(chunk["usageMetadata"]),
                        )
                    if finish:
                        yield StreamChunk(type="done", finish_reason=finish)
        except httpx.HTTPError as exc:
            err = sanitize_provider_error(str(exc), api_key=api_key)
            yield StreamChunk(type="error", error_code=err.code, error_message=err.message)
