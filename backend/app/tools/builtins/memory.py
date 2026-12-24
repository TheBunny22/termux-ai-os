"""Agent-scoped built-in memory tools (memory_search and memory_store)."""

from __future__ import annotations

from typing import Any

from app.core.intelligence import MemoryTypeName
from app.core.memory_manager import memory_text
from app.domain.enums import ToolRiskLevel, ToolSourceType
from app.domain.errors import validation_error
from app.services.agent_core_service import AgentCoreService
from app.tools.base import ToolDefinition, ToolExecutionContext, ToolHandler

MEMORY_TOOL_NAMES = frozenset({"memory_search", "memory_store"})
_VALID_MEMORY_TYPES: set[str] = {"working", "short_term", "long_term", "episodic", "semantic"}


def get_memory_tools(agent_core: AgentCoreService) -> list[tuple[ToolDefinition, ToolHandler]]:
    def require_memory(agent_id: str) -> None:
        if not agent_core.get_effective_config(agent_id).memory.enabled:
            raise validation_error("Memory is turned off for this agent.")

    async def memory_search(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
        require_memory(ctx.agent_id)
        query = str(args.get("query", "")).strip()
        if not query:
            return {"results": [], "count": 0}
        limit = max(1, min(15, int(args.get("limit", 5))))
        raw_type = args.get("memory_type")
        mtypes: list[MemoryTypeName] | None = (
            [str(raw_type)]  # type: ignore[list-item]
            if isinstance(raw_type, str) and raw_type in _VALID_MEMORY_TYPES
            else None
        )
        entries = await agent_core.recall_memories(
            agent_id=ctx.agent_id,
            query=query,
            memory_types=mtypes,
            limit=limit,
        )
        return {
            "count": len(entries),
            "results": [
                {
                    "id": e.id,
                    "memory_type": e.memory_type,
                    "content": memory_text(e),
                    "importance": e.importance,
                    "score": e.score,
                    "updated_at": e.updated_at,
                }
                for e in entries
            ],
        }

    async def memory_store(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
        require_memory(ctx.agent_id)
        content = str(args.get("content", "")).strip()
        if not content:
            return {"stored": False, "reason": "Content is empty."}
        raw_type = str(args.get("memory_type", "long_term")).strip()
        mtype: MemoryTypeName = (
            raw_type if raw_type in _VALID_MEMORY_TYPES else "long_term"  # type: ignore[assignment]
        )
        try:
            importance = max(0.0, min(1.0, float(args.get("importance", 0.65))))
        except (TypeError, ValueError):
            importance = 0.65
        summary = str(args["summary"]).strip()[:300] if args.get("summary") else None
        source_ref = str(args["source_ref"]).strip()[:200] if args.get("source_ref") else None
        entry = agent_core.store_memory_internal(
            agent_id=ctx.agent_id,
            memory_type=mtype,
            content=content[:4000],
            summary=summary,
            source_ref=source_ref or (f"run:{ctx.run_id}" if ctx.run_id else None),
            importance=importance,
            run_id=ctx.run_id,
            reject_secrets=True,
        )
        if entry is None:
            return {
                "stored": False,
                "reason": "Skipped: content was empty or contained potential credentials.",
            }
        replaced = bool(args.get("replaces")) and agent_core.replace_memory(
            ctx.agent_id, str(args["replaces"]), entry.id
        )
        related = await agent_core.recall_memories(
            agent_id=ctx.agent_id, query=content[:4000], memory_types=[mtype], limit=4
        )
        return {
            "stored": True,
            "id": entry.id,
            "memory_type": entry.memory_type,
            "version": entry.version,
            "replaced": replaced,
            "similar": [
                {"id": e.id, "content": memory_text(e)[:200]} for e in related if e.id != entry.id
            ],
        }

    return [
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="memory_search",
                description="Search this agent's isolated persistent memory for relevant facts.",
                input_schema={
                    "type": "object",
                    "required": ["query"],
                    "properties": {
                        "query": {"type": "string"},
                        "memory_type": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                },
                permission_scope="read_only",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=10,
            ),
            memory_search,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="memory_store",
                description=(
                    "Store a verified non-secret fact or summary in this agent's memory. When it "
                    "updates an older memory, pass that memory's id as 'replaces'. The result "
                    "lists similar memories that may now be outdated."
                ),
                input_schema={
                    "type": "object",
                    "required": ["content"],
                    "properties": {
                        "content": {"type": "string"},
                        "memory_type": {"type": "string"},
                        "summary": {"type": "string"},
                        "source_ref": {"type": "string"},
                        "importance": {"type": "number"},
                        "replaces": {"type": "string"},
                    },
                },
                permission_scope="memory_write",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=10,
            ),
            memory_store,
        ),
    ]
