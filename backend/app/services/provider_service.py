"""Provider adapter metadata, encrypted secret vault, and gateway service."""

from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import time
from collections.abc import AsyncIterator
from typing import Any, Literal

from app.config import Settings
from app.db.repositories.providers import ProviderRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import ProviderType, UserRole
from app.domain.errors import AppError, conflict, not_found
from app.providers.base import (
    ChatMessage,
    CompletionRequest,
    CompletionResponse,
    ProviderAdapter,
    StreamChunk,
    ToolSpec,
    with_wire_names,
)
from app.providers.custom_adapter import build_custom_adapter, sanitize_custom_headers
from app.providers.opencode_adapter import OpenCodeAdapter
from app.providers.registry import ProviderRegistry, create_default_provider_registry
from app.schemas.providers import (
    CustomModelSpec,
    ModelInfoResponse,
    ProviderCreateRequest,
    ProviderResponse,
    ProviderSecretWriteRequest,
    ProviderTestResponse,
    ProviderUpdateRequest,
)
from app.security.rbac import require_role
from app.security.redaction import redact_text
from app.security.url_guard import validate_outbound_url
from app.security.vault import SecretVault
from app.services.principal import Principal

_STREAM_BACKOFF_BASE_SEC = 0.5
_STREAM_BACKOFF_CAP_SEC = 8.0


def _sanitize_options(raw: dict[str, Any], provider_type: ProviderType) -> dict[str, Any]:
    """Validate and strip forbidden fields from provider options_json (never stores secrets)."""
    cleaned: dict[str, Any] = {}
    if provider_type == ProviderType.CUSTOM:
        proto = str(raw.get("protocol", "openai_compatible")).strip().lower()
        cleaned["protocol"] = (
            proto if proto in ("openai_compatible", "anthropic_compatible") else "openai_compatible"
        )
    if provider_type in (ProviderType.CUSTOM, ProviderType.OPENCODE):
        default_auth = "basic" if provider_type == ProviderType.OPENCODE else "bearer"
        auth_mode = str(raw.get("auth_mode", default_auth)).strip().lower()
        cleaned["auth_mode"] = (
            auth_mode if auth_mode in ("bearer", "x_api_key", "basic", "none") else default_auth
        )
        cleaned["allow_loopback_http"] = bool(
            raw.get("allow_loopback_http", provider_type == ProviderType.OPENCODE)
        )
        if provider_type == ProviderType.OPENCODE:
            username = str(raw.get("username", "opencode")).strip()[:64]
            cleaned["username"] = username or "opencode"
        headers = sanitize_custom_headers(raw.get("custom_headers"))
        if headers:
            cleaned["custom_headers"] = headers

    raw_models = raw.get("manual_models")
    if isinstance(raw_models, list):
        validated: list[dict[str, Any]] = []
        for entry in raw_models[:100]:
            if isinstance(entry, dict):
                validated.append(CustomModelSpec.model_validate(entry).model_dump())
        cleaned["manual_models"] = validated
    return cleaned


def _manual_models_from_options(
    options: dict[str, Any], provider_type: ProviderType
) -> list[ModelInfoResponse]:
    raw_models = options.get("manual_models")
    if not isinstance(raw_models, list):
        return []
    out: list[ModelInfoResponse] = []
    for entry in raw_models:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        if entry.get("enabled") is False:
            continue
        mid = str(entry["id"])
        out.append(
            ModelInfoResponse(
                id=mid,
                name=str(entry.get("name") or mid),
                provider_type=provider_type,
                context_window=(
                    int(entry["context_window"])
                    if isinstance(entry.get("context_window"), int)
                    else None
                ),
                source="manual",
                supports_streaming=(
                    bool(entry["supports_streaming"])
                    if isinstance(entry.get("supports_streaming"), bool)
                    else None
                ),
                supports_tools=(
                    bool(entry["supports_tools"])
                    if isinstance(entry.get("supports_tools"), bool)
                    else None
                ),
            )
        )
    return out


def _allows_loopback_http(provider_type: ProviderType, options: dict[str, Any]) -> bool:
    if provider_type == ProviderType.LLAMACPP:
        return True
    if provider_type in (ProviderType.OPENCODE, ProviderType.CUSTOM):
        return bool(options.get("allow_loopback_http", provider_type == ProviderType.OPENCODE))
    return False


def _secret_is_optional(provider_type: ProviderType, options: dict[str, Any]) -> bool:
    if provider_type == ProviderType.LLAMACPP:
        return True
    if provider_type == ProviderType.OPENCODE:
        return True
    if provider_type == ProviderType.CUSTOM:
        return str(options.get("auth_mode", "bearer")).lower() == "none"
    return False


def _provider_from_row(row: sqlite3.Row) -> ProviderResponse:
    status_val = str(row["last_test_status"])
    safe_status: Literal["untested", "ok", "error"] = (
        status_val if status_val in ("untested", "ok", "error") else "untested"  # type: ignore[assignment]
    )
    return ProviderResponse(
        id=str(row["id"]),
        name=str(row["name"]),
        provider_type=ProviderType(str(row["provider_type"])),
        base_url=str(row["base_url"]),
        default_model=str(row["default_model"]) if row["default_model"] else None,
        enabled=bool(row["enabled"]),
        options=dict(json.loads(str(row["options_json"]))),
        has_secret=bool(row["has_secret"]),
        masked_hint=str(row["masked_hint"]) if row["masked_hint"] else None,
        secret_updated_at=str(row["secret_updated_at"]) if row["secret_updated_at"] else None,
        last_test_status=safe_status,
        last_test_at=str(row["last_test_at"]) if row["last_test_at"] else None,
        last_test_error=str(row["last_test_error"]) if row["last_test_error"] else None,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


class ProviderService:
    def __init__(
        self,
        settings: Settings,
        repo: ProviderRepository,
        system_repo: SystemRepository,
        vault: SecretVault,
        *,
        registry: ProviderRegistry | None = None,
    ) -> None:
        self._settings = settings
        self._repo = repo
        self._system = system_repo
        self._vault = vault
        self._registry = registry or create_default_provider_registry(
            allow_private=settings.allow_private_urls
        )

    @property
    def registry(self) -> ProviderRegistry:
        return self._registry

    def _adapter_for(self, provider_type: ProviderType, options: dict[str, Any]) -> ProviderAdapter:
        if provider_type == ProviderType.CUSTOM:
            return build_custom_adapter(options, allow_private=self._settings.allow_private_urls)
        if provider_type == ProviderType.OPENCODE:
            return OpenCodeAdapter(
                auth_mode=str(options.get("auth_mode", "basic")),
                username=str(options.get("username", "opencode")),
                extra_headers=sanitize_custom_headers(options.get("custom_headers")),
                allow_loopback_http=_allows_loopback_http(provider_type, options),
                allow_private=self._settings.allow_private_urls,
            )
        return self._registry.get(provider_type)

    def _resolve_api_key(
        self, provider_id: str, provider_type: ProviderType, options: dict[str, Any]
    ) -> str:
        if _secret_is_optional(provider_type, options):
            secret_row = self._repo.get_encrypted_secret(provider_id)
            if not secret_row:
                return ""
            return self._vault.decrypt(
                bytes(secret_row["ciphertext"]),
                bytes(secret_row["nonce"]),
                provider_id,
            )
        return self._decrypt_key(provider_id)

    def _decrypt_key(self, provider_id: str) -> str:
        secret_row = self._repo.get_encrypted_secret(provider_id)
        if not secret_row:
            raise AppError(
                "PROVIDER_SECRET_MISSING",
                "No API credential is configured for this provider.",
                status_code=400,
            )
        return self._vault.decrypt(
            bytes(secret_row["ciphertext"]),
            bytes(secret_row["nonce"]),
            provider_id,
        )

    def list_providers(self, principal: Principal) -> list[ProviderResponse]:
        require_role(principal.role, UserRole.VIEWER)
        return [_provider_from_row(row) for row in self._repo.list_providers()]

    def get_provider(self, principal: Principal, provider_id: str) -> ProviderResponse:
        require_role(principal.role, UserRole.VIEWER)
        row = self._repo.get_provider(provider_id)
        if not row:
            raise not_found("Provider not found.")
        return _provider_from_row(row)

    def create_provider(
        self,
        principal: Principal,
        payload: ProviderCreateRequest,
    ) -> ProviderResponse:
        require_role(principal.role, UserRole.ADMIN)
        if self._repo.get_by_name(payload.name.strip()):
            raise conflict(f"Provider named '{payload.name.strip()}' already exists.")
        safe_options = _sanitize_options(payload.options, payload.provider_type)
        safe_url = validate_outbound_url(
            payload.base_url,
            allow_loopback_http=_allows_loopback_http(payload.provider_type, safe_options),
            allow_private=self._settings.allow_private_urls,
            resolve_dns=True,
        )
        row = self._repo.create_provider(
            name=payload.name.strip(),
            provider_type=payload.provider_type.value,
            base_url=safe_url,
            default_model=payload.default_model.strip() if payload.default_model else None,
            enabled=payload.enabled,
            options=safe_options,
        )
        result = _provider_from_row(row)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="provider.created",
            target_type="provider",
            target_id=result.id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return result

    def update_provider(
        self,
        principal: Principal,
        provider_id: str,
        payload: ProviderUpdateRequest,
    ) -> ProviderResponse:
        require_role(principal.role, UserRole.ADMIN)
        existing = self._repo.get_provider(provider_id)
        if not existing:
            raise not_found("Provider not found.")

        provider_type = ProviderType(str(existing["provider_type"]))
        new_name = payload.name.strip() if payload.name is not None else str(existing["name"])
        if new_name != str(existing["name"]) and self._repo.get_by_name(new_name):
            raise conflict(f"Provider named '{new_name}' already exists.")

        merged_options = _sanitize_options(
            payload.options
            if payload.options is not None
            else dict(json.loads(str(existing["options_json"]))),
            provider_type,
        )
        new_url = (
            validate_outbound_url(
                payload.base_url,
                allow_loopback_http=_allows_loopback_http(provider_type, merged_options),
                allow_private=self._settings.allow_private_urls,
                resolve_dns=True,
            )
            if payload.base_url is not None
            else str(existing["base_url"])
        )
        row = self._repo.update_provider(
            provider_id,
            name=new_name,
            base_url=new_url,
            default_model=(
                payload.default_model.strip()
                if payload.default_model is not None
                else (str(existing["default_model"]) if existing["default_model"] else None)
            ),
            enabled=payload.enabled if payload.enabled is not None else bool(existing["enabled"]),
            options=merged_options,
        )
        assert row is not None
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="provider.updated",
            target_type="provider",
            target_id=provider_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return _provider_from_row(row)

    def delete_provider(self, principal: Principal, provider_id: str) -> None:
        require_role(principal.role, UserRole.ADMIN)
        if not self._repo.delete_provider(provider_id):
            raise not_found("Provider not found.")
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="provider.deleted",
            target_type="provider",
            target_id=provider_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )

    def set_secret(
        self,
        principal: Principal,
        provider_id: str,
        payload: ProviderSecretWriteRequest,
    ) -> ProviderResponse:
        require_role(principal.role, UserRole.ADMIN)
        if not self._repo.get_provider(provider_id):
            raise not_found("Provider not found.")
        ciphertext, nonce, key_version, masked_hint = self._vault.encrypt(
            payload.api_key,
            associated_id=provider_id,
        )
        self._repo.upsert_secret(provider_id, ciphertext, nonce, key_version, masked_hint)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="provider.secret_updated",
            target_type="provider",
            target_id=provider_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        self._system.append_log(
            level="info",
            category="provider",
            source="provider.vault",
            message=f"Stored encrypted secret ({masked_hint}) for provider {provider_id}.",
        )
        row = self._repo.get_provider(provider_id)
        assert row is not None
        return _provider_from_row(row)

    def delete_secret(self, principal: Principal, provider_id: str) -> None:
        require_role(principal.role, UserRole.ADMIN)
        if not self._repo.get_provider(provider_id):
            raise not_found("Provider not found.")
        self._repo.delete_secret(provider_id)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="provider.secret_deleted",
            target_type="provider",
            target_id=provider_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )

    async def test_provider(
        self,
        principal: Principal,
        provider_id: str,
        *,
        verify_inference: bool = False,
        model: str | None = None,
    ) -> ProviderTestResponse:
        require_role(principal.role, UserRole.OPERATOR)
        row = self._repo.get_provider(provider_id)
        if not row:
            raise not_found("Provider not found.")

        provider_type = ProviderType(str(row["provider_type"]))
        options = dict(json.loads(str(row["options_json"])))
        adapter = self._adapter_for(provider_type, options)
        try:
            api_key = self._resolve_api_key(provider_id, provider_type, options)
        except AppError as exc:
            self._repo.update_test_result(provider_id, status="error", error=exc.message)
            return ProviderTestResponse(
                provider_id=provider_id,
                status="error",
                latency_ms=0,
                message=exc.message,
                inference_verified=False,
            )

        started = time.monotonic()
        result = await adapter.test_connection(
            base_url=str(row["base_url"]),
            api_key=api_key,
        )
        inference_verified = False
        safe_msg = redact_text(result.message, extra_secrets=(api_key,) if api_key else ())
        status = result.status
        latency_ms = result.latency_ms

        target_model = (model or "").strip() or (
            str(row["default_model"]).strip() if row["default_model"] else ""
        )
        if verify_inference and status == "ok" and target_model:
            try:
                inf = await adapter.complete(
                    CompletionRequest(
                        model=target_model,
                        messages=[ChatMessage(role="user", content="Reply with OK")],
                        temperature=0.0,
                        max_tokens=16,
                        timeout_sec=20.0,
                    ),
                    base_url=str(row["base_url"]),
                    api_key=api_key,
                )
                inference_verified = True
                latency_ms = int((time.monotonic() - started) * 1000)
                safe_msg = f"Connection & inference verified on '{inf.model}'."
            except AppError as exc:
                status = "error"
                latency_ms = int((time.monotonic() - started) * 1000)
                safe_msg = redact_text(
                    f"Connected, but inference test failed: {exc.message}",
                    extra_secrets=(api_key,) if api_key else (),
                )

        self._repo.update_test_result(
            provider_id,
            status=status,
            error=None if status == "ok" else safe_msg,
        )
        self._system.append_log(
            level="info" if status == "ok" else "warning",
            category="provider",
            source="provider.gateway",
            message=(
                f"Provider probe '{row['name']}' ({provider_type.value}): "
                f"{status} in {latency_ms}ms."
            ),
            payload={
                "provider_id": provider_id,
                "latency_ms": latency_ms,
                "inference_verified": inference_verified,
            },
        )
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="provider.tested",
            target_type="provider",
            target_id=provider_id,
            outcome="success" if status == "ok" else "failure",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return ProviderTestResponse(
            provider_id=provider_id,
            status=status,
            latency_ms=latency_ms,
            message=safe_msg,
            model_count=result.model_count,
            inference_verified=inference_verified,
        )

    async def list_models(
        self,
        principal: Principal,
        provider_id: str,
    ) -> list[ModelInfoResponse]:
        require_role(principal.role, UserRole.VIEWER)
        row = self._repo.get_provider(provider_id)
        if not row:
            raise not_found("Provider not found.")

        provider_type = ProviderType(str(row["provider_type"]))
        options = dict(json.loads(str(row["options_json"])))
        manual = _manual_models_from_options(options, provider_type)
        adapter = self._adapter_for(provider_type, options)
        api_key = self._resolve_api_key(provider_id, provider_type, options)
        try:
            discovered_raw = await adapter.list_models(
                base_url=str(row["base_url"]),
                api_key=api_key,
            )
            discovered = [
                ModelInfoResponse.model_validate({**m.model_dump(), "source": "discovered"})
                for m in discovered_raw
            ]
        except AppError:
            if manual:
                return manual
            raise

        seen_ids = {m.id for m in manual}
        merged = [*manual, *(m for m in discovered if m.id not in seen_ids)]
        self._system.append_log(
            level="info",
            category="provider",
            source="provider.gateway",
            message=f"Discovered {len(merged)} model(s) from '{row['name']}'.",
            payload={"provider_id": provider_id, "model_count": len(merged)},
        )
        return merged

    def _open_enabled(
        self, provider_id: str
    ) -> tuple[sqlite3.Row, ProviderType, ProviderAdapter, str]:
        row = self._repo.get_provider(provider_id)
        if not row:
            raise not_found("Referenced provider not found.")
        if not bool(row["enabled"]):
            raise AppError("PROVIDER_DISABLED", "Referenced provider is disabled.", status_code=400)

        provider_type = ProviderType(str(row["provider_type"]))
        options = dict(json.loads(str(row["options_json"])))
        adapter = self._adapter_for(provider_type, options)
        api_key = self._resolve_api_key(provider_id, provider_type, options)
        return row, provider_type, adapter, api_key

    async def embed_with_provider(
        self, *, provider_id: str, model: str, texts: list[str]
    ) -> list[list[float]]:
        """Embed texts with the agent's own provider."""
        row, _, adapter, api_key = self._open_enabled(provider_id)
        return await adapter.embed(
            texts, model=model, base_url=str(row["base_url"]), api_key=api_key
        )

    async def complete_with_provider(
        self,
        *,
        agent_id: str | None,
        provider_id: str,
        model: str,
        messages: list[ChatMessage],
        temperature: float,
        max_tokens: int,
    ) -> CompletionResponse:
        """Execute a completion using the caller/agent's own provider & model config."""
        row, provider_type, adapter, api_key = self._open_enabled(provider_id)
        req = CompletionRequest(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        response = await adapter.complete(req, base_url=str(row["base_url"]), api_key=api_key)
        self._system.append_log(
            level="info",
            category="provider",
            source="provider.gateway",
            message=(
                f"Completion via {provider_type.value}/{response.model} "
                f"(tokens={response.usage.total_tokens})."
            ),
            agent_id=agent_id,
            payload={
                "provider_id": provider_id,
                "model": response.model,
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens,
                "total_tokens": response.usage.total_tokens,
            },
        )
        return response

    async def stream_with_provider(
        self,
        *,
        provider_id: str,
        model: str,
        messages: list[ChatMessage],
        temperature: float,
        max_tokens: int,
        timeout_sec: float = 120.0,
        tools: list[ToolSpec] | None = None,
        max_retries: int = 1,
    ) -> AsyncIterator[StreamChunk]:
        """Stream a completion, retrying transient failures until the first chunk arrives."""
        row, _, adapter, api_key = self._open_enabled(provider_id)
        req = CompletionRequest(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout_sec=max(1.0, min(300.0, timeout_sec)),
            tools=tools or None,
        )
        req, our_names = with_wire_names(req)
        attempt = 0
        while True:
            produced = False
            retry = False
            async for chunk in adapter.stream(req, base_url=str(row["base_url"]), api_key=api_key):
                # Once output was forwarded, a retry would duplicate text or tool calls.
                if (
                    chunk.type == "error"
                    and chunk.retryable
                    and not produced
                    and attempt < max_retries
                ):
                    retry = True
                    continue
                produced = True
                if chunk.tool_call is not None:
                    name = our_names.get(chunk.tool_call.name, chunk.tool_call.name)
                    call = chunk.tool_call.model_copy(update={"name": name})
                    chunk = chunk.model_copy(update={"tool_call": call})
                yield chunk
            if not retry:
                return
            delay = min(_STREAM_BACKOFF_CAP_SEC, _STREAM_BACKOFF_BASE_SEC * 2**attempt)
            await asyncio.sleep(delay * random.uniform(1.0, 1.25))
            attempt += 1
