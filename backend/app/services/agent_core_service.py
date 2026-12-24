"""Single source of business logic for Agent Core memory, config, profiles, and states."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from app.core.intelligence import (
    AgentIntelligenceConfig,
    AgentIntelligenceResponse,
    AgentIntelligenceUpdateRequest,
    ExecutionProfileCreateRequest,
    ExecutionProfileResponse,
    ExecutionStateResponse,
    MemoryCreateRequest,
    MemoryEntryResponse,
    MemorySearchRequest,
    MemorySummaryResponse,
    MemoryTypeName,
    MemoryUpdateRequest,
    PlanStepSchema,
)
from app.core.memory_manager import (
    PINNED_IMPORTANCE,
    blend_relevance,
    build_memory_digest,
    compute_expires_at,
    contains_potential_secret,
    normalize_memory_hash,
    rank_relevance,
    sanitize_memory_content,
    score_memory,
)
from app.db.repositories.agent_core import AgentCoreRepository
from app.db.repositories.agents import AgentRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import UserRole
from app.domain.errors import AppError, conflict, not_found
from app.security.rbac import require_role
from app.security.redaction import redact_mapping
from app.services.agent_access import require_agent
from app.services.memory_embedder import MemoryEmbedder
from app.services.principal import Principal


def _memory_from_row(row: sqlite3.Row, *, score: float | None = None) -> MemoryEntryResponse:
    return MemoryEntryResponse(
        id=str(row["id"]),
        agent_id=str(row["agent_id"]),
        run_id=str(row["run_id"]) if row["run_id"] else None,
        user_id=str(row["user_id"]) if row["user_id"] else None,
        memory_type=str(row["memory_type"]),
        content=str(row["content"]),
        summary=str(row["summary"]) if row["summary"] else None,
        source_ref=str(row["source_ref"]) if row["source_ref"] else None,
        metadata=dict(json.loads(str(row["metadata_json"]))),
        importance=float(row["importance"]),
        version=int(row["version"]),
        access_count=int(row["access_count"]),
        expires_at=str(row["expires_at"]) if row["expires_at"] else None,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        score=score,
    )


def _profile_from_row(row: sqlite3.Row) -> ExecutionProfileResponse:
    return ExecutionProfileResponse(
        id=str(row["id"]),
        name=str(row["name"]),
        description=str(row["description"]),
        is_builtin=bool(row["is_builtin"]),
        config=AgentIntelligenceConfig.model_validate(json.loads(str(row["config_json"]))),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _state_from_row(row: sqlite3.Row) -> ExecutionStateResponse:
    plan_raw = json.loads(str(row["plan_json"]))
    return ExecutionStateResponse(
        run_id=str(row["run_id"]),
        agent_id=str(row["agent_id"]),
        current_phase=str(row["current_phase"]),
        current_task=str(row["current_task"]),
        plan=[PlanStepSchema.model_validate(s) for s in plan_raw if isinstance(s, dict)],
        completed_steps=list(json.loads(str(row["completed_steps_json"]))),
        pending_steps=list(json.loads(str(row["pending_steps_json"]))),
        memory_refs=list(json.loads(str(row["memory_refs_json"]))),
        saved_memory_refs=list(json.loads(str(row["saved_memory_refs_json"]))),
        context_summary=str(row["context_summary"]) if row["context_summary"] else None,
        context_metrics=dict(json.loads(str(row["context_metrics_json"]))),
        iteration_count=int(row["iteration_count"]),
        tool_call_count=int(row["tool_call_count"]),
        retry_count=int(row["retry_count"]),
        no_progress_count=int(row["no_progress_count"]),
        resumable=bool(row["resumable"]),
        last_successful_op=str(row["last_successful_op"]) if row["last_successful_op"] else None,
        completion_reason=str(row["completion_reason"]) if row["completion_reason"] else None,
        error_info=str(row["error_info"]) if row["error_info"] else None,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


class AgentCoreService:
    """Manages execution profiles, intelligence configs, isolated agent memory, and run states."""

    def __init__(
        self,
        repo: AgentCoreRepository,
        agent_repo: AgentRepository,
        system_repo: SystemRepository,
        embedder: MemoryEmbedder | None = None,
    ) -> None:
        self._repo = repo
        self._embedder = embedder
        self._agents = agent_repo
        self._system = system_repo

    def _require_agent(self, principal: Principal, agent_id: str) -> None:
        require_agent(self._agents, principal, agent_id)

    # ── Execution Profiles ──────────────────────────────────────────────
    def list_profiles(self, principal: Principal) -> list[ExecutionProfileResponse]:
        require_role(principal.role, UserRole.VIEWER)
        return [_profile_from_row(r) for r in self._repo.list_profiles()]

    def create_profile(
        self, principal: Principal, payload: ExecutionProfileCreateRequest
    ) -> ExecutionProfileResponse:
        require_role(principal.role, UserRole.OPERATOR)
        pid = f"custom-{uuid.uuid4().hex[:8]}"
        try:
            row = self._repo.create_profile(
                profile_id=pid,
                name=payload.name.strip(),
                description=payload.description.strip(),
                config=payload.config.model_dump(),
            )
        except sqlite3.IntegrityError as exc:
            raise conflict("An execution profile with that name already exists.") from exc
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="agent_profile.created",
            target_type="execution_profile",
            target_id=pid,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return _profile_from_row(row)

    def delete_profile(self, principal: Principal, profile_id: str) -> None:
        require_role(principal.role, UserRole.ADMIN)
        if not self._repo.delete_profile(profile_id):
            raise not_found("Custom execution profile not found (built-ins cannot be deleted).")

    # ── Per-Agent Intelligence Config ───────────────────────────────────
    def get_effective_config(self, agent_id: str) -> AgentIntelligenceConfig:
        row = self._repo.get_intelligence_config(agent_id)
        config = (
            AgentIntelligenceConfig.model_validate(json.loads(str(row["config_json"])))
            if row
            else AgentIntelligenceConfig()
        )
        agent = self._agents.get_agent(agent_id)
        steps = json.loads(str(agent["parameters_json"])).get("max_tool_steps") if agent else None
        if steps:
            config.loop.max_iterations = min(config.loop.max_iterations, int(steps))
        return config

    def get_intelligence(self, principal: Principal, agent_id: str) -> AgentIntelligenceResponse:
        require_role(principal.role, UserRole.VIEWER)
        self._require_agent(principal, agent_id)
        row = self._repo.get_intelligence_config(agent_id)
        return AgentIntelligenceResponse(
            agent_id=agent_id,
            profile_id=str(row["profile_id"]) if row and row["profile_id"] else None,
            config=self.get_effective_config(agent_id),
            updated_at=str(row["updated_at"]) if row else None,
        )

    def update_intelligence(
        self,
        principal: Principal,
        agent_id: str,
        payload: AgentIntelligenceUpdateRequest,
    ) -> AgentIntelligenceResponse:
        require_role(principal.role, UserRole.OPERATOR)
        self._require_agent(principal, agent_id)

        resolved_config = payload.config
        if payload.profile_id:
            profile_row = self._repo.get_profile(payload.profile_id)
            if not profile_row:
                raise not_found("Referenced execution profile not found.")
            if resolved_config is None:
                resolved_config = AgentIntelligenceConfig.model_validate(
                    json.loads(str(profile_row["config_json"]))
                )
        if resolved_config is None:
            resolved_config = AgentIntelligenceConfig()

        row = self._repo.upsert_intelligence_config(
            agent_id=agent_id,
            profile_id=payload.profile_id,
            config=resolved_config.model_dump(),
        )
        self._agents.clear_step_limit(agent_id)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="agent_intelligence.updated",
            target_type="agent",
            target_id=agent_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return AgentIntelligenceResponse(
            agent_id=agent_id,
            profile_id=str(row["profile_id"]) if row["profile_id"] else None,
            config=AgentIntelligenceConfig.model_validate(json.loads(str(row["config_json"]))),
            updated_at=str(row["updated_at"]),
        )

    # ── Memory Operations ───────────────────────────────────────────────
    def store_memory_internal(
        self,
        *,
        agent_id: str,
        memory_type: MemoryTypeName,
        content: str,
        summary: str | None = None,
        source_ref: str | None = None,
        importance: float = 0.5,
        run_id: str | None = None,
        user_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        retention_days: int | None = None,
        reject_secrets: bool = False,
    ) -> MemoryEntryResponse | None:
        if reject_secrets and contains_potential_secret(content):
            return None
        cfg = self.get_effective_config(agent_id).memory
        sanitized = sanitize_memory_content(content)
        if not sanitized:
            return None
        safe_summary = sanitize_memory_content(summary) if summary else None
        safe_meta = redact_mapping(metadata or {})
        chash = normalize_memory_hash(sanitized)

        self._repo.prune_expired_memories(agent_id)
        dup = self._repo.find_memory_by_hash(
            agent_id=agent_id, memory_type=memory_type, content_hash=chash
        )
        if dup:
            updated = self._repo.update_memory(
                agent_id,
                str(dup["id"]),
                importance=max(float(dup["importance"]), importance),
                summary=safe_summary,
                metadata=safe_meta,
                bump_version=True,
            )
            assert updated is not None
            return _memory_from_row(updated)

        days = retention_days if retention_days is not None else cfg.retention_days
        row = self._repo.insert_memory(
            agent_id=agent_id,
            run_id=run_id,
            user_id=user_id,
            memory_type=memory_type,
            content=sanitized,
            summary=safe_summary,
            source_ref=source_ref,
            metadata=safe_meta,
            importance=importance,
            content_hash=chash,
            expires_at=compute_expires_at(days),
        )
        self._repo.enforce_max_entries(agent_id, cfg.max_entries)
        return _memory_from_row(row)

    def store_memory(
        self, principal: Principal, agent_id: str, payload: MemoryCreateRequest
    ) -> MemoryEntryResponse:
        require_role(principal.role, UserRole.OPERATOR)
        self._require_agent(principal, agent_id)
        entry = self.store_memory_internal(
            agent_id=agent_id,
            memory_type=payload.memory_type,
            content=payload.content,
            summary=payload.summary,
            source_ref=payload.source_ref,
            importance=payload.importance,
            run_id=payload.run_id,
            user_id=principal.user_id,
            metadata=dict(payload.metadata),
            retention_days=payload.retention_days,
            reject_secrets=False,
        )
        if entry is None:
            raise AppError("MEMORY_EMPTY", "Memory content is empty after sanitization.", 400)
        return entry

    def get_memory(
        self, principal: Principal, agent_id: str, memory_id: str
    ) -> MemoryEntryResponse | None:
        require_role(principal.role, UserRole.VIEWER)
        self._require_agent(principal, agent_id)
        row = self._repo.get_memory(agent_id, memory_id)
        return _memory_from_row(row) if row else None

    def list_memories(
        self,
        principal: Principal,
        agent_id: str,
        *,
        memory_type: str | None = None,
        limit: int = 100,
    ) -> list[MemoryEntryResponse]:
        require_role(principal.role, UserRole.VIEWER)
        self._require_agent(principal, agent_id)
        self._repo.prune_expired_memories(agent_id)
        types = [memory_type] if memory_type else None
        rows = self._repo.list_memories(agent_id, memory_types=types, limit=min(200, max(1, limit)))
        return [_memory_from_row(r) for r in rows]

    async def recall_memories(
        self,
        *,
        agent_id: str,
        query: str,
        memory_types: list[MemoryTypeName] | None = None,
        limit: int = 6,
        importance_threshold: float = 0.0,
        include_pinned: bool = False,
        exclude_run_ids: set[str] | None = None,
    ) -> list[MemoryEntryResponse]:
        """Search by keywords, and by meaning too when the agent has an embedding model."""
        config = self.get_effective_config(agent_id).memory
        similarities: dict[str, float] = {}
        if self._embedder is not None and config.embedding_model and limit > 0:
            similarities = await self._embedder.similarities(
                agent_id, config.embedding_model, query
            )
        return self.retrieve_relevant_memories(
            agent_id=agent_id,
            query=query,
            memory_types=memory_types,
            limit=limit,
            importance_threshold=importance_threshold,
            include_pinned=include_pinned,
            exclude_run_ids=exclude_run_ids,
            similarities=similarities,
            min_similarity=config.embedding_min_similarity,
        )

    def retrieve_relevant_memories(
        self,
        *,
        agent_id: str,
        query: str,
        memory_types: list[MemoryTypeName] | None = None,
        limit: int = 6,
        importance_threshold: float = 0.0,
        include_pinned: bool = False,
        exclude_run_ids: set[str] | None = None,
        similarities: dict[str, float] | None = None,
        min_similarity: float = 0.0,
    ) -> list[MemoryEntryResponse]:
        """Memories matching ``query``, best first; pinned ones lead when requested.

        ``exclude_run_ids`` skips automatic records of runs the caller already has in full.
        """
        if limit <= 0:
            return []
        self._repo.prune_expired_memories(agent_id)
        candidates = self._repo.list_memories(
            agent_id,
            memory_types=list(memory_types) if memory_types else None,
            limit=5000,
        )
        known_runs = exclude_run_ids or set()
        candidates = [
            r
            for r in candidates
            if float(r["importance"]) >= importance_threshold
            and not (r["memory_type"] == "episodic" and r["run_id"] in known_runs)
        ]
        relevance = rank_relevance(
            query, [f"{row['summary'] or ''} {row['content']}" for row in candidates]
        )
        if similarities:
            relevance = blend_relevance(
                relevance,
                [similarities.get(str(row["id"]), 0.0) for row in candidates],
                min_similarity,
            )
        scored: list[tuple[bool, float, sqlite3.Row]] = []
        for row, rel in zip(candidates, relevance, strict=True):
            imp = float(row["importance"])
            pinned = include_pinned and imp >= PINNED_IMPORTANCE
            if not rel and not pinned:
                continue
            score = score_memory(
                rel,
                importance=imp,
                updated_at=str(row["updated_at"]),
                access_count=int(row["access_count"]),
            )
            scored.append((pinned, score, row))
        scored.sort(key=lambda item: item[:2], reverse=True)
        top = scored[:limit]
        self._repo.record_memory_access(agent_id, [str(r["id"]) for _, _, r in top])
        return [_memory_from_row(r, score=s) for _, s, r in top]

    def replace_memory(self, agent_id: str, old_id: str, new_id: str) -> bool:
        """Remove an outdated memory that ``new_id`` supersedes. Pinned memories are kept."""
        old = self._repo.get_memory(agent_id, old_id)
        if old is None or old_id == new_id or float(old["importance"]) >= PINNED_IMPORTANCE:
            return False
        return self._repo.delete_memory(agent_id, old_id)

    async def search_memories(
        self, principal: Principal, agent_id: str, payload: MemorySearchRequest
    ) -> list[MemoryEntryResponse]:
        require_role(principal.role, UserRole.VIEWER)
        self._require_agent(principal, agent_id)
        return await self.recall_memories(
            agent_id=agent_id,
            query=payload.query,
            memory_types=payload.memory_types,
            limit=payload.limit,
            importance_threshold=payload.importance_threshold,
        )

    def update_memory(
        self,
        principal: Principal,
        agent_id: str,
        memory_id: str,
        payload: MemoryUpdateRequest,
    ) -> MemoryEntryResponse:
        require_role(principal.role, UserRole.OPERATOR)
        self._require_agent(principal, agent_id)
        sanitized_content = (
            sanitize_memory_content(payload.content) if payload.content is not None else None
        )
        row = self._repo.update_memory(
            agent_id,
            memory_id,
            content=sanitized_content,
            summary=sanitize_memory_content(payload.summary) if payload.summary else None,
            importance=payload.importance,
            metadata=redact_mapping(dict(payload.metadata))
            if payload.metadata is not None
            else None,
            content_hash=normalize_memory_hash(sanitized_content) if sanitized_content else None,
        )
        if not row:
            raise not_found("Memory entry not found.")
        return _memory_from_row(row)

    def delete_memory(self, principal: Principal, agent_id: str, memory_id: str) -> None:
        require_role(principal.role, UserRole.OPERATOR)
        self._require_agent(principal, agent_id)
        if not self._repo.delete_memory(agent_id, memory_id):
            raise not_found("Memory entry not found.")

    def clear_memories(
        self, principal: Principal, agent_id: str, *, memory_type: str | None = None
    ) -> dict[str, int]:
        require_role(principal.role, UserRole.ADMIN)
        self._require_agent(principal, agent_id)
        removed = self._repo.clear_memories(agent_id, memory_type=memory_type)
        return {"deleted": removed}

    def summarize_memories(self, principal: Principal, agent_id: str) -> MemorySummaryResponse:
        require_role(principal.role, UserRole.VIEWER)
        self._require_agent(principal, agent_id)
        entries = self.list_memories(principal, agent_id, limit=200)
        by_type: dict[str, int] = {}
        for item in entries:
            by_type[item.memory_type] = by_type.get(item.memory_type, 0) + 1
        cfg = self.get_effective_config(agent_id).memory
        return MemorySummaryResponse(
            agent_id=agent_id,
            total_entries=len(entries),
            by_type=by_type,
            summary_text=build_memory_digest(entries, cfg.types),
        )

    # ── Execution State & Recovery ──────────────────────────────────────
    def save_execution_state(
        self,
        *,
        run_id: str,
        agent_id: str,
        current_phase: str,
        current_task: str,
        plan: list[PlanStepSchema],
        memory_refs: list[str],
        saved_memory_refs: list[str],
        context_summary: str | None,
        context_metrics: dict[str, Any],
        iteration_count: int,
        tool_call_count: int,
        retry_count: int,
        no_progress_count: int,
        resumable: bool = False,
        last_successful_op: str | None = None,
        completion_reason: str | None = None,
        error_info: str | None = None,
    ) -> None:
        completed = [s.title for s in plan if s.status == "completed"]
        pending = [s.title for s in plan if s.status in ("pending", "in_progress", "blocked")]
        self._repo.upsert_execution_state(
            run_id=run_id,
            agent_id=agent_id,
            current_phase=current_phase,
            current_task=current_task,
            plan=[s.model_dump() for s in plan],
            completed_steps=completed,
            pending_steps=pending,
            memory_refs=memory_refs,
            saved_memory_refs=saved_memory_refs,
            context_summary=context_summary,
            context_metrics=context_metrics,
            iteration_count=iteration_count,
            tool_call_count=tool_call_count,
            retry_count=retry_count,
            no_progress_count=no_progress_count,
            resumable=resumable,
            last_successful_op=last_successful_op,
            completion_reason=completion_reason,
            error_info=error_info,
        )

    def get_execution_state(
        self, principal: Principal, agent_id: str, run_id: str
    ) -> ExecutionStateResponse:
        require_role(principal.role, UserRole.VIEWER)
        self._require_agent(principal, agent_id)
        row = self._repo.get_execution_state(agent_id, run_id)
        if not row:
            raise not_found("Execution state not found for this run.")
        return _state_from_row(row)

    def mark_interrupted_states(self) -> int:
        return self._repo.mark_interrupted_states()
