"""Safe workspace-confined built-in tools (no shell, strict path_guard)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.domain.enums import ToolRiskLevel, ToolSourceType
from app.domain.errors import policy_denied
from app.security.path_guard import resolve_within_root
from app.tools.base import ToolDefinition, ToolExecutionContext, ToolHandler

_MAX_FILE_BYTES = 1_048_576  # 1 MiB cap per read/write


async def _time_now(_args: dict[str, Any], _ctx: ToolExecutionContext) -> str:
    return datetime.now(UTC).isoformat()


async def _list_files(args: dict[str, Any], ctx: ToolExecutionContext) -> list[str]:
    subpath = str(args.get("path", ".")).strip() or "."
    target = resolve_within_root(ctx.workspace_dir, subpath)
    if target is None:
        raise policy_denied("Path escapes the agent's restricted workspace directory.")
    if not target.exists() or not target.is_dir():
        return []
    entries = sorted(str(p.relative_to(ctx.workspace_dir.resolve())) for p in target.iterdir())
    return entries[:200]


async def _read_file(args: dict[str, Any], ctx: ToolExecutionContext) -> str:
    rel_path = str(args.get("path", ""))
    target = resolve_within_root(ctx.workspace_dir, rel_path)
    if target is None:
        raise policy_denied("Path escapes the agent's restricted workspace directory.")
    if not target.is_file():
        raise FileNotFoundError(f"File '{rel_path}' does not exist in workspace.")
    if target.stat().st_size > _MAX_FILE_BYTES:
        raise ValueError("File exceeds maximum allowed read size (1 MiB).")
    return target.read_text(encoding="utf-8", errors="replace")


async def _write_file(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    rel_path = str(args.get("path", ""))
    content = str(args.get("content", ""))
    encoded = content.encode("utf-8")
    if len(encoded) > _MAX_FILE_BYTES:
        raise ValueError("Content exceeds maximum allowed write size (1 MiB).")
    target = resolve_within_root(ctx.workspace_dir, rel_path)
    if target is None:
        raise policy_denied("Path escapes the agent's restricted workspace directory.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(encoded)
    return {"written": rel_path, "bytes": len(encoded)}


async def _search_text(args: dict[str, Any], ctx: ToolExecutionContext) -> list[dict[str, Any]]:
    needle = str(args.get("query", "")).lower()
    if not needle:
        return []
    matches: list[dict[str, Any]] = []
    root = ctx.workspace_dir.resolve()
    if not root.exists():
        return []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            continue
        rel = path.relative_to(root)
        safe_path = resolve_within_root(ctx.workspace_dir, rel.as_posix())
        if safe_path is None or not safe_path.is_file():
            continue
        if safe_path.stat().st_size > _MAX_FILE_BYTES:
            continue
        try:
            text = safe_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for idx, line in enumerate(text.splitlines(), start=1):
            if needle in line.lower():
                matches.append(
                    {
                        "file": str(rel),
                        "line": idx,
                        "snippet": line[:200],
                    }
                )
                if len(matches) >= 50:
                    return matches
    return matches


def get_builtin_tools() -> list[tuple[ToolDefinition, ToolHandler]]:
    return [
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="time.now",
                description="Return current UTC ISO-8601 timestamp.",
                input_schema={"type": "object", "properties": {}},
                permission_scope="time:read",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=5,
            ),
            _time_now,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="workspace.list_files",
                description="List files inside the agent's isolated workspace directory.",
                input_schema={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                },
                permission_scope="workspace:read",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=10,
            ),
            _list_files,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="workspace.read_file",
                description="Read a UTF-8 text file strictly inside the agent's workspace.",
                input_schema={
                    "type": "object",
                    "required": ["path"],
                    "properties": {"path": {"type": "string"}},
                },
                permission_scope="workspace:read",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=10,
            ),
            _read_file,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="workspace.write_file",
                description="Write a UTF-8 text file strictly inside the agent's workspace.",
                input_schema={
                    "type": "object",
                    "required": ["path", "content"],
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                },
                permission_scope="workspace:write",
                risk_level=ToolRiskLevel.MEDIUM,
                timeout_sec=10,
            ),
            _write_file,
        ),
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name="workspace.search_text",
                description="Search text inside files within the agent's workspace.",
                input_schema={
                    "type": "object",
                    "required": ["query"],
                    "properties": {"query": {"type": "string"}},
                },
                permission_scope="workspace:read",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=15,
            ),
            _search_text,
        ),
    ]
