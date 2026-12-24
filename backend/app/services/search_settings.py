"""Web search and GitHub access: the server's .env values, overridden by what is saved here."""

from __future__ import annotations

from app.config import Settings
from app.db.repositories.system import SystemRepository
from app.domain.enums import UserRole
from app.schemas.system import SearchSecretName, SearchSecretResponse, SystemSettingsResponse
from app.security.rbac import require_role
from app.security.secret_store import SecretStore
from app.services.principal import Principal

_PREFIX = "search"
_NAMES: tuple[SearchSecretName, ...] = ("tavily", "brave", "github")


class SearchSettings:
    def __init__(self, env: Settings, system_repo: SystemRepository, secrets: SecretStore) -> None:
        self._env = env
        self._system = system_repo
        self._secrets = secrets

    def current(self) -> Settings:
        saved = SystemSettingsResponse.model_validate(self._system.get_all_settings())
        provider = saved.web_search_provider or self._env.web_search_provider
        # Each provider has its own key, so a key never goes to another company.
        key = self._secrets.get(f"{_PREFIX}:{provider}")
        if key is None and provider == self._env.web_search_provider:
            key = self._env.web_search_api_key
        return self._env.model_copy(
            update={
                "web_search_provider": provider,
                "web_search_api_key": key,
                "web_search_base_url": saved.web_search_base_url or self._env.web_search_base_url,
                "github_token": self._secrets.get(f"{_PREFIX}:github") or self._env.github_token,
            }
        )

    def list_secrets(self, principal: Principal) -> list[SearchSecretResponse]:
        require_role(principal.role, UserRole.VIEWER)
        hints = self._secrets.hints(_PREFIX)
        return [
            SearchSecretResponse(name=name, hint=hints.get(f"{_PREFIX}:{name}")) for name in _NAMES
        ]

    def save_secret(
        self, principal: Principal, name: SearchSecretName, value: str
    ) -> SearchSecretResponse:
        require_role(principal.role, UserRole.ADMIN)
        hint = self._secrets.put(f"{_PREFIX}:{name}", value)
        self._audit(principal, "settings.secret_saved", name)
        return SearchSecretResponse(name=name, hint=hint)

    def delete_secret(self, principal: Principal, name: SearchSecretName) -> None:
        require_role(principal.role, UserRole.ADMIN)
        self._secrets.delete(f"{_PREFIX}:{name}")
        self._audit(principal, "settings.secret_deleted", name)

    def _audit(self, principal: Principal, action: str, name: str) -> None:
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action=action,
            target_type="settings",
            target_id=name,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
