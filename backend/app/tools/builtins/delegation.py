"""Built-in tool that lets an agent hand one task to a teammate agent."""

from __future__ import annotations

from typing import Any

from app.domain.enums import ToolRiskLevel, ToolSourceType
from app.services.run_service import DELEGATE_TOOL_NAME, RunService
from app.tools.base import ToolDefinition, ToolExecutionContext, ToolHandler


def get_delegation_tools(runs: RunService) -> list[tuple[ToolDefinition, ToolHandler]]:
    async def agent_delegate(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
        return await runs.delegate(
            agent_id=ctx.agent_id,
            parent_run_id=ctx.run_id,
            target_slug=str(args["agent"]).strip(),
            task=str(args["task"]).strip(),
        )

    return [
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name=DELEGATE_TOOL_NAME,
                description="Give one self-contained task to a teammate agent and get its answer.",
                input_schema={
                    "type": "object",
                    "required": ["agent", "task"],
                    "properties": {
                        "agent": {"type": "string"},
                        "task": {"type": "string"},
                    },
                },
                permission_scope="agents:delegate",
                risk_level=ToolRiskLevel.MEDIUM,
                timeout_sec=300,
            ),
            agent_delegate,
        )
    ]
