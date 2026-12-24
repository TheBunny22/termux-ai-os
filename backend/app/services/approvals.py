"""Tool calls that wait for a person's answer."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from app.db.repositories.agents import AgentRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import ToolRiskLevel, UserRole
from app.domain.errors import not_found
from app.events.bus import EventBus
from app.schemas.runs import ApprovalResponse
from app.security.rbac import require_role
from app.security.redaction import redact_mapping
from app.services.agent_access import can_use_system_agent
from app.services.principal import Principal

APPROVAL_WAIT_SEC = 600.0
_RISK_ORDER = [ToolRiskLevel.LOW.value, ToolRiskLevel.MEDIUM.value, ToolRiskLevel.HIGH.value]

AskBefore = Literal["never", "high", "medium", "all"]
Answer = Literal["approved", "denied", "expired"]


def needs_approval(ask_before: AskBefore, risk_level: str) -> bool:
    if ask_before == "never":
        return False
    if ask_before == "all" or risk_level not in _RISK_ORDER:
        return True
    return _RISK_ORDER.index(risk_level) >= _RISK_ORDER.index(ask_before)


@dataclass
class _Pending:
    request: ApprovalResponse
    answer: asyncio.Future[bool]


class ApprovalService:
    """Kept in memory: a waiting run does not survive a restart, so neither does its question."""

    def __init__(
        self, system_repo: SystemRepository, event_bus: EventBus, agent_repo: AgentRepository
    ) -> None:
        self._system = system_repo
        self._agents = agent_repo
        self._bus = event_bus
        self._pending: dict[str, _Pending] = {}

    def _changed(self) -> None:
        # Only a signal. The details come from the authorized list endpoint.
        self._bus.publish(
            event_type="approvals.changed",
            channel="agents",
            payload={"pending": len(self._pending)},
        )

    async def ask(
        self,
        *,
        agent_id: str,
        agent_name: str,
        run_id: str,
        tool_name: str,
        risk_level: str,
        arguments: dict[str, Any],
    ) -> Answer:
        """Wait until a person answers. No answer in time counts as a no."""
        now = datetime.now(UTC)
        request = ApprovalResponse(
            id=str(uuid.uuid4()),
            agent_id=agent_id,
            agent_name=agent_name,
            run_id=run_id,
            tool_name=tool_name,
            risk_level=risk_level,
            arguments=redact_mapping(arguments),
            created_at=now.isoformat(),
            expires_at=(now + timedelta(seconds=APPROVAL_WAIT_SEC)).isoformat(),
        )
        answer: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._pending[request.id] = _Pending(request, answer)
        self._changed()
        try:
            return "approved" if await asyncio.wait_for(answer, APPROVAL_WAIT_SEC) else "denied"
        except TimeoutError:
            self._audit("system", None, request, "tool.approval_expired", "denied")
            return "expired"
        finally:
            self._pending.pop(request.id, None)
            self._changed()

    def list_pending(self, principal: Principal) -> list[ApprovalResponse]:
        require_role(principal.role, UserRole.VIEWER)
        return [p.request for p in self._pending.values() if self._visible(principal, p)]

    def _visible(self, principal: Principal, pending: _Pending) -> bool:
        return can_use_system_agent(principal) or not self._agents.is_system_channel(
            f"agent:{pending.request.agent_id}"
        )

    def decide(self, principal: Principal, approval_id: str, approve: bool) -> ApprovalResponse:
        require_role(principal.role, UserRole.OPERATOR)
        pending = self._pending.get(approval_id)
        if pending is None or pending.answer.done() or not self._visible(principal, pending):
            raise not_found("This request was already answered or has ended.")
        self._audit(
            principal.audit_actor_type,
            principal,
            pending.request,
            "tool.approved" if approve else "tool.refused",
            "success" if approve else "denied",
        )
        pending.answer.set_result(approve)
        return pending.request

    def _audit(
        self,
        actor_type: str,
        principal: Principal | None,
        request: ApprovalResponse,
        action: str,
        outcome: str,
    ) -> None:
        self._system.append_audit(
            actor_type=actor_type,
            actor_id=principal.user_id if principal else None,
            action=action,
            target_type="tool",
            target_id=request.tool_name,
            outcome=outcome,
            request_id=principal.request_id if principal else None,
            ip_address=principal.ip_address if principal else None,
            metadata={"agent_id": request.agent_id, "run_id": request.run_id},
        )
