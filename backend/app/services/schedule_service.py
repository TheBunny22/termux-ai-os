"""Starts agents' scheduled tasks while the server is running."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta

from app.db.repositories.agents import AgentRepository
from app.db.repositories.schedules import ScheduleRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import UserRole
from app.domain.errors import AppError, conflict, not_found
from app.schemas.schedules import ScheduleRequest, ScheduleResponse
from app.security.rbac import require_role
from app.services.principal import Principal
from app.services.run_service import RunService

logger = logging.getLogger("app.services.schedule_service")

_CHECK_INTERVAL_SEC = 15.0
_MAX_PER_AGENT = 20


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def next_run(after: datetime, every_minutes: int | None, daily_at: str | None) -> datetime:
    """The first time strictly later than ``after`` (an aware datetime)."""
    if every_minutes is not None:
        return after + timedelta(minutes=every_minutes)
    assert daily_at is not None
    hour, minute = (int(part) for part in daily_at.split(":"))
    # Local wall-clock time, so a daily task keeps its hour when the clocks change.
    local = after.astimezone().replace(tzinfo=None)
    target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= local:
        target += timedelta(days=1)
    return target.astimezone()


class ScheduleService:
    def __init__(
        self,
        repo: ScheduleRepository,
        agent_repo: AgentRepository,
        system_repo: SystemRepository,
        runs: RunService,
    ) -> None:
        self._repo = repo
        self._agents = agent_repo
        self._system = system_repo
        self._runs = runs

    def list_schedules(self, principal: Principal, agent_id: str) -> list[ScheduleResponse]:
        require_role(principal.role, UserRole.VIEWER)
        self._require_agent(agent_id)
        return [_from_row(row) for row in self._repo.list_for_agent(agent_id)]

    def create(
        self, principal: Principal, agent_id: str, payload: ScheduleRequest
    ) -> ScheduleResponse:
        require_role(principal.role, UserRole.OPERATOR)
        self._require_agent(agent_id)
        if len(self._repo.list_for_agent(agent_id)) >= _MAX_PER_AGENT:
            raise conflict(f"An agent can have up to {_MAX_PER_AGENT} schedules.")
        return self._save(principal, agent_id, str(uuid.uuid4()), payload, "schedule.created")

    def update(
        self, principal: Principal, agent_id: str, schedule_id: str, payload: ScheduleRequest
    ) -> ScheduleResponse:
        require_role(principal.role, UserRole.OPERATOR)
        if self._repo.get(agent_id, schedule_id) is None:
            raise not_found("Schedule not found.")
        return self._save(principal, agent_id, schedule_id, payload, "schedule.updated")

    def delete(self, principal: Principal, agent_id: str, schedule_id: str) -> None:
        require_role(principal.role, UserRole.OPERATOR)
        if not self._repo.delete(agent_id, schedule_id):
            raise not_found("Schedule not found.")
        self._audit(principal, "schedule.deleted", schedule_id, agent_id)

    def _save(
        self,
        principal: Principal,
        agent_id: str,
        schedule_id: str,
        payload: ScheduleRequest,
        action: str,
    ) -> ScheduleResponse:
        upcoming = next_run(datetime.now(UTC), payload.every_minutes, payload.daily_at)
        self._repo.save(
            schedule_id,
            agent_id=agent_id,
            name=payload.name.strip(),
            prompt=payload.prompt,
            every_minutes=payload.every_minutes,
            daily_at=payload.daily_at,
            enabled=payload.enabled,
            next_run_at=_iso(upcoming) if payload.enabled else None,
            created_by=principal.user_id,
        )
        self._audit(principal, action, schedule_id, agent_id)
        row = self._repo.get(agent_id, schedule_id)
        assert row is not None
        return _from_row(row)

    # ── Doing the work ──────────────────────────────────────────────────
    async def run_forever(self) -> None:
        while True:
            try:
                self.start_due()
            except Exception as exc:
                logger.warning("Schedule check failed: %s.", type(exc).__name__)
            await asyncio.sleep(_CHECK_INTERVAL_SEC)

    def start_due(self) -> int:
        """Start everything that is due. A time missed while the server was off is done once."""
        now = datetime.now(UTC)
        started = 0
        for row in self._repo.list_due(_iso(now)):
            schedule_id = str(row["id"])
            upcoming = next_run(now, row["every_minutes"], row["daily_at"])
            if not self._repo.claim(
                schedule_id, was_due_at=str(row["next_run_at"]), next_run_at=_iso(upcoming)
            ):
                continue
            try:
                run = self._runs.start_scheduled(
                    str(row["agent_id"]),
                    str(row["prompt"]),
                    schedule_name=str(row["name"]),
                    conversation_id=row["conversation_id"],
                    created_by=row["created_by"],
                )
            except Exception as exc:
                if isinstance(exc, AppError):
                    message = exc.message
                else:
                    logger.exception("Scheduled task %s could not start.", schedule_id)
                    message = "The task could not start because of an internal error."
                self._repo.set_result(schedule_id, error=message)
                self._system.append_log(
                    level="warning",
                    category="agent",
                    source="schedule.service",
                    message=f"Schedule '{row['name']}' did not run: {message}",
                    agent_id=str(row["agent_id"]),
                )
                continue
            self._repo.set_result(schedule_id, run_id=run.id, conversation_id=run.conversation_id)
            started += 1
        return started

    # ── Helpers ─────────────────────────────────────────────────────────
    def _require_agent(self, agent_id: str) -> None:
        if not self._agents.get_agent(agent_id):
            raise not_found("Agent not found.")

    def _audit(self, principal: Principal, action: str, schedule_id: str, agent_id: str) -> None:
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action=action,
            target_type="schedule",
            target_id=schedule_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
            metadata={"agent_id": agent_id},
        )


def _from_row(row: sqlite3.Row) -> ScheduleResponse:
    return ScheduleResponse.model_validate(dict(row))
