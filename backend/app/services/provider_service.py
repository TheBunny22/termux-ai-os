"""Provider adapter metadata, encrypted secret vault, and gateway service."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import AsyncIterator
from typing import Literal

from app.config import Settings
from app.db.repositories.providers import ProviderRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import ProviderType, UserRole
from app.domain.errors import AppError, conflict, not_found
from app.providers.base import (
    ChatMessage,
    CompletionRequest,
    CompletionResponse,
    StreamChunk,
)
from app.providers.registry import ProviderRegistry, create_default_provider_registry
from app.schemas.providers import (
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
        safe_url = validate_outbound_url(
            payload.base_url,
            allow_loopback_http=(payload.provider_type == ProviderType.LLAMACPP),
            allow_private=self._settings.allow_private_urls,
            resolve_dns=True,
        )
        row = self._repo.create_provider(
            name=payload.name.strip(),
            provider_type=payload.provider_type.value,
            base_url=safe_url,
            default_model=payload.default_model.strip() if payload.default_model else None,
            enabled=payload.enabled,
            options=payload.options,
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

        new_url = (
            validate_outbound_url(
                payload.base_url,
                allow_loopback_http=(provider_type == ProviderType.LLAMACPP),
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
            options=(
                payload.options
                if payload.options is not None
                else dict(json.loads(str(existing["options_json"])))
            ),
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
    ) -> ProviderTestResponse:
        require_role(principal.role, UserRole.OPERATOR)
        row = self._repo.get_provider(provider_id)
        if not row:
            raise not_found("Provider not found.")

        provider_type = ProviderType(str(row["provider_type"]))
        adapter = self._registry.get(provider_type)
        api_key = ""
        if provider_type != ProviderType.LLAMACPP:
            try:
                api_key = self._decrypt_key(provider_id)
            except AppError as exc:
                self._repo.update_test_result(provider_id, status="error", error=exc.message)
                return ProviderTestResponse(
                    provider_id=provider_id,
                    status="error",
                    latency_ms=0,
                    message=exc.message,
                )

        result = await adapter.test_connection(
            base_url=str(row["base_url"]),
            api_key=api_key,
        )
        safe_msg = redact_text(result.message, extra_secrets=(api_key,))
        self._repo.update_test_result(
            provider_id,
            status=result.status,
            error=None if result.status == "ok" else safe_msg,
        )
        self._system.append_log(
            level="info" if result.status == "ok" else "warning",
            category="provider",
            source="provider.gateway",
            message=(
                f"Provider probe '{row['name']}' ({provider_type.value}): "
                f"{result.status} in {result.latency_ms}ms."
            ),
            payload={"provider_id": provider_id, "latency_ms": result.latency_ms},
        )
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="provider.tested",
            target_type="provider",
            target_id=provider_id,
            outcome="success" if result.status == "ok" else "failure",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return ProviderTestResponse(
            provider_id=provider_id,
            status=result.status,
            latency_ms=result.latency_ms,
            message=safe_msg,
            model_count=result.model_count,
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
        adapter = self._registry.get(provider_type)
        api_key = "" if provider_type == ProviderType.LLAMACPP else self._decrypt_key(provider_id)
        models = await adapter.list_models(base_url=str(row["base_url"]), api_key=api_key)
        self._system.append_log(
            level="info",
            category="provider",
            source="provider.gateway",
            message=f"Discovered {len(models)} model(s) from '{row['name']}'.",
            payload={"provider_id": provider_id, "model_count": len(models)},
        )
        return [ModelInfoResponse.model_validate(m.model_dump()) for m in models]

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
        row = self._repo.get_provider(provider_id)
        if not row:
            raise not_found("Referenced provider not found.")
        if not bool(row["enabled"]):
            raise AppError("PROVIDER_DISABLED", "Referenced provider is disabled.", status_code=400)

        provider_type = ProviderType(str(row["provider_type"]))
        adapter = self._registry.get(provider_type)
        api_key = "" if provider_type == ProviderType.LLAMACPP else self._decrypt_key(provider_id)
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
    ) -> AsyncIterator[StreamChunk]:
        row = self._repo.get_provider(provider_id)
        if not row:
            raise not_found("Referenced provider not found.")
        provider_type = ProviderType(str(row["provider_type"]))
        adapter = self._registry.get(provider_type)
        api_key = "" if provider_type == ProviderType.LLAMACPP else self._decrypt_key(provider_id)
        req = CompletionRequest(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        async for chunk in adapter.stream(req, base_url=str(row["base_url"]), api_key=api_key):
            yield chunk
