"""Streaming run execution service broadcasting sequenced events over EventBus."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from app.core.history import history_from_rows
from app.core.intelligence import AgentIntelligenceConfig, LoopConfig, PlanStepSchema
from app.core.loop_controller import AgenticLoopController
from app.core.memory_manager import wrap_untrusted_memories
from app.core.planner import PlanningEngine
from app.core.token_budget import (
    TokenBudgetManager,
    estimate_message_tokens,
    estimate_tokens,
    fit_tool_results,
    input_token_limit,
)
from app.db.repositories.agents import AgentRepository
from app.db.repositories.extensions import ExtensionRepository
from app.db.repositories.providers import ProviderRepository
from app.db.repositories.runs import RunRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import AgentDesiredState, PermissionScopeType, UserRole
from app.domain.errors import AppError, conflict, not_found, policy_denied
from app.events.bus import EventBus
from app.providers.base import ChatMessage, ToolCallRequest, ToolSpec
from app.schemas.runs import AgentMessageResponse, RunCreateRequest, RunResponse
from app.schemas.system import SystemSettingsResponse
from app.security.rbac import require_role
from app.security.redaction import redact_mapping, redact_text
from app.services.agent_access import require_agent
from app.services.agent_core_service import AgentCoreService
from app.services.approvals import ApprovalService, needs_approval
from app.services.conversation_service import ConversationService
from app.services.principal import Principal
from app.services.provider_service import ProviderService
from app.services.skill_service import SKILL_TOOL_NAME, SkillService
from app.tools.builtins.memory import MEMORY_TOOL_NAMES
from app.tools.executor import ToolExecutor
from app.tools.registry import ToolRegistry

logger = logging.getLogger("app.services.run_service")

_DEFAULT_RUN_TIMEOUT_SEC = 120.0
# In-process cancels interrupt the task directly; the stored flag is only a fallback.
_CANCEL_POLL_INTERVAL_SEC = 0.25
_CANCEL_WAIT_SEC = 5.0
_INTERNAL_ERROR_MESSAGE = "Run failed due to an unexpected internal error."
DELEGATE_TOOL_NAME = "agent_delegate"
MAX_DELEGATION_DEPTH = 2
_MIN_RETRY_TOKENS = 4096
_TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled", "timed_out"})


def _run_from_row(row: sqlite3.Row) -> RunResponse:
    return RunResponse(
        id=str(row["id"]),
        agent_id=str(row["agent_id"]),
        conversation_id=str(row["conversation_id"]) if row["conversation_id"] else None,
        status=str(row["status"]),
        input_text=str(row["input_text"]),
        output_text=str(row["output_text"]) if row["output_text"] is not None else None,
        provider_type=str(row["provider_type"]) if row["provider_type"] else None,
        model=str(row["model"]) if row["model"] else None,
        prompt_tokens=int(row["prompt_tokens"]) if row["prompt_tokens"] is not None else None,
        completion_tokens=(
            int(row["completion_tokens"]) if row["completion_tokens"] is not None else None
        ),
        total_tokens=int(row["total_tokens"]) if row["total_tokens"] is not None else None,
        latency_ms=int(row["latency_ms"]) if row["latency_ms"] is not None else None,
        error_code=str(row["error_code"]) if row["error_code"] else None,
        error_message=str(row["error_message"]) if row["error_message"] else None,
        cancel_requested=bool(row["cancel_requested"]),
        created_at=str(row["created_at"]),
        started_at=str(row["started_at"]) if row["started_at"] else None,
        completed_at=str(row["completed_at"]) if row["completed_at"] else None,
    )


def _msg_from_row(row: sqlite3.Row) -> AgentMessageResponse:
    return AgentMessageResponse(
        id=str(row["id"]),
        agent_id=str(row["agent_id"]),
        run_id=str(row["run_id"]) if row["run_id"] else None,
        conversation_id=str(row["conversation_id"]) if row["conversation_id"] else None,
        role=str(row["role"]),
        content=str(row["content"]),
        tool_name=str(row["tool_name"]) if row["tool_name"] else None,
        tool_call_id=str(row["tool_call_id"]) if row["tool_call_id"] else None,
        metadata=dict(json.loads(str(row["metadata_json"]))),
        created_at=str(row["created_at"]),
    )


class RunService:
    """Orchestrates persisted runs, streaming output, timeouts, retries, and WS events."""

    def __init__(
        self,
        runs_repo: RunRepository,
        agent_repo: AgentRepository,
        provider_repo: ProviderRepository,
        provider_service: ProviderService,
        system_repo: SystemRepository,
        event_bus: EventBus,
        conversations: ConversationService,
        *,
        ext_repo: ExtensionRepository | None = None,
        tool_registry: ToolRegistry | None = None,
        tool_executor: ToolExecutor | None = None,
        agent_core: AgentCoreService | None = None,
        skills: SkillService | None = None,
        approvals: ApprovalService | None = None,
    ) -> None:
        self._runs = runs_repo
        self._agents = agent_repo
        self._providers = provider_repo
        self._provider_service = provider_service
        self._system = system_repo
        self._bus = event_bus
        self._conversations = conversations
        self._ext = ext_repo
        self._tool_registry = tool_registry
        self._tool_executor = tool_executor
        self._agent_core = agent_core
        self._skills = skills
        self._approvals = approvals
        self._token_budget = TokenBudgetManager()
        self._planner = PlanningEngine()
        self._active_tasks: dict[str, asyncio.Task[None]] = {}
        self._run_sequences: dict[str, int] = {}
        # Delegated runs mapped to depth (1 = child of user run, max MAX_DELEGATION_DEPTH).
        self._delegated_runs: dict[str, int] = {}
        self._delegation_chain: dict[str, frozenset[str]] = {}
        self._run_conversations: dict[str, str] = {}
        self._run_principals: dict[str, Principal] = {}
        # Tokens of unfinished runs: run id -> (agent id, tokens so far).
        self._live_tokens: dict[str, tuple[str, int]] = {}

    def _check_token_limits(self, agent_id: str, limits: LoopConfig, run_tokens: int = 0) -> None:
        """Refuse to use more tokens once a limit of the run, agent, or whole app is reached."""

        def refuse(who: str, limit: int, until: str) -> AppError:
            return AppError(
                "TOKEN_LIMIT",
                f"{who} reached the limit of {limit:,} tokens. {until}",
                status_code=429,
            )

        if limits.max_tokens_per_run and run_tokens >= limits.max_tokens_per_run:
            raise refuse("This run", limits.max_tokens_per_run, "Raise it in the agent's settings.")
        everyone = SystemSettingsResponse.model_validate(
            self._system.get_all_settings()
        ).daily_token_limit
        if not limits.max_tokens_per_day and not everyone:
            return
        midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        since = midnight.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        live = list(self._live_tokens.values())
        if limits.max_tokens_per_day:
            used = self._runs.tokens_used_since(since, agent_id)
            if used + sum(n for a, n in live if a == agent_id) >= limits.max_tokens_per_day:
                raise refuse(
                    "This agent",
                    limits.max_tokens_per_day,
                    "It works again tomorrow, or when you raise its daily limit.",
                )
        if everyone and self._runs.tokens_used_since(since) + sum(n for _, n in live) >= everyone:
            raise refuse(
                "All agents together",
                everyone,
                "They work again tomorrow, or when you raise the daily limit in Settings.",
            )

    def _tool_risks(self) -> dict[str, str]:
        if self._ext is None:
            return {}
        return {str(row["name"]): str(row["risk_level"]) for row in self._ext.list_tools()}

    def _read_only_tool_names(self) -> set[str]:
        if self._ext is None:
            return set()
        return {
            str(row["name"])
            for row in self._ext.list_tools()
            if str(row["permission_scope"]).endswith(("read_only", ":read"))
            and bool(row["enabled"])
        }

    def _allowed_tool_specs(self, agent_id: str) -> list[ToolSpec]:
        """Return ToolSpecs explicitly granted to this agent, enabled, and loaded."""
        if self._ext is None or self._tool_registry is None or self._tool_executor is None:
            return []
        perms = self._agents.list_permissions(agent_id)
        allowed_names = {
            str(p["resource_id"])
            for p in perms
            if str(p["scope_type"]) == PermissionScopeType.TOOL.value and bool(p["allowed"])
        }
        if not allowed_names:
            return []
        specs: list[ToolSpec] = []
        for row in self._ext.list_tools():
            name = str(row["name"])
            if name not in allowed_names or not bool(row["enabled"]):
                continue
            if self._tool_registry.get_handler(name) is None:
                continue
            try:
                schema = dict(json.loads(str(row["input_schema_json"])))
            except (json.JSONDecodeError, TypeError):
                schema = {"type": "object"}
            specs.append(
                ToolSpec(
                    name=name,
                    description=str(row["description"]),
                    input_schema=schema,
                )
            )
        return specs

    def reconcile_orphaned_runs(self) -> int:
        """Mark stale active runs from an abrupt control-plane exit as failed."""
        count = self._runs.reconcile_orphaned_runs()
        if self._agent_core is not None:
            self._agent_core.mark_interrupted_states()
        return count

    def _next_sequence(self, run_id: str) -> int:
        seq = self._run_sequences.get(run_id, 0) + 1
        self._run_sequences[run_id] = seq
        return seq

    def _emit_run_event(
        self,
        event_type: str,
        *,
        run_id: str,
        agent_id: str,
        payload: dict[str, Any],
        persist_message: str | None = None,
        persist_level: str = "info",
        persist_agent_id: bool = True,
    ) -> None:
        seq = self._next_sequence(run_id)
        full_payload = {
            "run_id": run_id,
            "agent_id": agent_id,
            "conversation_id": self._run_conversations.get(run_id),
            "sequence": seq,
            **payload,
        }
        self._bus.publish(
            event_type=event_type,
            channel=f"run:{run_id}",
            payload=full_payload,
            version=1,
            sequence=seq,
        )
        self._bus.publish(
            event_type=event_type,
            channel=f"agent:{agent_id}",
            payload=full_payload,
            version=1,
            sequence=seq,
        )
        if persist_message is not None:
            self._system.append_log(
                level=persist_level,
                category="run",
                source=event_type,
                message=persist_message,
                agent_id=agent_id if persist_agent_id else None,
                run_id=run_id,
                payload={
                    "stage": payload.get("stage") or payload.get("status"),
                    "sequence": seq,
                    "error_code": payload.get("error_code"),
                    "latency_ms": payload.get("latency_ms"),
                    "total_tokens": payload.get("total_tokens"),
                    "model": payload.get("model"),
                    "tool_name": payload.get("tool_name"),
                },
            )

    def _emit_stage(
        self,
        *,
        run_id: str,
        agent_id: str,
        stage: str,
        message: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        payload: dict[str, Any] = {"status": "running", "stage": stage, "message": message}
        if extra:
            payload.update(extra)
        self._emit_run_event(
            "run.status",
            run_id=run_id,
            agent_id=agent_id,
            payload=payload,
            persist_message=message,
        )

    def _finalize_run(
        self,
        *,
        run_id: str,
        agent_id: str,
        status: str,
        event_type: str,
        output_text: str | None,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        total_tokens: int | None,
        latency_ms: int,
        message: str,
        level: str = "info",
        error_code: str | None = None,
        error_message: str | None = None,
        save_assistant_message: bool = False,
        message_metadata: dict[str, Any] | None = None,
    ) -> None:
        self._live_tokens.pop(run_id, None)
        transitioned = self._runs.complete_run(
            run_id,
            status=status,
            output_text=output_text,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
            error_code=error_code,
            error_message=error_message,
        )
        if not transitioned:
            self._run_sequences.pop(run_id, None)
            return

        if save_assistant_message and output_text is not None:
            self._runs.append_message(
                agent_id=agent_id,
                run_id=run_id,
                role="assistant",
                content=output_text,
                metadata=message_metadata,
            )

        payload: dict[str, Any] = {
            "status": status,
            "stage": status,
            "message": message,
            "latency_ms": latency_ms,
            "total_tokens": total_tokens,
        }
        if error_code:
            payload["error_code"] = error_code
        if error_message:
            payload["error_message"] = error_message
        if status == "completed":
            payload["output_text"] = output_text or ""
            payload["empty_response"] = not bool(output_text)

        self._emit_run_event(
            event_type,
            run_id=run_id,
            agent_id=agent_id,
            payload=payload,
            persist_message=message,
            persist_level=level,
            persist_agent_id=(error_code != "AGENT_NOT_FOUND"),
        )
        self._run_sequences.pop(run_id, None)

    def list_runs(
        self, principal: Principal, agent_id: str, conversation_id: str | None = None
    ) -> list[RunResponse]:
        require_role(principal.role, UserRole.VIEWER)
        require_agent(self._agents, principal, agent_id)
        if conversation_id is not None:
            self._conversations.require_conversation(agent_id, conversation_id)
        rows = self._runs.list_runs(agent_id, conversation_id=conversation_id)
        return [_run_from_row(r) for r in rows]

    def get_run(self, principal: Principal, agent_id: str, run_id: str) -> RunResponse:
        require_role(principal.role, UserRole.VIEWER)
        require_agent(self._agents, principal, agent_id)
        row = self._runs.get_run(run_id)
        if not row or str(row["agent_id"]) != agent_id:
            raise not_found("Run not found.")
        return _run_from_row(row)

    def list_messages(
        self, principal: Principal, agent_id: str, conversation_id: str | None = None
    ) -> list[AgentMessageResponse]:
        require_role(principal.role, UserRole.VIEWER)
        require_agent(self._agents, principal, agent_id)
        if conversation_id is not None:
            self._conversations.require_conversation(agent_id, conversation_id)
        rows = self._runs.list_messages(agent_id, conversation_id=conversation_id)
        return [_msg_from_row(r) for r in rows]

    def create_run(
        self,
        principal: Principal,
        agent_id: str,
        payload: RunCreateRequest,
        *,
        even_if_stopped: bool = False,
    ) -> RunResponse:
        """``even_if_stopped`` is for one approved test of an agent before it is started."""
        require_role(principal.role, UserRole.OPERATOR)
        agent_row = require_agent(self._agents, principal, agent_id)
        return self._start_run(
            agent_row,
            payload.input_text,
            initiated_by=principal.user_id,
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            request_id=principal.request_id,
            ip_address=principal.ip_address,
            conversation_id=payload.conversation_id,
            principal=principal,
            even_if_stopped=even_if_stopped,
        )

    def start_scheduled(
        self,
        agent_id: str,
        prompt: str,
        *,
        schedule_name: str,
        conversation_id: str | None,
        created_by: str | None,
    ) -> RunResponse:
        """Start a run for a schedule, in the schedule's own chat."""
        agent_row = self._agents.get_agent(agent_id)
        if not agent_row:
            raise not_found("Agent not found.")
        return self._start_run(
            agent_row,
            prompt,
            initiated_by=created_by,
            actor_type="system",
            actor_id="schedule",
            conversation_id=conversation_id,
            schedule_name=schedule_name,
        )

    def _start_run(
        self,
        agent_row: sqlite3.Row,
        input_text: str,
        *,
        initiated_by: str | None,
        actor_type: str,
        actor_id: str,
        request_id: str | None = None,
        ip_address: str | None = None,
        parent_run_id: str | None = None,
        conversation_id: str | None = None,
        delegated_by: str | None = None,
        schedule_name: str | None = None,
        principal: Principal | None = None,
        even_if_stopped: bool = False,
    ) -> RunResponse:
        agent_id = str(agent_row["id"])
        if bool(agent_row["is_system"]) and principal is None:
            raise policy_denied("The system agent works only for a signed-in administrator.")
        state = str(agent_row["desired_state"])
        if state != AgentDesiredState.RUNNING.value and not (
            even_if_stopped and state == AgentDesiredState.STOPPED.value
        ):
            raise conflict(
                f"Start '{agent_row['name']}' first. A stopped or disabled agent does not work."
            )
        if schedule_name is not None:
            conversation_id = self._conversations.open_for_schedule(
                agent_id, conversation_id, schedule_name
            )
        else:
            conversation_id = self._conversations.open_for_run(
                agent_id, conversation_id, delegated_by=delegated_by
            )
        max_concurrent = int(agent_row["max_concurrent_runs"])
        provider_id = str(agent_row["provider_id"]) if agent_row["provider_id"] else None
        provider_row = self._providers.get_provider(provider_id) if provider_id else None
        provider_type = str(provider_row["provider_type"]) if provider_row else None
        model = str(agent_row["model"])

        run_id = str(uuid.uuid4())
        row = self._runs.create_run(
            run_id=run_id,
            agent_id=agent_id,
            initiated_by=initiated_by,
            input_text=input_text,
            provider_type=provider_type,
            model=model,
            max_concurrent=max_concurrent,
            conversation_id=conversation_id,
        )
        if row is None:
            if delegated_by is not None or schedule_name is not None:
                self._conversations.discard_if_empty(conversation_id)
            raise AppError(
                "CAPACITY_EXCEEDED",
                f"Agent has reached the maximum concurrent runs cap of {max_concurrent}.",
                status_code=429,
            )
        self._run_conversations[run_id] = conversation_id
        if principal is not None:
            self._run_principals[run_id] = principal
        self._conversations.record_use(conversation_id, input_text)
        self._runs.append_message(
            agent_id=agent_id,
            run_id=run_id,
            role="user",
            content=input_text,
        )
        self._system.append_audit(
            actor_type=actor_type,
            actor_id=actor_id,
            action="run.created",
            target_type="run",
            target_id=run_id,
            outcome="success",
            request_id=request_id,
            ip_address=ip_address,
            metadata={"parent_run_id": parent_run_id} if parent_run_id else None,
        )
        self._emit_run_event(
            "run.queued",
            run_id=run_id,
            agent_id=agent_id,
            payload={
                "status": "queued",
                "stage": "queued",
                "message": "Run queued for execution.",
                "model": model,
            },
            persist_message=f"Run queued for model '{model}'.",
        )

        if parent_run_id:
            parent_depth = self._delegated_runs.get(parent_run_id, 0)
            self._delegated_runs[run_id] = parent_depth + 1
            parent_chain = self._delegation_chain.get(parent_run_id, frozenset())
            self._delegation_chain[run_id] = (
                parent_chain | ({actor_id} if actor_id else set()) | {agent_id}
            )
        task = asyncio.create_task(self._execute_run(run_id, agent_id, input_text))
        self._active_tasks[run_id] = task
        task.add_done_callback(lambda t: self._on_run_task_done(t, run_id, agent_id))
        return _run_from_row(row)

    def _teammates(self, agent_id: str) -> list[sqlite3.Row]:
        """Other started agents granted delegation, isolated per team prefix (vs-/qh-)."""
        caller = self._agents.get_agent(agent_id)
        caller_slug = str(caller["slug"]) if caller else ""
        team_prefix = next((p for p in ("vs-", "qh-") if caller_slug.startswith(p)), None)
        return [
            row
            for row in self._agents.list_agents_with_tool(DELEGATE_TOOL_NAME)
            if str(row["id"]) != agent_id
            and str(row["desired_state"]) == AgentDesiredState.RUNNING.value
            and (team_prefix is None or str(row["slug"]).startswith(team_prefix))
        ]

    async def delegate(
        self, *, agent_id: str, parent_run_id: str | None, target_slug: str, task: str
    ) -> dict[str, Any]:
        """Run ``task`` on a teammate and return its answer. Delegation is one level deep."""
        parent = self._runs.get_run(parent_run_id) if parent_run_id else None
        parent_depth = self._delegated_runs.get(parent_run_id, 0) if parent_run_id else 0
        if parent is None or parent_run_id is None or parent_depth >= MAX_DELEGATION_DEPTH:
            raise policy_denied(
                f"Delegation depth limit ({MAX_DELEGATION_DEPTH}) reached for this run."
            )
        payload = RunCreateRequest(input_text=task)
        caller = self._agents.get_agent(agent_id)
        chain = self._delegation_chain.get(parent_run_id, frozenset({agent_id})) | {agent_id}
        teammates = {
            str(row["slug"]): row
            for row in self._teammates(agent_id)
            if str(row["id"]) not in chain
        }
        if target_slug not in teammates:
            raise policy_denied(f"Unknown teammate. Available: {', '.join(teammates) or 'none'}.")
        run = self._start_run(
            teammates[target_slug],
            payload.input_text,
            initiated_by=str(parent["initiated_by"]) if parent["initiated_by"] else None,
            actor_type="system",
            actor_id=agent_id,
            parent_run_id=parent_run_id,
            delegated_by=str(caller["name"]) if caller else "another agent",
        )
        child = self._active_tasks[run.id]
        started = time.monotonic()
        self._emit_run_event(
            "subagent.started",
            run_id=parent_run_id,
            agent_id=agent_id,
            payload={
                "subagent_slug": target_slug,
                "subagent_run_id": run.id,
                "task": task[:200],
            },
            persist_message=f"Delegated task to sub-agent '{target_slug}'.",
        )
        try:
            # Awaiting the task directly would lose our own cancellation: runs absorb theirs.
            await asyncio.wait({child})
        except asyncio.CancelledError:
            child.cancel()
            self._emit_run_event(
                "subagent.cancelled",
                run_id=parent_run_id,
                agent_id=agent_id,
                payload={
                    "subagent_slug": target_slug,
                    "subagent_run_id": run.id,
                    "duration_ms": int((time.monotonic() - started) * 1000),
                },
                persist_message=f"Sub-agent '{target_slug}' cancelled.",
                persist_level="warning",
            )
            raise
        duration_ms = int((time.monotonic() - started) * 1000)
        row = self._runs.get_run(run.id)
        status = str(row["status"]) if row else "failed"
        if row is None or status != "completed":
            reason = (row["error_message"] if row else None) or "no details"
            self._emit_run_event(
                "subagent.failed",
                run_id=parent_run_id,
                agent_id=agent_id,
                payload={
                    "subagent_slug": target_slug,
                    "subagent_run_id": run.id,
                    "duration_ms": duration_ms,
                    "reason": str(reason)[:200],
                },
                persist_message=f"Sub-agent '{target_slug}' failed: {reason}",
                persist_level="error",
            )
            raise AppError("DELEGATION_FAILED", f"{target_slug} run {status}: {reason}")
        self._emit_run_event(
            "subagent.completed",
            run_id=parent_run_id,
            agent_id=agent_id,
            payload={
                "subagent_slug": target_slug,
                "subagent_run_id": run.id,
                "duration_ms": duration_ms,
            },
            persist_message=f"Sub-agent '{target_slug}' completed.",
        )
        return {"agent": target_slug, "run_id": run.id, "answer": str(row["output_text"] or "")}

    def _on_run_task_done(self, task: asyncio.Task[None], run_id: str, agent_id: str) -> None:
        """Safety net: a finished task must never leave its run queued or running."""
        self._active_tasks.pop(run_id, None)
        self._live_tokens.pop(run_id, None)
        self._run_principals.pop(run_id, None)
        self._delegated_runs.pop(run_id, None)
        self._delegation_chain.pop(run_id, None)
        cancelled = task.cancelled()
        exc = None if cancelled else task.exception()
        if exc is not None:
            logger.error("Run %s ended with unhandled %s.", run_id, type(exc).__name__)
        try:
            row = self._runs.get_run(run_id)
            if row is None or str(row["status"]) in _TERMINAL_STATUSES:
                return
            message = "Run cancelled." if cancelled else _INTERNAL_ERROR_MESSAGE
            self._finalize_run(
                run_id=run_id,
                agent_id=agent_id,
                status="cancelled" if cancelled else "failed",
                event_type="run.cancelled" if cancelled else "run.failed",
                output_text=None,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                latency_ms=0,
                message=message,
                level="warning" if cancelled else "error",
                error_code=None if cancelled else "INTERNAL_ERROR",
                error_message=None if cancelled else message,
            )
        except Exception as final_exc:
            logger.error("Could not finalize run %s: %s.", run_id, type(final_exc).__name__)
        finally:
            self._run_conversations.pop(run_id, None)

    def retry_run(self, principal: Principal, agent_id: str, run_id: str) -> RunResponse:
        """Start a fresh run using the prompt from a terminal run."""
        require_role(principal.role, UserRole.OPERATOR)
        require_agent(self._agents, principal, agent_id)
        existing = self._runs.get_run(run_id)
        if not existing or str(existing["agent_id"]) != agent_id:
            raise not_found("Run not found.")
        status = str(existing["status"])
        if status not in _TERMINAL_STATUSES:
            raise conflict("Only completed, failed, cancelled, or timed-out runs can be retried.")
        retried = self.create_run(
            principal,
            agent_id,
            RunCreateRequest(
                input_text=str(existing["input_text"]),
                conversation_id=existing["conversation_id"],
            ),
        )
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="run.retried",
            target_type="run",
            target_id=retried.id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
            metadata={"previous_run_id": run_id},
        )
        return retried

    def cancel_run(self, principal: Principal, agent_id: str, run_id: str) -> RunResponse:
        require_role(principal.role, UserRole.OPERATOR)
        require_agent(self._agents, principal, agent_id)
        row = self._runs.get_run(run_id)
        if not row or str(row["agent_id"]) != agent_id:
            raise not_found("Run not found.")
        if self._runs.request_cancel(run_id):
            self._emit_run_event(
                "run.cancel_requested",
                run_id=run_id,
                agent_id=agent_id,
                payload={
                    "status": str(row["status"]),
                    "stage": "cancel_requested",
                    "message": "Cancellation requested.",
                },
                persist_message="Cancellation requested by operator.",
                persist_level="warning",
            )
            task = self._active_tasks.get(run_id)
            if task is not None and not task.done():
                task.cancel()
        return self.get_run(principal, agent_id, run_id)

    async def cancel_agent_runs(self, agent_id: str) -> None:
        """End everything the agent is working on, for when it is stopped or disabled."""
        tasks = []
        for run_id in self._runs.active_run_ids(agent_id):
            self._runs.request_cancel(run_id)
            task = self._active_tasks.get(run_id)
            if task is not None:
                task.cancel()
                tasks.append(task)
        if tasks:
            await asyncio.wait(tasks, timeout=_CANCEL_WAIT_SEC)

    async def shutdown(self) -> None:
        tasks = list(self._active_tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _execute_run(self, run_id: str, agent_id: str, input_text: str) -> None:
        conversation_id = self._run_conversations.get(run_id)
        started = time.monotonic()
        if self._runs.is_cancel_requested(run_id):
            self._finalize_run(
                run_id=run_id,
                agent_id=agent_id,
                status="cancelled",
                event_type="run.cancelled",
                output_text=None,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                latency_ms=0,
                message="Run cancelled before execution started.",
                level="warning",
            )
            return

        if not self._runs.mark_running(run_id):
            self._run_sequences.pop(run_id, None)
            return

        agent_row = self._agents.get_agent(agent_id)
        if not agent_row:
            self._finalize_run(
                run_id=run_id,
                agent_id=agent_id,
                status="failed",
                event_type="run.failed",
                output_text=None,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                latency_ms=0,
                message="Agent not found.",
                level="error",
                error_code="AGENT_NOT_FOUND",
                error_message="Agent not found.",
            )
            return

        model = str(agent_row["model"])
        provider_id = str(agent_row["provider_id"]) if agent_row["provider_id"] else None
        try:
            params = json.loads(str(agent_row["parameters_json"]))
        except (json.JSONDecodeError, TypeError):
            self._finalize_run(
                run_id=run_id,
                agent_id=agent_id,
                status="failed",
                event_type="run.failed",
                output_text=None,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                latency_ms=0,
                message="Agent parameters are not valid JSON.",
                level="error",
                error_code="INVALID_PARAMETERS",
                error_message="Agent parameters are not valid JSON.",
            )
            return

        self._emit_run_event(
            "run.started",
            run_id=run_id,
            agent_id=agent_id,
            payload={
                "status": "running",
                "stage": "initializing",
                "message": "Initializing run context…",
                "model": model,
            },
            persist_message=f"Initializing run with model '{model}'.",
        )

        if not provider_id:
            latency_ms = int((time.monotonic() - started) * 1000)
            msg = "No provider is assigned to this agent. Edit agent configuration first."
            self._finalize_run(
                run_id=run_id,
                agent_id=agent_id,
                status="failed",
                event_type="run.failed",
                output_text=None,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                latency_ms=latency_ms,
                message=msg,
                level="error",
                error_code="PROVIDER_NOT_ASSIGNED",
                error_message=msg,
            )
            return

        intel = (
            self._agent_core.get_effective_config(agent_id)
            if self._agent_core is not None
            else AgentIntelligenceConfig()
        )
        raw_timeout = params.get(
            "run_timeout_sec", intel.loop.timeout_sec or _DEFAULT_RUN_TIMEOUT_SEC
        )
        try:
            timeout_sec = max(5.0, min(1800.0, float(raw_timeout)))
        except (TypeError, ValueError):
            timeout_sec = _DEFAULT_RUN_TIMEOUT_SEC

        limits = intel.loop
        max_rounds = limits.max_iterations
        tool_specs = self._allowed_tool_specs(agent_id) if limits.max_tool_calls else []
        if not intel.memory.enabled:
            tool_specs = [t for t in tool_specs if t.name not in MEMORY_TOOL_NAMES]
        teammates: list[sqlite3.Row] = []
        if any(t.name == DELEGATE_TOOL_NAME for t in tool_specs):
            depth = self._delegated_runs.get(run_id, 0)
            chain = self._delegation_chain.get(run_id, frozenset())
            teammates = (
                []
                if depth >= MAX_DELEGATION_DEPTH
                else [t for t in self._teammates(agent_id) if str(t["id"]) not in chain]
            )
            if not teammates:
                tool_specs = [t for t in tool_specs if t.name != DELEGATE_TOOL_NAME]
        loop_ctrl = AgenticLoopController(limits, (t.name for t in tool_specs))

        # ── Agent Core: Chat History ────────────────────────────────────
        try:
            max_output = int(params.get("max_tokens", 1024))
        except (TypeError, ValueError):
            max_output = 1024
        context_cfg = intel.context.model_copy(
            update={"max_output_tokens": max(intel.context.max_output_tokens, max_output)}
        )
        saved_summary = ""
        history_rows: list[sqlite3.Row] = []
        if conversation_id is not None and context_cfg.history_budget > 0:
            saved_summary, history_rows = self._conversations.load_history(conversation_id)

        # ── Agent Core: Memory Retrieval ────────────────────────────────
        memory_refs: list[str] = []
        saved_memory_refs: list[str] = []
        memory_block = ""
        if (
            self._agent_core is not None
            and intel.memory.enabled
            and intel.memory.retrieval_limit > 0
        ):
            self._emit_stage(
                run_id=run_id,
                agent_id=agent_id,
                stage="retrieving_memory",
                message="Retrieving relevant agent memory…",
            )
            retrieved = await self._agent_core.recall_memories(
                agent_id=agent_id,
                query=input_text,
                memory_types=intel.memory.types,
                limit=intel.memory.retrieval_limit,
                importance_threshold=intel.memory.importance_threshold,
                include_pinned=True,
                exclude_run_ids={str(r["run_id"]) for r in history_rows},
            )
            memory_refs = [m.id for m in retrieved]
            memory_block = wrap_untrusted_memories(retrieved)

        # ── Agent Core: Planning ────────────────────────────────────────
        plan: list[PlanStepSchema] = []
        if intel.planning.enabled:
            plan = self._planner.build_initial_plan(
                task=input_text,
                config=intel.planning,
                has_tools=bool(tool_specs),
            )
            if plan:
                self._emit_stage(
                    run_id=run_id,
                    agent_id=agent_id,
                    stage="planning",
                    message=f"Prepared {len(plan)}-step task plan.",
                )

        # ── Agent Core: Context Window & Token Budgeting ────────────────
        self._emit_stage(
            run_id=run_id,
            agent_id=agent_id,
            stage="building_context",
            message="Building token-budgeted prompt context…",
        )
        prior_history = history_from_rows(
            history_rows, exclude_run_id=run_id, include_tools=bool(tool_specs)
        )
        system_prompt = str(agent_row["system_prompt"]).strip()
        if self._skills is not None and any(t.name == SKILL_TOOL_NAME for t in tool_specs):
            system_prompt = f"{system_prompt}\n\n{self._skills.prompt_block(agent_id)}".strip()
        if teammates:
            system_prompt = (
                f"{system_prompt}\n\n[Teammates]\nUse {DELEGATE_TOOL_NAME} to give one of these "
                "agents a task. They cannot see this conversation, so include all they need.\n"
            ) + "\n".join(f"- {t['slug']}: {str(t['description'])[:200]}" for t in teammates)
            system_prompt = system_prompt.strip()
        if plan:
            steps = "\n".join(f"{i}. {step.title}" for i, step in enumerate(plan, 1))
            system_prompt = (
                f"{system_prompt}\n\n[Plan]\nWork through these steps in order:\n{steps}".strip()
            )
        built_ctx = self._token_budget.build(
            config=context_cfg,
            system_prompt=system_prompt,
            memory_block=memory_block,
            history=prior_history,
            current_user=input_text,
            tools=tool_specs,
            saved_summary=saved_summary,
        )
        messages: list[ChatMessage] = built_ctx.messages
        context_metrics_dict = built_ctx.metrics.to_dict()
        context_summary = built_ctx.summary
        if built_ctx.metrics.compactions > 0:
            self._emit_stage(
                run_id=run_id,
                agent_id=agent_id,
                stage="context_compaction",
                message=(
                    f"Compacted context ({built_ctx.metrics.compactions} step(s), "
                    f"est. {built_ctx.metrics.estimated_input_tokens} tokens)."
                ),
            )
        plan = self._planner.mark_phase(plan, "context_ready")
        if self._agent_core is not None:
            self._agent_core.save_execution_state(
                run_id=run_id,
                agent_id=agent_id,
                current_phase="executing",
                current_task=input_text,
                plan=plan,
                memory_refs=memory_refs,
                saved_memory_refs=saved_memory_refs,
                context_summary=context_summary,
                context_metrics=context_metrics_dict,
                iteration_count=0,
                tool_call_count=0,
                retry_count=0,
                no_progress_count=0,
                resumable=False,
                last_successful_op="context_ready",
            )

        parts: list[str] = []
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        total_tokens: int | None = None
        first_token_seen = False
        last_cancel_check = time.monotonic()
        tool_calls_made = 0
        tool_step_limit_hit = False
        completion_reason = "completed"
        seen_call_counts: dict[str, int] = {}
        consecutive_tool_errors: dict[str, int] = {}
        last_tool_error: dict[str, str] = {}
        disabled_tools_for_run: set[str] = set()
        read_only_tools = self._read_only_tool_names()
        tool_risks = self._tool_risks()
        run_tokens = 0

        def _must_ask(tool_name: str) -> bool:
            return self._approvals is not None and needs_approval(
                limits.ask_before, tool_risks.get(tool_name, "high")
            )

        async def _ask_person(tc: ToolCallRequest) -> str:
            """Ask, with the run's clock stopped: a slow answer must not end the run."""
            assert self._approvals is not None
            self._emit_stage(
                run_id=run_id,
                agent_id=agent_id,
                stage="waiting_approval",
                message=f"Waiting for your OK to use '{tc.name}'.",
                extra={"tool_name": tc.name},
            )
            clock = asyncio.get_running_loop()
            left = (deadline.when() or 0.0) - clock.time()
            deadline.reschedule(None)
            try:
                return await self._approvals.ask(
                    agent_id=agent_id,
                    agent_name=str(agent_row["name"]),
                    run_id=run_id,
                    tool_name=tc.name,
                    risk_level=tool_risks.get(tc.name, "high"),
                    arguments=tc.arguments,
                )
            finally:
                deadline.reschedule(clock.time() + left)

        self._emit_stage(
            run_id=run_id,
            agent_id=agent_id,
            stage="connecting_provider",
            message=(
                f"Connecting to configured model provider ({len(tool_specs)} tool(s) available)…"
                if tool_specs
                else "Connecting to configured model provider…"
            ),
            extra={"model": model},
        )

        input_limit = input_token_limit(context_cfg, tool_specs)

        def _fit_context() -> None:
            """Keep the growing prompt inside the window and report its real size."""
            cut = fit_tool_results(messages, input_limit)
            used = sum(estimate_message_tokens(m) for m in messages)
            total = used + context_metrics_dict["tool_tokens"]
            context_metrics_dict["estimated_input_tokens"] = max(
                total, context_metrics_dict["estimated_input_tokens"]
            )
            context_metrics_dict["available_budget"] = max(0, input_limit - used)
            context_metrics_dict["overflow_warning"] |= used > input_limit
            if not cut:
                return
            context_metrics_dict["compactions"] += cut
            note = "Shortened tool results to fit the context window."
            if note not in context_metrics_dict["notes"]:
                context_metrics_dict["notes"].append(note)
            self._emit_stage(
                run_id=run_id, agent_id=agent_id, stage="context_compaction", message=note
            )

        async def _consume_stream() -> bool:
            nonlocal prompt_tokens, completion_tokens, total_tokens, first_token_seen
            nonlocal tool_calls_made, tool_step_limit_hit, plan, completion_reason
            nonlocal last_cancel_check, run_tokens
            output_tokens = int(params.get("max_tokens", 1024))
            empty_retry_used = False
            final_notice_sent = False
            # One round more than the limit, reached only by the retry of an empty answer.
            for _step in range(max_rounds + 2):
                self._check_token_limits(agent_id, limits, run_tokens)
                loop_ctrl.iteration_count = _step + 1
                force_final, force_reason = loop_ctrl.should_force_finalize()
                is_final_pass = _step >= max_rounds or force_final
                if is_final_pass and tool_specs and not final_notice_sent:
                    final_notice_sent = True
                    tool_step_limit_hit = True
                    completion_reason = force_reason or "tool_budget_reached"
                    why = (
                        "The last tool results brought nothing new."
                        if force_reason == "no_progress_detected"
                        else f"This run's tool limit is reached ({tool_calls_made} calls)."
                    )
                    messages.append(
                        ChatMessage(
                            role="system",
                            content=(
                                f"{why} Do not request any more tools. Summarize what you "
                                "verified from the collected tool outputs and clearly state "
                                "any gaps or unavailable tools."
                            ),
                        )
                    )
                    self._emit_stage(
                        run_id=run_id,
                        agent_id=agent_id,
                        stage="processing_results",
                        message=f"{why} Summarizing collected results…",
                    )
                _fit_context()
                step_text_parts: list[str] = []
                step_tool_calls: list[ToolCallRequest] = []
                step_prompt_tokens: int | None = None
                step_completion_tokens: int | None = None
                step_total_tokens: int | None = None
                async for chunk in self._provider_service.stream_with_provider(
                    provider_id=provider_id,
                    model=model,
                    messages=messages,
                    temperature=float(params.get("temperature", 0.2)),
                    max_tokens=output_tokens,
                    timeout_sec=timeout_sec,
                    tools=None if is_final_pass else (tool_specs or None),
                    max_retries=limits.max_retries,
                ):
                    now = time.monotonic()
                    if now - last_cancel_check >= _CANCEL_POLL_INTERVAL_SEC:
                        last_cancel_check = now
                        if self._runs.is_cancel_requested(run_id):
                            return False

                    if chunk.type == "text_delta" and chunk.delta:
                        if not first_token_seen:
                            first_token_seen = True
                            self._emit_stage(
                                run_id=run_id,
                                agent_id=agent_id,
                                stage="generating_response",
                                message="Generating response…",
                            )
                        step_text_parts.append(chunk.delta)
                        parts.append(chunk.delta)
                        self._emit_run_event(
                            "run.token",
                            run_id=run_id,
                            agent_id=agent_id,
                            payload={"delta": chunk.delta},
                        )
                    elif chunk.type == "tool_call" and chunk.tool_call is not None:
                        step_tool_calls.append(chunk.tool_call)
                    elif chunk.type == "usage" and chunk.usage:
                        # Providers like Gemini emit cumulative usageMetadata on every SSE chunk;
                        # keep the latest snapshot per step and sum only across distinct steps.
                        if chunk.usage.prompt_tokens is not None:
                            step_prompt_tokens = chunk.usage.prompt_tokens
                        if chunk.usage.completion_tokens is not None:
                            step_completion_tokens = chunk.usage.completion_tokens
                        if chunk.usage.total_tokens is not None:
                            step_total_tokens = chunk.usage.total_tokens
                        self._emit_run_event(
                            "run.usage",
                            run_id=run_id,
                            agent_id=agent_id,
                            payload={
                                "prompt_tokens": (prompt_tokens or 0) + (step_prompt_tokens or 0)
                                if (prompt_tokens is not None or step_prompt_tokens is not None)
                                else None,
                                "completion_tokens": (completion_tokens or 0)
                                + (step_completion_tokens or 0)
                                if (
                                    completion_tokens is not None
                                    or step_completion_tokens is not None
                                )
                                else None,
                                "total_tokens": (total_tokens or 0) + (step_total_tokens or 0)
                                if (total_tokens is not None or step_total_tokens is not None)
                                else None,
                            },
                        )
                    elif chunk.type == "error":
                        raise AppError(
                            chunk.error_code or "PROVIDER_ERROR",
                            chunk.error_message or "Provider stream error.",
                            status_code=502,
                        )

                if step_prompt_tokens is not None:
                    prompt_tokens = (prompt_tokens or 0) + step_prompt_tokens
                if step_completion_tokens is not None:
                    completion_tokens = (completion_tokens or 0) + step_completion_tokens
                if step_total_tokens is not None:
                    total_tokens = (total_tokens or 0) + step_total_tokens
                # Providers that report no usage are counted by the length of the text.
                run_tokens += (
                    step_total_tokens
                    or (step_prompt_tokens or 0) + (step_completion_tokens or 0)
                    or sum(estimate_message_tokens(m) for m in messages)
                    + estimate_tokens("".join(step_text_parts))
                )
                self._live_tokens[run_id] = (agent_id, run_tokens)

                if not step_tool_calls or self._tool_executor is None or is_final_pass:
                    step_empty = not "".join(step_text_parts).strip()
                    no_answer = step_empty and (is_final_pass or not "".join(parts).strip())
                    if no_answer and not empty_retry_used:
                        # Reasoning models can spend the whole output limit before the first
                        # visible word. Ask once more, with the room that the window allows.
                        empty_retry_used = True
                        room = (
                            context_cfg.context_window
                            - context_cfg.safety_margin
                            - int(context_metrics_dict["tool_tokens"])
                            - sum(estimate_message_tokens(m) for m in messages)
                        )
                        output_tokens = max(
                            output_tokens, min(max(output_tokens * 4, _MIN_RETRY_TOKENS), room)
                        )
                        messages.append(
                            ChatMessage(
                                role="system",
                                content=(
                                    "Your last reply had no visible text. Think briefly, then "
                                    "write the answer to the user's latest message."
                                ),
                            )
                        )
                        self._emit_stage(
                            run_id=run_id,
                            agent_id=agent_id,
                            stage="processing_results",
                            message=(
                                "The model returned no visible answer. Trying once more with "
                                f"up to {output_tokens} output tokens…"
                            ),
                        )
                        continue
                    if no_answer and not is_final_pass:
                        raise AppError(
                            "EMPTY_RESPONSE",
                            "The model returned no visible answer, also after a retry with up to "
                            f"{output_tokens} output tokens. Raise the agent's max tokens or "
                            "choose another model.",
                            status_code=502,
                        )
                    if no_answer:
                        raise AppError(
                            "TOOL_STEP_LIMIT",
                            f"The agent reached its tool limit ({tool_calls_made} calls in "
                            f"{_step} rounds) without writing an answer.",
                            status_code=502,
                        )
                    return True

                messages.append(
                    ChatMessage(
                        role="assistant",
                        content="".join(step_text_parts),
                        tool_calls=step_tool_calls,
                    )
                )
                parallel_results: dict[str, Any] = {}
                if (
                    limits.parallel_tools
                    and len(step_tool_calls) > 1
                    and tool_calls_made + len(step_tool_calls) <= limits.max_tool_calls
                    and all(
                        tc.name in read_only_tools
                        and not _must_ask(tc.name)
                        and tc.name not in disabled_tools_for_run
                        and seen_call_counts.get(
                            f"{tc.name}:{json.dumps(tc.arguments, sort_keys=True, default=str)}",
                            0,
                        )
                        < limits.max_repeated_calls
                        for tc in step_tool_calls
                    )
                ):
                    for tc in step_tool_calls:
                        self._emit_stage(
                            run_id=run_id,
                            agent_id=agent_id,
                            stage="tool_running",
                            message=f"Executing tool '{tc.name}' in parallel…",
                            extra={"tool_name": tc.name},
                        )
                    gathered = await asyncio.gather(
                        *(
                            self._tool_executor.execute(
                                agent_id=agent_id,
                                tool_name=tc.name,
                                arguments=tc.arguments,
                                actor_type="system",
                                actor_id=agent_id,
                                run_id=run_id,
                                principal=self._run_principals.get(run_id),
                            )
                            for tc in step_tool_calls
                        ),
                        return_exceptions=True,
                    )
                    parallel_results = {
                        tc.id: res for tc, res in zip(step_tool_calls, gathered, strict=True)
                    }

                for tc in step_tool_calls:
                    if self._runs.is_cancel_requested(run_id):
                        return False

                    sig_key = f"{tc.name}:{json.dumps(tc.arguments, sort_keys=True, default=str)}"
                    prior_count = seen_call_counts.get(sig_key, 0)
                    seen_call_counts[sig_key] = prior_count + 1

                    # Every call gets a result, also when a limit or safeguard skips it:
                    # providers reject a request with unanswered tool calls.
                    skipped: tuple[str, str, str] | None = None
                    if tc.id in parallel_results:
                        pass
                    elif tool_calls_made >= limits.max_tool_calls:
                        skipped = (
                            "TOOL_CALL_LIMIT",
                            f"Not run: the limit of {limits.max_tool_calls} tool calls for this "
                            "run is used up. Answer with the results you have.",
                            f"Skipped '{tc.name}': the tool call limit is reached.",
                        )
                    elif tc.name in disabled_tools_for_run:
                        skipped = (
                            "TOOL_CIRCUIT_OPEN",
                            f"Tool '{tc.name}' was skipped after repeated failures "
                            f"({last_tool_error.get(tc.name, 'unavailable')}). "
                            "Use another tool or summarize findings.",
                            f"Skipped '{tc.name}' after repeated failures.",
                        )
                    elif prior_count >= limits.max_repeated_calls:
                        skipped = (
                            "TOOL_LOOP_DETECTED",
                            f"Duplicate call to '{tc.name}' blocked to prevent a loop. "
                            "Try different arguments, another tool, or conclude now.",
                            f"Blocked duplicate call to '{tc.name}'.",
                        )
                    elif _must_ask(tc.name):
                        answer = await _ask_person(tc)
                        if answer != "approved":
                            who = "The user said no" if answer == "denied" else "Nobody answered"
                            skipped = (
                                "TOOL_NOT_APPROVED",
                                f"Not run: {who.lower()}. Do not try this action again. Continue "
                                "without it, or tell the user what you would need.",
                                f"{who}: '{tc.name}' was not used.",
                            )
                    if skipped is not None:
                        code, reason, notice = skipped
                        tool_payload_text = json.dumps({"error": code, "message": reason})
                        tool_status = "skipped"
                        tool_duration = 0
                        self._emit_stage(
                            run_id=run_id,
                            agent_id=agent_id,
                            stage="tool_skipped",
                            message=notice,
                            extra={"tool_name": tc.name},
                        )
                    else:
                        tool_calls_made += 1
                        if tc.id not in parallel_results:
                            self._emit_stage(
                                run_id=run_id,
                                agent_id=agent_id,
                                stage="tool_running",
                                message=f"Executing tool '{tc.name}'…",
                                extra={"tool_name": tc.name},
                            )
                        try:
                            if tc.id in parallel_results:
                                raw_res = parallel_results[tc.id]
                                if isinstance(raw_res, BaseException):
                                    raise raw_res
                                tool_res = raw_res
                            else:
                                tool_res = await self._tool_executor.execute(
                                    agent_id=agent_id,
                                    tool_name=tc.name,
                                    arguments=tc.arguments,
                                    actor_type="system",
                                    actor_id=agent_id,
                                    run_id=run_id,
                                    principal=self._run_principals.get(run_id),
                                )
                            tool_payload_text = (
                                tool_res.output
                                if tool_res.status == "ok"
                                else json.dumps(
                                    {
                                        "error": tool_res.error_code or "TOOL_ERROR",
                                        "message": tool_res.error_message
                                        or "Tool execution failed.",
                                    }
                                )
                            )
                            tool_status = tool_res.status
                            tool_duration = tool_res.duration_ms
                            if tool_status == "ok":
                                consecutive_tool_errors[tc.name] = 0
                                loop_ctrl.record_tool_outcome(
                                    tc.name, ok=True, output=tool_payload_text
                                )
                            else:
                                loop_ctrl.record_tool_outcome(
                                    tc.name,
                                    ok=False,
                                    output=tool_payload_text,
                                    error=tool_res.error_message or "tool error",
                                )
                                err_count = consecutive_tool_errors.get(tc.name, 0) + 1
                                consecutive_tool_errors[tc.name] = err_count
                                last_tool_error[tc.name] = (tool_res.error_message or "tool error")[
                                    :180
                                ]
                                if err_count >= limits.max_consecutive_failures:
                                    disabled_tools_for_run.add(tc.name)
                        except AppError as exc:
                            tool_payload_text = json.dumps(
                                {"error": exc.code, "message": redact_text(exc.message)}
                            )
                            tool_status = "error"
                            tool_duration = 0
                            loop_ctrl.record_tool_outcome(
                                tc.name, ok=False, output=tool_payload_text, error=exc.message
                            )
                            err_count = consecutive_tool_errors.get(tc.name, 0) + 1
                            consecutive_tool_errors[tc.name] = err_count
                            last_tool_error[tc.name] = redact_text(exc.message)[:180]
                            if err_count >= limits.max_consecutive_failures:
                                disabled_tools_for_run.add(tc.name)

                    self._runs.append_message(
                        agent_id=agent_id,
                        run_id=run_id,
                        role="tool",
                        content=tool_payload_text[:2000],
                        tool_name=tc.name,
                        tool_call_id=tc.id,
                        metadata={
                            "status": tool_status,
                            "duration_ms": tool_duration,
                            "arguments": redact_mapping(tc.arguments),
                        },
                    )
                    messages.append(
                        ChatMessage(
                            role="tool",
                            content=tool_payload_text,
                            tool_call_id=tc.id,
                            tool_name=tc.name,
                        )
                    )

                first_token_seen = False
                plan = self._planner.mark_phase(plan, "tool_done")
                if self._agent_core is not None:
                    self._agent_core.save_execution_state(
                        run_id=run_id,
                        agent_id=agent_id,
                        current_phase="evaluating_progress",
                        current_task=input_text,
                        plan=plan,
                        memory_refs=memory_refs,
                        saved_memory_refs=saved_memory_refs,
                        context_summary=context_summary,
                        context_metrics=context_metrics_dict,
                        iteration_count=loop_ctrl.iteration_count,
                        tool_call_count=tool_calls_made,
                        retry_count=loop_ctrl.retry_count,
                        no_progress_count=loop_ctrl.no_progress_count,
                        resumable=False,
                        last_successful_op="tool_batch_processed",
                    )
                self._emit_stage(
                    run_id=run_id,
                    agent_id=agent_id,
                    stage="processing_results",
                    message="Processing tool results…",
                )
            return True

        def _save_state(
            phase: str,
            *,
            reason: str | None = None,
            error_info: str | None = None,
            last_op: str | None = None,
            resumable: bool = False,
        ) -> None:
            if self._agent_core is None:
                return
            self._agent_core.save_execution_state(
                run_id=run_id,
                agent_id=agent_id,
                current_phase=phase,
                current_task=input_text,
                plan=plan,
                memory_refs=memory_refs,
                saved_memory_refs=saved_memory_refs,
                context_summary=context_summary,
                context_metrics=context_metrics_dict,
                iteration_count=loop_ctrl.iteration_count,
                tool_call_count=tool_calls_made,
                retry_count=loop_ctrl.retry_count,
                no_progress_count=loop_ctrl.no_progress_count,
                resumable=resumable,
                last_successful_op=last_op,
                completion_reason=reason,
                error_info=error_info,
            )

        try:
            async with asyncio.timeout(timeout_sec) as deadline:
                finished = await _consume_stream()
            if not finished:
                latency_ms = int((time.monotonic() - started) * 1000)
                partial = "".join(parts)
                _save_state("cancelled", reason="user_cancelled", last_op="cancelled")
                self._finalize_run(
                    run_id=run_id,
                    agent_id=agent_id,
                    status="cancelled",
                    event_type="run.cancelled",
                    output_text=partial or None,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    latency_ms=latency_ms,
                    message="Run cancelled.",
                    level="warning",
                    save_assistant_message=bool(partial),
                    message_metadata={"partial": True, "status": "cancelled"} if partial else None,
                )
                return
        except TimeoutError:
            latency_ms = int((time.monotonic() - started) * 1000)
            partial = "".join(parts)
            msg = f"Run exceeded timeout of {timeout_sec:.0f}s."
            plan = self._planner.mark_phase(plan, "failed")
            _save_state(
                "timed_out",
                reason="RUN_TIMEOUT",
                error_info=msg,
                resumable=tool_calls_made == 0,
            )
            self._finalize_run(
                run_id=run_id,
                agent_id=agent_id,
                status="timed_out",
                event_type="run.failed",
                output_text=partial or None,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
                message=msg,
                level="error",
                error_code="RUN_TIMEOUT",
                error_message=msg,
                save_assistant_message=bool(partial),
                message_metadata={"partial": True, "status": "timed_out"} if partial else None,
            )
            return
        except asyncio.CancelledError:
            latency_ms = int((time.monotonic() - started) * 1000)
            partial = "".join(parts)
            _save_state("cancelled", reason="cancelled", last_op="cancelled")
            self._finalize_run(
                run_id=run_id,
                agent_id=agent_id,
                status="cancelled",
                event_type="run.cancelled",
                output_text=partial or None,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
                message="Run cancelled.",
                level="warning",
                save_assistant_message=bool(partial),
                message_metadata={"partial": True, "status": "cancelled"} if partial else None,
            )
            return
        except Exception as raw_exc:
            if isinstance(raw_exc, AppError):
                exc = raw_exc
            else:
                logger.error("Run %s failed with %s.", run_id, type(raw_exc).__name__)
                exc = AppError("INTERNAL_ERROR", _INTERNAL_ERROR_MESSAGE, status_code=500)
            latency_ms = int((time.monotonic() - started) * 1000)
            partial = "".join(parts)
            plan = self._planner.mark_phase(plan, "failed")
            _save_state(
                "failed",
                reason=exc.code,
                error_info=exc.message,
                resumable=tool_calls_made == 0,
            )
            self._finalize_run(
                run_id=run_id,
                agent_id=agent_id,
                status="failed",
                event_type="run.failed",
                output_text=partial or None,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
                message=exc.message,
                level="error",
                error_code=exc.code,
                error_message=exc.message,
                save_assistant_message=bool(partial),
                message_metadata={"partial": True, "status": "failed"} if partial else None,
            )
            return

        output_text = "".join(parts)
        plan = self._planner.mark_phase(plan, "completed")
        if (
            self._agent_core is not None
            and intel.memory.enabled
            and intel.memory.auto_extract
            and "episodic" in intel.memory.types
            and output_text.strip()
        ):
            saved = self._agent_core.store_memory_internal(
                agent_id=agent_id,
                memory_type="episodic",
                content=f"Task: {input_text[:200]}\nOutcome: {output_text[:400]}",
                summary=f"Run completed: {input_text[:120]}",
                source_ref=f"run:{run_id}",
                importance=0.45,
                run_id=run_id,
                metadata={"tool_calls": tool_calls_made, "model": model},
                reject_secrets=True,
            )
            if saved is not None:
                saved_memory_refs.append(saved.id)
        _save_state("completed", reason=completion_reason, last_op="completed")
        self._emit_stage(
            run_id=run_id,
            agent_id=agent_id,
            stage="saving",
            message="Saving conversation…",
        )
        latency_ms = int((time.monotonic() - started) * 1000)
        is_empty = not bool(output_text.strip())
        self._finalize_run(
            run_id=run_id,
            agent_id=agent_id,
            status="completed",
            event_type="run.completed",
            output_text=output_text,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
            message=(
                "Completed with an empty response from the provider."
                if is_empty
                else f"Completed in {latency_ms} ms."
            ),
            save_assistant_message=True,
            message_metadata={
                "empty_response": is_empty,
                "status": "completed",
                "tool_calls_made": tool_calls_made,
                "tool_step_limit_reached": tool_step_limit_hit,
                "max_tool_steps": max_rounds,
                "completion_reason": completion_reason,
                "memory_refs": memory_refs,
                "saved_memory_refs": saved_memory_refs,
                "context_metrics": context_metrics_dict,
            },
        )
        # The reply is already delivered, so summarizing older messages never delays it.
        if conversation_id is not None and context_cfg.history_budget > 0:
            await self._conversations.summarize_older_messages(
                conversation_id,
                agent_id=agent_id,
                provider_id=provider_id,
                model=model,
                config=context_cfg,
                input_limit=input_limit,
            )
