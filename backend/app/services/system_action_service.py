"""Changes the system agent proposes. Nothing happens until an administrator approves."""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.db.repositories.agents import AgentRepository
from app.db.repositories.system import SystemRepository
from app.db.repositories.system_actions import SystemActionRepository
from app.domain.errors import AppError, conflict, forbidden, not_found, validation_error
from app.events.bus import EventBus
from app.schemas.control import ControlActionResponse, ControlChange
from app.security.redaction import redact_value
from app.services.agent_access import can_use_system_agent
from app.services.principal import Principal
from app.services.system_targets import ONE_TIME, Fields, SystemTargets

logger = logging.getLogger("app.control")

_WAIT = timedelta(hours=24)
_MAX_PENDING = 10
_CANNOT_RETURN = ONE_TIME | {"plugin", "mcp_server", "skill"}
_CHANGED = "It was changed in the meantime, so nothing was done. Ask for a new proposal."


class _UntouchedError(AppError):
    """Stopped before anything was written."""

    def __init__(self, message: str) -> None:
        super().__init__("CONFLICT", message, status_code=409)


def _matches(expected: Fields | None, current: Fields | None) -> bool:
    if expected is None or current is None:
        return expected is current
    # Stored values have keys removed, so compare without them.
    return all(redact_value(current.get(k)) == v for k, v in expected.items())


def _to_response(row: sqlite3.Row) -> ControlActionResponse:
    before = json.loads(str(row["before_json"]))
    after = json.loads(str(row["after_json"]))
    created = datetime.fromisoformat(str(row["created_at"]))
    return ControlActionResponse(
        id=str(row["id"]),
        tool_name=str(row["tool_name"]),
        target_type=str(row["target_type"]),
        target_id=str(row["target_id"]),
        title=str(row["title"]),
        notes=json.loads(str(row["notes_json"])),
        changes=[
            ControlChange(field=k, before=(before or {}).get(k), after=(after or {}).get(k))
            for k in (after if after is not None else before or {})
        ],
        status=row["status"],
        undoable=bool(row["undoable"]) and row["status"] == "applied",
        error=str(row["error"]) if row["error"] else None,
        created_at=str(row["created_at"]),
        decided_at=str(row["decided_at"]) if row["decided_at"] else None,
        expires_at=(created + _WAIT).isoformat() if row["status"] == "pending" else None,
    )


class SystemActionService:
    def __init__(
        self,
        repo: SystemActionRepository,
        targets: SystemTargets,
        agent_repo: AgentRepository,
        system_repo: SystemRepository,
        event_bus: EventBus,
    ) -> None:
        self._repo = repo
        self._targets = targets
        self._agents = agent_repo
        self._system = system_repo
        self._bus = event_bus
        self._working: set[str] = set()

    # ── The agent proposes ──────────────────────────────────────────────
    def propose(
        self,
        person: Principal,
        *,
        tool_name: str,
        kind: str,
        target_id: str,
        title: str,
        changes: Fields | None,
        run_id: str | None = None,
    ) -> ControlActionResponse:
        """Check and store a change. ``changes=None`` proposes to remove the target."""
        self._require_access(person)
        if redact_value([title, changes]) != [title, changes]:
            raise validation_error(
                "This contains something that looks like a key or password. Leave it out: keys "
                "belong on the Providers, Settings, or MCP page."
            )
        current = self._targets.read(person, kind, target_id)
        after = changes
        before = current
        if changes is not None:
            after = self._targets.check(person, kind, current, changes)
            if current is not None and kind not in ONE_TIME:
                after = {k: v for k, v in after.items() if current[k] != v}
                before = {k: current[k] for k in after}
                if not after:
                    raise conflict("Nothing to change: it is already set up like this.")
        elif current is None:
            raise not_found("This does not exist.")
        safe_before = redact_value(before)
        action_id = str(uuid.uuid4())
        self._expire()
        stored = self._repo.add(
            action_id=action_id,
            run_id=run_id,
            requested_by=person.user_id,
            tool_name=tool_name,
            target_type=kind,
            target_id=target_id,
            title=title,
            notes=self._targets.notes(person, kind, before, after),
            before=safe_before if isinstance(safe_before, dict) else None,
            after=after,
            # A removed key cannot be put back, and an agent cannot go back to "no provider".
            undoable=kind not in _CANNOT_RETURN
            and safe_before == before
            and None not in (before or {}).values(),
            max_pending=_MAX_PENDING,
        )
        if not stored:
            raise conflict(
                f"{_MAX_PENDING} proposals are already waiting. The administrator must answer "
                "some first."
            )
        self._audit(person, "control.proposed", self._require(action_id), "success")
        return self._changed(action_id)

    # ── The administrator decides ───────────────────────────────────────
    def list_actions(self, person: Principal, limit: int = 30) -> list[ControlActionResponse]:
        self._require_access(person)
        self._expire()
        for row in self._repo.list_unfinished():
            if str(row["id"]) not in self._working:
                self._settle(person, row, "The app stopped in the middle of this.")
        return [_to_response(r) for r in self._repo.list_recent(max(1, min(100, limit)))]

    async def decide(
        self, person: Principal, action_id: str, approve: bool
    ) -> ControlActionResponse:
        self._require_access(person)
        self._expire()
        row = self._require(action_id)
        new = "applying" if approve else "refused"
        self._begin(action_id)
        try:
            if not self._repo.move(action_id, "pending", new, decided_by=person.user_id):
                raise conflict("This was already answered, replaced, or has expired.")
            if not approve:
                self._audit(person, "control.refused", row, "denied")
                return self._changed(action_id)
            await self._apply(person, row)
        finally:
            self._working.discard(action_id)
        return self._changed(action_id)

    async def _apply(self, person: Principal, row: sqlite3.Row) -> None:
        action_id, kind = str(row["id"]), str(row["target_type"])
        target_id = str(row["target_id"])
        after = json.loads(str(row["after_json"]))
        try:
            current = self._targets.read(person, kind, target_id)
            if not _matches(json.loads(str(row["before_json"])), current):
                raise _UntouchedError(_CHANGED)
            target_id, result = await self._targets.write(person, kind, target_id, after)
            if after is not None and kind not in ONE_TIME:
                saved = self._targets.read(person, kind, target_id) or {}
                after = {k: saved.get(k) for k in after}
            self._repo.move(
                action_id,
                "applying",
                "applied",
                target_id=target_id,
                after=None if after is None else after | result,
            )
        except Exception as exc:
            # These two are checked completely before they write anything.
            untouched = isinstance(exc, _UntouchedError) or (
                isinstance(exc, AppError) and kind in ("test", "memory")
            )
            self._settle(person, self._require(action_id), self._reason(exc), untouched)
        done = self._require(action_id)
        outcome = "success" if done["status"] == "applied" else "failure"
        self._audit(person, "control.applied", done, outcome)

    async def undo(self, person: Principal, action_id: str) -> ControlActionResponse:
        self._require_access(person)
        row = self._require(action_id)
        if not bool(row["undoable"]):
            raise conflict("This cannot be undone here.")
        kind, target_id = str(row["target_type"]), str(row["target_id"])
        before = json.loads(str(row["before_json"]))
        self._begin(action_id)
        try:
            if not self._repo.move(action_id, "applied", "undoing"):
                raise conflict("Only a change that is in place can be undone.")
            try:
                current = self._targets.read(person, kind, target_id)
                if not _matches(json.loads(str(row["after_json"])), current):
                    raise _UntouchedError(
                        "It was changed again since then, so undo would lose that."
                    )
                target_id, _ = await self._targets.write(person, kind, target_id, before)
                self._repo.move(action_id, "undoing", "undone", target_id=target_id)
            except Exception as exc:
                untouched = isinstance(exc, _UntouchedError)
                self._settle(person, self._require(action_id), self._reason(exc), untouched)
        finally:
            self._working.discard(action_id)
        done = self._require(action_id)
        outcome = "success" if done["status"] == "undone" else "failure"
        self._audit(person, "control.undone", done, outcome)
        return self._changed(action_id)

    # ── Helpers ─────────────────────────────────────────────────────────
    def _begin(self, action_id: str) -> None:
        # Before the claim: a list call in between must not take this for an interrupted change.
        if action_id in self._working:
            raise conflict("This is being worked on right now.")
        self._working.add(action_id)

    def _settle(
        self, person: Principal, row: sqlite3.Row, reason: str, untouched: bool = False
    ) -> None:
        """After an error or a restart: look at what is there. Never try the change again."""
        status, kind = str(row["status"]), str(row["target_type"])
        target_id = str(row["target_id"])
        nothing_done = "failed" if status == "applying" else "applied"
        new = "unknown"
        if untouched:
            new = nothing_done
        elif kind not in ONE_TIME and not target_id.endswith("/"):  # a new memory has no ID yet
            current = self._targets.read(person, kind, target_id)
            if _matches(json.loads(str(row["after_json"])), current):
                new = "applied"
            elif _matches(json.loads(str(row["before_json"])), current):
                new = "failed" if status == "applying" else "undone"
        self._repo.move(str(row["id"]), status, new, error=reason)

    @staticmethod
    def _reason(exc: Exception) -> str:
        if isinstance(exc, AppError):
            return str(redact_value(exc.message))[:300]
        logger.error("A Control Center change failed: %s.", type(exc).__name__)
        return "Something went wrong while changing this. The logs may say more."

    def _expire(self) -> None:
        limit = datetime.now(UTC) - _WAIT
        self._repo.expire(limit.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z")

    def _require(self, action_id: str) -> sqlite3.Row:
        row = self._repo.get(action_id)
        if row is None:
            raise not_found("This proposal does not exist.")
        return row

    def _changed(self, action_id: str) -> ControlActionResponse:
        agent = self._agents.get_system_agent()
        if agent is not None:
            # Only a signal, on a channel that only administrators can watch.
            agent_id = str(agent["id"])
            self._bus.publish(
                event_type="control.actions_changed",
                channel=f"agent:{agent_id}",
                payload={"agent_id": agent_id},
            )
        return _to_response(self._require(action_id))

    def _audit(self, person: Principal, action: str, row: sqlite3.Row, outcome: str) -> None:
        metadata: dict[str, Any] = {
            "action_id": str(row["id"]),
            "tool": str(row["tool_name"]),
            "run_id": row["run_id"],
            "status": str(row["status"]),
        }
        self._system.append_audit(
            actor_type=person.audit_actor_type,
            actor_id=person.user_id,
            action=action,
            target_type=str(row["target_type"]),
            target_id=str(row["target_id"]),
            outcome=outcome,
            request_id=person.request_id,
            ip_address=person.ip_address,
            metadata=metadata,
        )

    @staticmethod
    def _require_access(person: Principal) -> None:
        if not can_use_system_agent(person):
            raise forbidden("Only a signed-in administrator can use the Control Center.")
