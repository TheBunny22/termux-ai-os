"""FastAPI authentication, CSRF, and service dependency helpers."""

from __future__ import annotations

import hmac
from collections.abc import Callable

from fastapi import Depends, Request

from app.domain.errors import forbidden, unauthenticated
from app.security.rbac import require_scope as _enforce_scope
from app.security.tokens import hash_token
from app.services.agent_core_service import AgentCoreService
from app.services.agent_files import AgentFileService
from app.services.agent_service import AgentService
from app.services.approvals import ApprovalService
from app.services.auth_service import AuthService
from app.services.blueprint_service import BlueprintService
from app.services.conversation_service import ConversationService
from app.services.extension_service import ExtensionService
from app.services.principal import Principal
from app.services.provider_service import ProviderService
from app.services.run_service import RunService
from app.services.schedule_service import ScheduleService
from app.services.search_settings import SearchSettings
from app.services.skill_service import SkillService
from app.services.system_action_service import SystemActionService
from app.services.system_agent_service import SystemAgentService
from app.services.system_service import SystemService

SESSION_COOKIE_NAME = "tao_session"
CSRF_HEADER_NAME = "x-csrf-token"
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def get_auth_service(request: Request) -> AuthService:
    svc: AuthService = request.app.state.auth_service
    return svc


def get_agent_service(request: Request) -> AgentService:
    svc: AgentService = request.app.state.agent_service
    return svc


def get_agent_core_service(request: Request) -> AgentCoreService:
    svc: AgentCoreService = request.app.state.agent_core_service
    return svc


def get_provider_service(request: Request) -> ProviderService:
    svc: ProviderService = request.app.state.provider_service
    return svc


def get_extension_service(request: Request) -> ExtensionService:
    svc: ExtensionService = request.app.state.extension_service
    return svc


def get_blueprint_service(request: Request) -> BlueprintService:
    svc: BlueprintService = request.app.state.blueprint_service
    return svc


def get_agent_file_service(request: Request) -> AgentFileService:
    svc: AgentFileService = request.app.state.agent_file_service
    return svc


def get_schedule_service(request: Request) -> ScheduleService:
    svc: ScheduleService = request.app.state.schedule_service
    return svc


def get_search_settings(request: Request) -> SearchSettings:
    svc: SearchSettings = request.app.state.search_settings
    return svc


def get_approval_service(request: Request) -> ApprovalService:
    svc: ApprovalService = request.app.state.approval_service
    return svc


def get_system_agent_service(request: Request) -> SystemAgentService:
    svc: SystemAgentService = request.app.state.system_agent_service
    return svc


def get_system_action_service(request: Request) -> SystemActionService:
    svc: SystemActionService = request.app.state.system_action_service
    return svc


def get_skill_service(request: Request) -> SkillService:
    svc: SkillService = request.app.state.skill_service
    return svc


def get_system_service(request: Request) -> SystemService:
    svc: SystemService = request.app.state.system_service
    return svc


def get_conversation_service(request: Request) -> ConversationService:
    svc: ConversationService = request.app.state.conversation_service
    return svc


def get_run_service(request: Request) -> RunService:
    svc: RunService = request.app.state.run_service
    return svc


def get_request_id(request: Request) -> str | None:
    value = getattr(request.state, "request_id", None)
    return value if isinstance(value, str) else None


def get_client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def require_principal(request: Request) -> Principal:
    """Authenticate via Bearer API token OR HttpOnly session cookie (+ CSRF on mutations)."""
    auth_service = get_auth_service(request)
    ip_address = get_client_ip(request)
    request_id = get_request_id(request)

    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        raw_token = auth_header[7:].strip()
        if not raw_token:
            raise unauthenticated("Bearer token is empty.")
        return auth_service.authenticate_api_token(
            raw_token,
            ip_address=ip_address,
            request_id=request_id,
        )

    session_token = request.cookies.get(SESSION_COOKIE_NAME)
    if not session_token:
        raise unauthenticated("Authentication required.")

    principal = auth_service.authenticate_session(
        session_token,
        ip_address=ip_address,
        request_id=request_id,
    )

    if request.method.upper() in _UNSAFE_METHODS:
        csrf_header = request.headers.get(CSRF_HEADER_NAME, "").strip()
        if not csrf_header or not principal.csrf_token_hash:
            raise forbidden("Missing CSRF token.")
        if not hmac.compare_digest(hash_token(csrf_header), principal.csrf_token_hash):
            raise forbidden("Invalid CSRF token.")

    return principal


def require_scope(required_scope: str) -> Callable[..., None]:
    """FastAPI dependency that enforces an API token scope.

    Session users carry ``scopes=None`` and retain role-based access; API tokens
    must explicitly include ``required_scope`` (or ``"*"``).
    """

    def _dependency(principal: Principal = Depends(require_principal)) -> None:
        _enforce_scope(principal.scopes, required_scope)

    return _dependency
