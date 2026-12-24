"""Built-in tool that lets an agent read the skills assigned to it."""

from __future__ import annotations

from typing import Any

from app.core.skill_loader import SKILL_FILE
from app.domain.enums import ToolRiskLevel, ToolSourceType
from app.services.skill_service import SKILL_TOOL_NAME, SkillService
from app.tools.base import ToolDefinition, ToolExecutionContext, ToolHandler


def get_skill_tools(skills: SkillService) -> list[tuple[ToolDefinition, ToolHandler]]:
    async def skill_load(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
        return skills.load_for_agent(
            ctx.agent_id,
            str(args["skill"]).strip(),
            str(args.get("file") or SKILL_FILE).strip(),
            int(args.get("offset", 0)),
        )

    return [
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name=SKILL_TOOL_NAME,
                description=(
                    "Read an assigned skill's instructions, or one of its files. "
                    "Pass next_offset as offset to continue a long file."
                ),
                input_schema={
                    "type": "object",
                    "required": ["skill"],
                    "properties": {
                        "skill": {"type": "string"},
                        "file": {"type": "string"},
                        "offset": {"type": "integer"},
                    },
                },
                permission_scope="read_only",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=10,
            ),
            skill_load,
        )
    ]
