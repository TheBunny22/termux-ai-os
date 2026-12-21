"""Dedicated adapter for the official OpenCode HTTP server (`opencode serve`).

Uses verified OpenCode server routes only:
  - GET  /global/health
  - GET  /config/providers (with graceful fallback to manual models)
  - POST /session
  - POST /session/{sessionID}/message
  - POST /session/{sessionID}/abort

Never invokes /session/{id}/shell and never runs arbitrary shell commands.
Each completion creates an isolated session to prevent cross-agent leakage.
"""

from __future__ import annotations

import base64
import contextlib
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


def _split_opencode_model(model: str) -> dict[str, str] | None:
    cleaned = model.strip()
    if "/" not in cleaned:
        return None
    provider_id, model_id = cleaned.split("/", 1)
    if not provider_id or not model_id:
        return None
    return {"providerID": provider_id, "modelID": model_id}


def _extract_opencode_text(data: dict[str, Any]) -> tuple[str, TokenUsage]:
    """Extract only user-safe text parts (never exposes private reasoning parts)."""
    parts = data.get("parts")
    text_chunks: list[str] = []
    if isinstance(parts, list):
        for part in parts:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text" and isinstance(part.get("text"), str):
                text_chunks.append(part["text"])
    elif isinstance(data.get("text"), str):
        text_chunks.append(str(data["text"]))

    info = data.get("info")
    usage = TokenUsage()
    if isinstance(info, dict) and isinstance(info.get("tokens"), dict):
        tok = info["tokens"]
        inp = tok.get("input")
        out = tok.get("output")
        in_i = int(inp) if isinstance(inp, int) else None
        out_i = int(out) if isinstance(out, int) else None
        total = (in_i + out_i) if in_i is not None and out_i is not None else None
        usage = TokenUsage(prompt_tokens=in_i, completion_tokens=out_i, total_tokens=total)
    return "".join(text_chunks), usage


class OpenCodeAdapter(ProviderAdapter):
    """HTTP adapter targeting a local or remote `opencode serve` instance."""

    def __init__(
        self,
        *,
        auth_mode: str = "basic",
        username: str = "opencode",
        extra_headers: dict[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        allow_loopback_http: bool = True,
        allow_private: bool = False,
        max_retries: int = 1,
    ) -> None:
        self._auth_mode = auth_mode
        self._username = username or "opencode"
        self._extra_headers = extra_headers or {}
        self._transport = transport
        self._allow_loopback_http = allow_loopback_http
        self._allow_private = allow_private
        self._max_retries = max_retries

    @property
    def provider_type(self) -> ProviderType:
        return ProviderType.OPENCODE

    def _headers(self, api_key: str) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if api_key and self._auth_mode != "none":
            if self._auth_mode == "bearer":
                headers["Authorization"] = f"Bearer {api_key}"
            else:
                token = base64.b64encode(f"{self._username}:{api_key}".encode()).decode("ascii")
                headers["Authorization"] = f"Basic {token}"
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

    async def test_connection(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float = 15.0,
    ) -> ProviderTestResult:
        started = time.monotonic()
        try:
            async with self._client(base_url, timeout_sec) as client:
                data = await request_json_with_retry(
                    lambda: client.get("/global/health", headers=self._headers(api_key)),
                    api_key=api_key,
                    max_retries=0,
                )
            healthy = bool(data.get("healthy", False))
            version = str(data.get("version") or "unknown")
            elapsed = int((time.monotonic() - started) * 1000)
            if not healthy:
                return ProviderTestResult(
                    status="error",
                    latency_ms=elapsed,
                    message="OpenCode server reported unhealthy status.",
                )
            return ProviderTestResult(
                status="ok",
                latency_ms=elapsed,
                message=f"OpenCode server healthy (version {version}).",
            )
        except AppError as exc:
            return ProviderTestResult(
                status="error",
                latency_ms=int((time.monotonic() - started) * 1000),
                message=exc.message,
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
                lambda: client.get("/config/providers", headers=self._headers(api_key)),
                api_key=api_key,
                max_retries=0,
            )
        providers_raw = data.get("providers", [])
        if not isinstance(providers_raw, list):
            return []
        models: list[ModelInfo] = []
        for prov in providers_raw:
            if not isinstance(prov, dict):
                continue
            prov_id = str(prov.get("id") or "")
            raw_models = prov.get("models", {})
            if isinstance(raw_models, dict):
                for key, meta in raw_models.items():
                    mid = f"{prov_id}/{key}" if prov_id else str(key)
                    mname = (
                        str(meta.get("name") or mid) if isinstance(meta, dict) else mid
                    )
                    ctx = None
                    if isinstance(meta, dict) and isinstance(meta.get("limit"), dict):
                        raw_ctx = meta["limit"].get("context")
                        if isinstance(raw_ctx, int):
                            ctx = raw_ctx
                    models.append(
                        ModelInfo(
                            id=mid,
                            name=mname,
                            provider_type=ProviderType.OPENCODE,
                            context_window=ctx,
                        )
                    )
        return models

    async def complete(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> CompletionResponse:
        prompt_parts: list[str] = []
        for msg in request.messages:
            if msg.role == "system" and msg.content.strip():
                prompt_parts.append(f"[System context]\n{msg.content.strip()}")
            elif msg.role == "user" and msg.content.strip():
                prompt_parts.append(msg.content.strip())
            elif msg.role == "assistant" and msg.content.strip():
                prompt_parts.append(f"[Previous assistant reply]\n{msg.content.strip()}")
        combined = "\n\n".join(prompt_parts) or "Hello"

        body: dict[str, Any] = {
            "parts": [{"type": "text", "text": combined}],
        }
        model_ref = _split_opencode_model(request.model)
        if model_ref:
            body["model"] = model_ref

        session_id: str | None = None
        async with self._client(base_url, request.timeout_sec) as client:
            session_data = await request_json_with_retry(
                lambda: client.post("/session", headers=self._headers(api_key), json={}),
                api_key=api_key,
                max_retries=self._max_retries,
            )
            session_id = str(session_data.get("id") or "").strip()
            if not session_id:
                raise sanitize_provider_error(
                    "OpenCode server did not return a session ID.",
                    api_key=api_key,
                )
            try:
                msg_data = await request_json_with_retry(
                    lambda: client.post(
                        f"/session/{session_id}/message",
                        headers=self._headers(api_key),
                        json=body,
                    ),
                    api_key=api_key,
                    max_retries=0,
                )
            except BaseException:
                # Best-effort abort so cancelled/failed runs don't linger on OpenCode server.
                with contextlib.suppress(Exception):
                    await client.post(
                        f"/session/{session_id}/abort",
                        headers=self._headers(api_key),
                    )
                raise

        text, usage = _extract_opencode_text(msg_data)
        return CompletionResponse(
            text=text,
            model=request.model,
            provider_type=ProviderType.OPENCODE,
            usage=usage,
            finish_reason="stop",
        )

    async def stream(
        self,
        request: CompletionRequest,
        *,
        base_url: str,
        api_key: str,
    ) -> AsyncIterator[StreamChunk]:
        # OpenCode POST /session/{id}/message returns the completed structured message.
        # Truthfully execute once and emit the real response without simulating token streaming.
        try:
            resp = await self.complete(request, base_url=base_url, api_key=api_key)
        except AppError as exc:
            yield StreamChunk(type="error", error_code=exc.code, error_message=exc.message)
            return
        except httpx.TimeoutException:
            yield StreamChunk(
                type="error",
                error_code="PROVIDER_TIMEOUT",
                error_message=f"OpenCode request timed out after {request.timeout_sec:.0f}s.",
            )
            return
        except httpx.HTTPError as exc:
            err = sanitize_provider_error(str(exc) or type(exc).__name__, api_key=api_key)
            yield StreamChunk(type="error", error_code=err.code, error_message=err.message)
            return

        if resp.text:
            yield StreamChunk(type="text_delta", delta=resp.text)
        if resp.usage.total_tokens is not None or resp.usage.prompt_tokens is not None:
            yield StreamChunk(type="usage", usage=resp.usage)
        yield StreamChunk(type="done", finish_reason=resp.finish_reason or "stop")
