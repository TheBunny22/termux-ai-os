"""Streaming run execution service broadcasting real-time events over EventBus."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
import time
import uuid
from typing import Any

from app.db.repositories.agents import AgentRepository
from app.db.repositories.providers import ProviderRepository
from app.db.repositories.runs import RunRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import UserRole
from app.domain.errors import AppError, not_found
from app.events.bus import EventBus
from app.providers.base import ChatMessage
from app.schemas.runs import AgentMessageResponse, RunCreateRequest, RunResponse
from app.security.rbac import require_role
from app.services.principal import Principal
from app.services.provider_service import ProviderService


def _run_from_row(row: sqlite3.Row) -> RunResponse:
    return RunResponse(
        id=str(row["id"]),
        agent_id=str(row["agent_id"]),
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
        role=str(row["role"]),
        content=str(row["content"]),
        tool_name=str(row["tool_name"]) if row["tool_name"] else None,
        tool_call_id=str(row["tool_call_id"]) if row["tool_call_id"] else None,
        metadata=dict(json.loads(str(row["metadata_json"]))),
        created_at=str(row["created_at"]),
    )


class RunService:
    """Orchestrates persisted runs, streaming model output, cancellation, and WS events."""

    def __init__(
        self,
        runs_repo: RunRepository,
        agent_repo: AgentRepository,
        provider_repo: ProviderRepository,
        provider_service: ProviderService,
        system_repo: SystemRepository,
        event_bus: EventBus,
    ) -> None:
        self._runs = runs_repo
        self._agents = agent_repo
        self._providers = provider_repo
        self._provider_service = provider_service
        self._system = system_repo
        self._bus = event_bus
        self._active_tasks: dict[str, asyncio.Task[None]] = {}

    def _emit_run_event(
        self,
        event_type: str,
        *,
        run_id: str,
        agent_id: str,
        payload: dict[str, Any],
    ) -> None:
        full_payload = {"run_id": run_id, "agent_id": agent_id, **payload}
        self._bus.publish(event_type=event_type, channel=f"run:{run_id}", payload=full_payload)
        self._bus.publish(event_type=event_type, channel=f"agent:{agent_id}", payload=full_payload)

    def list_runs(self, principal: Principal, agent_id: str) -> list[RunResponse]:
        require_role(principal.role, UserRole.VIEWER)
        if not self._agents.get_agent(agent_id):
            raise not_found("Agent not found.")
        return [_run_from_row(r) for r in self._runs.list_runs(agent_id)]

    def get_run(self, principal: Principal, agent_id: str, run_id: str) -> RunResponse:
        require_role(principal.role, UserRole.VIEWER)
        row = self._runs.get_run(run_id)
        if not row or str(row["agent_id"]) != agent_id:
            raise not_found("Run not found.")
        return _run_from_row(row)

    def list_messages(self, principal: Principal, agent_id: str) -> list[AgentMessageResponse]:
        require_role(principal.role, UserRole.VIEWER)
        if not self._agents.get_agent(agent_id):
            raise not_found("Agent not found.")
        return [_msg_from_row(r) for r in self._runs.list_messages(agent_id)]

    def create_run(
        self,
        principal: Principal,
        agent_id: str,
        payload: RunCreateRequest,
    ) -> RunResponse:
        require_role(principal.role, UserRole.OPERATOR)
        agent_row = self._agents.get_agent(agent_id)
        if not agent_row:
            raise not_found("Agent not found.")

        max_concurrent = int(agent_row["max_concurrent_runs"])
        active = self._runs.count_active_runs_for_agent(agent_id)
        if active >= max_concurrent:
            raise AppError(
                "CAPACITY_EXCEEDED",
                f"Agent has reached the maximum concurrent runs cap of {max_concurrent}.",
                status_code=429,
            )

        provider_id = str(agent_row["provider_id"]) if agent_row["provider_id"] else None
        provider_row = self._providers.get_provider(provider_id) if provider_id else None
        provider_type = str(provider_row["provider_type"]) if provider_row else None
        model = str(agent_row["model"])

        run_id = str(uuid.uuid4())
        row = self._runs.create_run(
            run_id=run_id,
            agent_id=agent_id,
            initiated_by=principal.user_id,
            input_text=payload.input_text,
            provider_type=provider_type,
            model=model,
        )
        self._runs.append_message(
            agent_id=agent_id,
            run_id=run_id,
            role="user",
            content=payload.input_text,
        )
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="run.created",
            target_type="run",
            target_id=run_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )

        task = asyncio.create_task(self._execute_run(run_id, agent_id, payload.input_text))
        self._active_tasks[run_id] = task
        task.add_done_callback(lambda _t: self._active_tasks.pop(run_id, None))
        return _run_from_row(row)

    def cancel_run(self, principal: Principal, agent_id: str, run_id: str) -> RunResponse:
        require_role(principal.role, UserRole.OPERATOR)
        row = self._runs.get_run(run_id)
        if not row or str(row["agent_id"]) != agent_id:
            raise not_found("Run not found.")
        self._runs.request_cancel(run_id)
        return self.get_run(principal, agent_id, run_id)

    async def shutdown(self) -> None:
        tasks = list(self._active_tasks.values())
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _execute_run(self, run_id: str, agent_id: str, input_text: str) -> None:
        started = time.monotonic()
        self._runs.mark_running(run_id)
        agent_row = self._agents.get_agent(agent_id)
        if not agent_row:
            # No agent — mark failed immediately; nothing to strand.
            self._runs.complete_run(
                run_id,
                status="failed",
                output_text=None,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                latency_ms=0,
                error_code="AGENT_NOT_FOUND",
                error_message="Agent not found.",
            )
            self._emit_run_event(
                "run.failed",
                run_id=run_id,
                agent_id=agent_id,
                payload={"status": "failed", "error_code": "AGENT_NOT_FOUND"},
            )
            return

        model = str(agent_row["model"])
        provider_id = str(agent_row["provider_id"]) if agent_row["provider_id"] else None
        try:
            params = json.loads(str(agent_row["parameters_json"]))
        except (json.JSONDecodeError, TypeError):
            self._runs.complete_run(
                run_id,
                status="failed",
                output_text=None,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                latency_ms=0,
                error_code="INVALID_PARAMETERS",
                error_message="Agent parameters are not valid JSON.",
            )
            self._emit_run_event(
                "run.failed",
                run_id=run_id,
                agent_id=agent_id,
                payload={"status": "failed", "error_code": "INVALID_PARAMETERS"},
            )
            return

        self._emit_run_event(
            "run.started",
            run_id=run_id,
            agent_id=agent_id,
            payload={"status": "running", "model": model},
        )

        if not provider_id:
            latency_ms = int((time.monotonic() - started) * 1000)
            msg = "No provider is assigned to this agent. Edit agent configuration first."
            self._runs.complete_run(
                run_id,
                status="failed",
                output_text=None,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                latency_ms=latency_ms,
                error_code="PROVIDER_NOT_ASSIGNED",
                error_message=msg,
            )
            self._emit_run_event(
                "run.failed",
                run_id=run_id,
                agent_id=agent_id,
                payload={
                    "status": "failed",
                    "error_code": "PROVIDER_NOT_ASSIGNED",
                    "error_message": msg,
                    "latency_ms": latency_ms,
                },
            )
            return

        messages: list[ChatMessage] = []
        system_prompt = str(agent_row["system_prompt"]).strip()
        if system_prompt:
            messages.append(ChatMessage(role="system", content=system_prompt))
        messages.append(ChatMessage(role="user", content=input_text))

        parts: list[str] = []
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        total_tokens: int | None = None

        try:
            async for chunk in self._provider_service.stream_with_provider(
                provider_id=provider_id,
                model=model,
                messages=messages,
                temperature=float(params.get("temperature", 0.2)),
                max_tokens=int(params.get("max_tokens", 1024)),
            ):
                if self._runs.is_cancel_requested(run_id):
                    latency_ms = int((time.monotonic() - started) * 1000)
                    partial = "".join(parts)
                    self._runs.complete_run(
                        run_id,
                        status="cancelled",
                        output_text=partial,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        total_tokens=total_tokens,
                        latency_ms=latency_ms,
                    )
                    if partial:
                        self._runs.append_message(
                            agent_id=agent_id,
                            run_id=run_id,
                            role="assistant",
                            content=partial,
                        )
                    self._emit_run_event(
                        "run.cancelled",
                        run_id=run_id,
                        agent_id=agent_id,
                        payload={"status": "cancelled", "latency_ms": latency_ms},
                    )
                    return

                if chunk.type == "text_delta" and chunk.delta:
                    parts.append(chunk.delta)
                    self._emit_run_event(
                        "run.token",
                        run_id=run_id,
                        agent_id=agent_id,
                        payload={"delta": chunk.delta},
                    )
                elif chunk.type == "usage" and chunk.usage:
                    prompt_tokens = chunk.usage.prompt_tokens
                    completion_tokens = chunk.usage.completion_tokens
                    total_tokens = chunk.usage.total_tokens
                    self._emit_run_event(
                        "run.usage",
                        run_id=run_id,
                        agent_id=agent_id,
                        payload={
                            "prompt_tokens": prompt_tokens,
                            "completion_tokens": completion_tokens,
                            "total_tokens": total_tokens,
                        },
                    )
                elif chunk.type == "error":
                    raise AppError(
                        chunk.error_code or "PROVIDER_ERROR",
                        chunk.error_message or "Provider stream error.",
                        status_code=502,
                    )
        except asyncio.CancelledError:
            # Shutdown/cancellation: transition to ``cancelled`` rather than leaving
            # the row permanently in ``running``.
            latency_ms = int((time.monotonic() - started) * 1000)
            partial = "".join(parts)
            self._runs.complete_run(
                run_id,
                status="cancelled",
                output_text=partial or None,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
            )
            self._emit_run_event(
                "run.cancelled",
                run_id=run_id,
                agent_id=agent_id,
                payload={"status": "cancelled", "latency_ms": latency_ms},
            )
            return
        except AppError as exc:
            latency_ms = int((time.monotonic() - started) * 1000)
            self._runs.complete_run(
                run_id,
                status="failed",
                output_text="".join(parts) or None,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
                error_code=exc.code,
                error_message=exc.message,
            )
            self._emit_run_event(
                "run.failed",
                run_id=run_id,
                agent_id=agent_id,
                payload={
                    "status": "failed",
                    "error_code": exc.code,
                    "error_message": exc.message,
                    "latency_ms": latency_ms,
                },
            )
            return

        output_text = "".join(parts)
        latency_ms = int((time.monotonic() - started) * 1000)
        self._runs.complete_run(
            run_id,
            status="completed",
            output_text=output_text,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
        )
        self._runs.append_message(
            agent_id=agent_id,
            run_id=run_id,
            role="assistant",
            content=output_text,
        )
        self._emit_run_event(
            "run.completed",
            run_id=run_id,
            agent_id=agent_id,
            payload={
                "status": "completed",
                "output_text": output_text,
                "latency_ms": latency_ms,
                "total_tokens": total_tokens,
            },
        )
