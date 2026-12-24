"""Agent CRUD, permissions, and supervised lifecycle orchestration service."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Awaitable, Callable

from app.config import Settings
from app.db.repositories.agents import AgentRepository
from app.db.repositories.providers import ProviderRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import (
    AgentDesiredState,
    AgentLifecycleState,
    PermissionAction,
    PermissionScopeType,
    RestartPolicy,
    UserRole,
)
from app.domain.errors import conflict, not_found, policy_denied
from app.runtime.supervisor import ProcessSupervisor
from app.schemas.agents import (
    AgentCreateRequest,
    AgentParameters,
    AgentPermissionInput,
    AgentPermissionResponse,
    AgentProcessResponse,
    AgentResponse,
    AgentUpdateRequest,
)
from app.schemas.system import SystemSettingsResponse
from app.security.path_guard import resolve_within_root
from app.security.rbac import require_role
from app.services.agent_access import (
    SYSTEM_TOOL_NAMES,
    can_use_system_agent,
    require_agent,
    require_editable_agent,
)
from app.services.principal import Principal

_MAX_AGENTS = 200


def _process_from_row(row: sqlite3.Row) -> AgentProcessResponse:
    return AgentProcessResponse(
        id=str(row["id"]),
        agent_id=str(row["agent_id"]),
        pid=int(row["pid"]) if row["pid"] is not None else None,
        status=str(row["status"]),
        started_at=str(row["started_at"]),
        exited_at=str(row["exited_at"]) if row["exited_at"] else None,
        exit_code=int(row["exit_code"]) if row["exit_code"] is not None else None,
        stop_reason=str(row["stop_reason"]) if row["stop_reason"] else None,
        restart_attempt=int(row["restart_attempt"]),
        last_heartbeat_at=str(row["last_heartbeat_at"]) if row["last_heartbeat_at"] else None,
        rss_bytes=int(row["rss_bytes"]) if row["rss_bytes"] is not None else None,
        cpu_percent=float(row["cpu_percent"]) if row["cpu_percent"] is not None else None,
    )


def _agent_from_row(
    row: sqlite3.Row,
    active_process: sqlite3.Row | None = None,
) -> AgentResponse:
    params_raw = json.loads(str(row["parameters_json"]))
    return AgentResponse(
        id=str(row["id"]),
        slug=str(row["slug"]),
        name=str(row["name"]),
        description=str(row["description"]),
        provider_id=str(row["provider_id"]) if row["provider_id"] else None,
        model=str(row["model"]),
        system_prompt=str(row["system_prompt"]),
        lifecycle_state=AgentLifecycleState(str(row["lifecycle_state"])),
        desired_state=AgentDesiredState(str(row["desired_state"])),
        restart_policy=RestartPolicy(str(row["restart_policy"])),
        max_restarts=int(row["max_restarts"]),
        heartbeat_interval_sec=int(row["heartbeat_interval_sec"]),
        max_concurrent_runs=int(row["max_concurrent_runs"]),
        workspace_dir=str(row["workspace_dir"]),
        parameters=AgentParameters.model_validate(params_raw),
        last_error=str(row["last_error"]) if row["last_error"] else None,
        active_process=_process_from_row(active_process) if active_process is not None else None,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _permission_from_row(row: sqlite3.Row) -> AgentPermissionResponse:
    return AgentPermissionResponse(
        id=str(row["id"]),
        agent_id=str(row["agent_id"]),
        scope_type=PermissionScopeType(str(row["scope_type"])),
        resource_id=str(row["resource_id"]),
        action=PermissionAction(str(row["action"])),
        allowed=bool(row["allowed"]),
        created_at=str(row["created_at"]),
    )


class AgentService:
    def __init__(
        self,
        settings: Settings,
        repo: AgentRepository,
        provider_repo: ProviderRepository,
        system_repo: SystemRepository,
        supervisor: ProcessSupervisor,
        cancel_runs: Callable[[str], Awaitable[None]],
    ) -> None:
        self._settings = settings
        self._repo = repo
        self._providers = provider_repo
        self._system = system_repo
        self._supervisor = supervisor
        self._cancel_runs = cancel_runs

    def _hydrate(self, row: sqlite3.Row) -> AgentResponse:
        proc = self._repo.get_active_process(str(row["id"]))
        return _agent_from_row(row, active_process=proc)

    def list_agents(
        self,
        principal: Principal,
        *,
        state: str | None = None,
        provider_id: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AgentResponse]:
        require_role(principal.role, UserRole.VIEWER)
        rows = self._repo.list_agents(
            state=state,
            provider_id=provider_id,
            query=query,
            limit=limit,
            offset=offset,
        )
        return [self._hydrate(r) for r in rows]

    def get_agent(self, principal: Principal, agent_id: str) -> AgentResponse:
        require_role(principal.role, UserRole.VIEWER)
        return self._hydrate(require_agent(self._repo, principal, agent_id))

    def list_all(self, principal: Principal) -> list[AgentResponse]:
        return self.list_agents(principal, limit=_MAX_AGENTS)

    def find_agent(self, principal: Principal, wanted: str) -> AgentResponse:
        """By ID or slug, else by a name that only one agent has. Never the system agent."""
        wanted = wanted.strip().lower()
        agents = self.list_all(principal)
        found = [a for a in agents if wanted in (a.id, a.slug)] or [
            a for a in agents if a.name.lower() == wanted
        ]
        if not found:
            raise not_found("No agent with that name or ID. Call system.agents to see all.")
        if len(found) > 1:
            raise conflict(f"{len(found)} agents have this name. Use the ID instead.")
        return found[0]

    def can_watch(self, principal: Principal, channel: str) -> bool:
        """Live events of the system agent are only for administrators."""
        return can_use_system_agent(principal) or not self._repo.is_system_channel(channel)

    def create_agent(self, principal: Principal, payload: AgentCreateRequest) -> AgentResponse:
        require_role(principal.role, UserRole.OPERATOR)
        if self._repo.get_by_slug(payload.slug):
            raise conflict(f"Agent slug '{payload.slug}' already exists.")
        if payload.provider_id and not self._providers.get_provider(payload.provider_id):
            raise not_found("Referenced provider does not exist.")

        agent_id = str(uuid.uuid4())
        rel_workspace = f"workspaces/agents/{agent_id}"
        target_dir = resolve_within_root(self._settings.workspaces_dir, agent_id)
        if target_dir is not None:
            target_dir.mkdir(parents=True, exist_ok=True)
        system = SystemSettingsResponse.model_validate(self._system.get_all_settings())

        row = self._repo.create_agent(
            agent_id=agent_id,
            slug=payload.slug,
            name=payload.name.strip(),
            description=payload.description.strip(),
            provider_id=payload.provider_id,
            model=payload.model.strip(),
            system_prompt=payload.system_prompt,
            restart_policy=(payload.restart_policy or system.default_restart_policy).value,
            max_restarts=payload.max_restarts,
            heartbeat_interval_sec=payload.heartbeat_interval_sec,
            max_concurrent_runs=payload.max_concurrent_runs,
            workspace_dir=rel_workspace,
            parameters=payload.parameters.model_dump(exclude_none=True),
        )
        agent = self._hydrate(row)
        self._system.append_log(
            level="info",
            category="agent",
            source="agent.service",
            message=f"Created agent '{agent.name}' ({agent.slug}).",
            agent_id=agent.id,
        )
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="agent.created",
            target_type="agent",
            target_id=agent.id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return agent

    def update_agent(
        self,
        principal: Principal,
        agent_id: str,
        payload: AgentUpdateRequest,
    ) -> AgentResponse:
        require_role(principal.role, UserRole.OPERATOR)
        existing = require_editable_agent(self._repo, principal, agent_id)

        new_slug = payload.slug if payload.slug is not None else str(existing["slug"])
        if new_slug != str(existing["slug"]) and self._repo.get_by_slug(new_slug):
            raise conflict(f"Agent slug '{new_slug}' already exists.")

        new_provider = (
            payload.provider_id
            if payload.provider_id is not None
            else (str(existing["provider_id"]) if existing["provider_id"] else None)
        )
        if new_provider and not self._providers.get_provider(new_provider):
            raise not_found("Referenced provider does not exist.")

        parameters = AgentParameters.model_validate(
            json.loads(str(existing["parameters_json"]))
        ).model_dump(exclude_none=True)
        if payload.parameters is not None:
            parameters |= payload.parameters.model_dump(exclude_none=True)
        row = self._repo.update_agent(
            agent_id,
            slug=new_slug,
            name=payload.name.strip() if payload.name is not None else str(existing["name"]),
            description=(
                payload.description.strip()
                if payload.description is not None
                else str(existing["description"])
            ),
            provider_id=new_provider,
            model=payload.model.strip() if payload.model is not None else str(existing["model"]),
            system_prompt=(
                payload.system_prompt
                if payload.system_prompt is not None
                else str(existing["system_prompt"])
            ),
            restart_policy=(
                payload.restart_policy.value
                if payload.restart_policy is not None
                else str(existing["restart_policy"])
            ),
            max_restarts=(
                payload.max_restarts
                if payload.max_restarts is not None
                else int(existing["max_restarts"])
            ),
            heartbeat_interval_sec=(
                payload.heartbeat_interval_sec
                if payload.heartbeat_interval_sec is not None
                else int(existing["heartbeat_interval_sec"])
            ),
            max_concurrent_runs=(
                payload.max_concurrent_runs
                if payload.max_concurrent_runs is not None
                else int(existing["max_concurrent_runs"])
            ),
            parameters=parameters,
        )
        assert row is not None
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="agent.updated",
            target_type="agent",
            target_id=agent_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return self._hydrate(row)

    def delete_agent(self, principal: Principal, agent_id: str) -> None:
        require_role(principal.role, UserRole.ADMIN)
        existing = require_editable_agent(self._repo, principal, agent_id)
        if str(existing["lifecycle_state"]) in (
            AgentLifecycleState.STARTING.value,
            AgentLifecycleState.RUNNING.value,
            AgentLifecycleState.STOPPING.value,
        ):
            raise conflict("Stop the agent before deleting it.")
        self._repo.delete_agent(agent_id)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="agent.deleted",
            target_type="agent",
            target_id=agent_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )

    async def start_agent(self, principal: Principal, agent_id: str) -> AgentResponse:
        require_role(principal.role, UserRole.OPERATOR)
        require_editable_agent(self._repo, principal, agent_id)
        await self._supervisor.start_agent(agent_id)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="agent.started",
            target_type="agent",
            target_id=agent_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return self.get_agent(principal, agent_id)

    async def stop_agent(self, principal: Principal, agent_id: str) -> AgentResponse:
        require_role(principal.role, UserRole.OPERATOR)
        require_editable_agent(self._repo, principal, agent_id)
        await self._supervisor.stop_agent(agent_id, stop_reason="user_stop")
        await self._cancel_runs(agent_id)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="agent.stopped",
            target_type="agent",
            target_id=agent_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return self.get_agent(principal, agent_id)

    async def restart_agent(self, principal: Principal, agent_id: str) -> AgentResponse:
        require_role(principal.role, UserRole.OPERATOR)
        require_editable_agent(self._repo, principal, agent_id)
        await self._cancel_runs(agent_id)
        await self._supervisor.restart_agent(agent_id)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="agent.restarted",
            target_type="agent",
            target_id=agent_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return self.get_agent(principal, agent_id)

    async def disable_agent(self, principal: Principal, agent_id: str) -> AgentResponse:
        require_role(principal.role, UserRole.ADMIN)
        require_editable_agent(self._repo, principal, agent_id)
        await self._supervisor.stop_agent(agent_id, stop_reason="disabled")
        row = self._repo.set_states(
            agent_id,
            AgentLifecycleState.DISABLED.value,
            AgentDesiredState.DISABLED.value,
            last_error=None,
        )
        assert row is not None
        await self._cancel_runs(agent_id)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="agent.disabled",
            target_type="agent",
            target_id=agent_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return self._hydrate(row)

    def enable_agent(self, principal: Principal, agent_id: str) -> AgentResponse:
        require_role(principal.role, UserRole.ADMIN)
        require_editable_agent(self._repo, principal, agent_id)
        row = self._repo.set_states(
            agent_id,
            AgentLifecycleState.STOPPED.value,
            AgentDesiredState.STOPPED.value,
            last_error=None,
        )
        assert row is not None
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="agent.enabled",
            target_type="agent",
            target_id=agent_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return self._hydrate(row)

    def list_permissions(
        self,
        principal: Principal,
        agent_id: str,
    ) -> list[AgentPermissionResponse]:
        require_role(principal.role, UserRole.VIEWER)
        require_agent(self._repo, principal, agent_id)
        return [_permission_from_row(r) for r in self._repo.list_permissions(agent_id)]

    def replace_permissions(
        self,
        principal: Principal,
        agent_id: str,
        items: list[AgentPermissionInput],
    ) -> list[AgentPermissionResponse]:
        require_role(principal.role, UserRole.ADMIN)
        require_editable_agent(self._repo, principal, agent_id)
        reserved = SYSTEM_TOOL_NAMES.intersection(i.resource_id.strip() for i in items)
        if reserved:
            raise policy_denied(f"Reserved for the system agent: {', '.join(sorted(reserved))}.")
        rows = self._repo.replace_permissions(
            agent_id,
            [(i.scope_type.value, i.resource_id.strip(), i.action.value, i.allowed) for i in items],
        )
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="agent.permissions_updated",
            target_type="agent",
            target_id=agent_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return [_permission_from_row(r) for r in rows]

    def list_processes(
        self,
        principal: Principal,
        agent_id: str,
    ) -> list[AgentProcessResponse]:
        require_role(principal.role, UserRole.VIEWER)
        require_agent(self._repo, principal, agent_id)
        return [_process_from_row(row) for row in self._repo.list_processes(agent_id)]
