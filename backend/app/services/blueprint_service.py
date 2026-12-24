"""Templates, export, and creating an agent with its whole setup in one step."""

from __future__ import annotations

import sqlite3
import uuid

from app.core.intelligence import (
    AgentIntelligenceConfig,
    AgentIntelligenceUpdateRequest,
    ContextConfig,
    LoopConfig,
    MemoryConfig,
    PlanningConfig,
)
from app.db.repositories.agents import AgentRepository
from app.db.repositories.extensions import ExtensionRepository
from app.db.repositories.providers import ProviderRepository
from app.db.repositories.skills import SkillRepository
from app.db.repositories.system import SystemRepository
from app.db.repositories.templates import TemplateRepository
from app.domain.enums import PermissionScopeType, UserRole
from app.domain.errors import conflict, not_found, validation_error
from app.schemas.agents import AgentCreateRequest, AgentParameters, AgentPermissionInput
from app.schemas.blueprints import (
    AgentBlueprint,
    AgentImportRequest,
    AgentImportResponse,
    AgentTemplateCreateRequest,
    AgentTemplateResponse,
)
from app.security.rbac import require_role
from app.services.agent_access import SYSTEM_TOOL_NAMES, require_editable_agent
from app.services.agent_core_service import AgentCoreService
from app.services.agent_service import AgentService
from app.services.principal import Principal
from app.services.skill_service import SKILL_TOOL_NAME, SkillService

_CHAT_ONLY = MemoryConfig(types=["working", "short_term"], auto_extract=False)
_READ_FILES = ["workspace.list_files", "workspace.read_file", "workspace.search_text"]
_MEMORY = ["memory_search", "memory_store"]

_BUILTIN: dict[str, AgentBlueprint] = {
    "builtin-assistant": AgentBlueprint(
        name="General Assistant",
        description="Everyday questions, short summaries, and quick look-ups on the web.",
        system_prompt="You are a concise, helpful AI assistant running on Termux AI OS.",
        tools=["time.now", "web_search", "web_fetch", *_MEMORY],
        intelligence=AgentIntelligenceConfig(
            loop=LoopConfig(ask_before="medium"), planning=PlanningConfig(enabled=False)
        ),
    ),
    "builtin-research": AgentBlueprint(
        name="Research Agent",
        description="Finds papers, GitHub repos, and docs, and verifies dates and sources.",
        system_prompt=(
            "You are a research-only agent. Verify dates and cite source URLs from real tool "
            "results. Never fabricate sources."
        ),
        tools=[
            "time.now",
            "web_search",
            "web_fetch",
            "research_search",
            "github_search",
            *_MEMORY,
        ],
        intelligence=AgentIntelligenceConfig(
            context=ContextConfig(history_budget=10000),
            loop=LoopConfig(
                max_iterations=12, max_tool_calls=15, timeout_sec=300, ask_before="medium"
            ),
        ),
    ),
    "builtin-coding": AgentBlueprint(
        name="Coding Agent",
        description="Reads, searches, and writes files in its folder. Asks before it writes.",
        system_prompt=(
            "You are a senior software engineer. Read files before editing and explain changes "
            "concisely. Write complete files with workspace.write_file."
        ),
        tools=[*_READ_FILES, "workspace.write_file", "web_search", "web_fetch", *_MEMORY],
        intelligence=AgentIntelligenceConfig(
            context=ContextConfig(history_budget=12000, max_output_tokens=4096),
            loop=LoopConfig(
                max_iterations=15, max_tool_calls=20, timeout_sec=600, ask_before="medium"
            ),
        ),
        parameters=AgentParameters(max_tokens=4096),
    ),
    "builtin-analyst": AgentBlueprint(
        name="Data Analyst",
        description="Opens files you upload, compares figures, and saves a report.",
        system_prompt=(
            "You are an analytical assistant. Read the files in your workspace, present findings "
            "in tables, and quote exact values. You have no calculator: show the steps of every "
            "calculation and say when a result should be checked."
        ),
        tools=["time.now", *_READ_FILES, "workspace.write_file", *_MEMORY],
        intelligence=AgentIntelligenceConfig(
            loop=LoopConfig(
                max_iterations=10, max_tool_calls=12, timeout_sec=300, ask_before="medium"
            )
        ),
    ),
    "builtin-automation": AgentBlueprint(
        name="Automation Agent",
        description="Does a repeated task on a schedule, such as checking a page every morning.",
        system_prompt=(
            "You do repeated tasks without a person watching. Compare with your last result in "
            "memory or in your files, report only what changed, and save the new result."
        ),
        tools=[
            "time.now",
            "web_search",
            "web_fetch",
            *_READ_FILES,
            "workspace.write_file",
            *_MEMORY,
        ],
        # Nobody is there to answer, so it only asks before high-risk tools.
        intelligence=AgentIntelligenceConfig(
            loop=LoopConfig(
                max_iterations=10,
                max_tool_calls=12,
                timeout_sec=300,
                ask_before="high",
                max_tokens_per_day=200_000,
            )
        ),
    ),
    "builtin-lead": AgentBlueprint(
        name="Team Lead",
        description="Splits a task and gives parts to other agents that have agent_delegate too.",
        system_prompt=(
            "You lead a team of agents. Split the task, hand each part to the best teammate with "
            "agent_delegate, check the answers, and combine them into one result."
        ),
        tools=["time.now", "agent_delegate", *_MEMORY],
        intelligence=AgentIntelligenceConfig(
            loop=LoopConfig(max_iterations=10, max_tool_calls=10, timeout_sec=900)
        ),
    ),
    "builtin-custom": AgentBlueprint(
        name="Custom Agent",
        description="Starts empty. You choose everything.",
        intelligence=AgentIntelligenceConfig(
            memory=_CHAT_ONLY, loop=LoopConfig(ask_before="medium")
        ),
    ),
}


class BlueprintService:
    def __init__(
        self,
        templates: TemplateRepository,
        agent_repo: AgentRepository,
        provider_repo: ProviderRepository,
        ext_repo: ExtensionRepository,
        skill_repo: SkillRepository,
        system_repo: SystemRepository,
        agents: AgentService,
        agent_core: AgentCoreService,
        skills: SkillService,
    ) -> None:
        self._templates = templates
        self._agent_repo = agent_repo
        self._providers = provider_repo
        self._ext = ext_repo
        self._skill_repo = skill_repo
        self._system = system_repo
        self._agents = agents
        self._core = agent_core
        self._skills = skills

    # ── Templates ───────────────────────────────────────────────────────
    def list_templates(self, principal: Principal) -> list[AgentTemplateResponse]:
        require_role(principal.role, UserRole.VIEWER)
        own = [_template_from_row(row) for row in self._templates.list_all()]
        builtin = [
            AgentTemplateResponse(id=key, is_builtin=True, blueprint=blueprint)
            for key, blueprint in _BUILTIN.items()
        ]
        return own + builtin

    def create_template(
        self, principal: Principal, payload: AgentTemplateCreateRequest
    ) -> AgentTemplateResponse:
        require_role(principal.role, UserRole.OPERATOR)
        name = payload.name.strip()
        blueprint = payload.blueprint.model_copy(update={"name": name})
        template_id = str(uuid.uuid4())
        if not self._templates.create(template_id, name, blueprint.model_dump_json()):
            raise conflict(f"A template named '{name}' already exists.")
        self._audit(principal, "agent_template.created", template_id)
        return AgentTemplateResponse(id=template_id, is_builtin=False, blueprint=blueprint)

    def delete_template(self, principal: Principal, template_id: str) -> None:
        require_role(principal.role, UserRole.OPERATOR)
        if template_id in _BUILTIN:
            raise conflict("Built-in templates cannot be deleted.")
        if not self._templates.delete(template_id):
            raise not_found("Template not found.")
        self._audit(principal, "agent_template.deleted", template_id)

    # ── Export and import ───────────────────────────────────────────────
    def export_agent(self, principal: Principal, agent_id: str) -> AgentBlueprint:
        require_editable_agent(self._agent_repo, principal, agent_id)
        agent = self._agents.get_agent(principal, agent_id)
        provider = self._providers.get_provider(agent.provider_id) if agent.provider_id else None
        return AgentBlueprint(
            name=agent.name,
            description=agent.description,
            provider=str(provider["name"]) if provider else None,
            model=agent.model,
            system_prompt=agent.system_prompt,
            restart_policy=agent.restart_policy,
            max_restarts=agent.max_restarts,
            heartbeat_interval_sec=agent.heartbeat_interval_sec,
            max_concurrent_runs=agent.max_concurrent_runs,
            parameters=agent.parameters,
            intelligence=self._core.get_effective_config(agent_id),
            tools=[
                grant.resource_id
                for grant in self._agents.list_permissions(principal, agent_id)
                if grant.scope_type is PermissionScopeType.TOOL
                and grant.allowed
                and grant.resource_id != SKILL_TOOL_NAME  # comes with the skills
            ],
            skills=[skill.id for skill in self._skills.list_agent_skills(principal, agent_id)],
        )

    def import_agent(
        self, principal: Principal, payload: AgentImportRequest
    ) -> AgentImportResponse:
        """Create the agent completely or not at all."""
        blueprint = payload.blueprint
        # Granting tools and skills is an administrator's decision, here as elsewhere.
        needs_admin = bool(blueprint.tools or blueprint.skills)
        require_role(principal.role, UserRole.ADMIN if needs_admin else UserRole.OPERATOR)

        warnings: list[str] = []
        provider_id = payload.provider_id
        if provider_id is None and blueprint.provider:
            row = self._providers.get_by_name(blueprint.provider)
            if row is None:
                warnings.append(f"Provider '{blueprint.provider}' is not set up here.")
            else:
                provider_id = str(row["id"])
        if not blueprint.model.strip():
            raise validation_error("Choose a model for the agent.")
        grants = self.grants(blueprint.tools, warnings)
        skills = self._available_skills(blueprint.skills, warnings)

        agent = self._agents.create_agent(
            principal,
            AgentCreateRequest(
                slug=payload.slug,
                name=blueprint.name,
                description=blueprint.description,
                provider_id=provider_id,
                model=blueprint.model,
                system_prompt=blueprint.system_prompt,
                restart_policy=blueprint.restart_policy,
                max_restarts=blueprint.max_restarts,
                heartbeat_interval_sec=blueprint.heartbeat_interval_sec,
                max_concurrent_runs=blueprint.max_concurrent_runs,
                parameters=blueprint.parameters,
            ),
        )
        try:
            if grants:
                self._agents.replace_permissions(principal, agent.id, grants)
            if skills:
                self._skills.set_agent_skills(principal, agent.id, skills)
            self._core.update_intelligence(
                principal,
                agent.id,
                AgentIntelligenceUpdateRequest(config=blueprint.intelligence),
            )
        except Exception:
            self._agent_repo.delete_agent(agent.id)
            raise
        return AgentImportResponse(
            agent=self._agents.get_agent(principal, agent.id), warnings=warnings
        )

    def grants(self, names: list[str], warnings: list[str]) -> list[AgentPermissionInput]:
        """Tool grants, plus the plugin or MCP server each tool belongs to."""
        known = {str(row["name"]): row for row in self._ext.list_tools()}
        wanted: dict[tuple[PermissionScopeType, str], None] = {}
        for name in names:
            row = known.get(name)
            if name == SKILL_TOOL_NAME:
                continue
            if row is None or name in SYSTEM_TOOL_NAMES:
                warnings.append(f"Tool '{name}' is not installed here.")
                continue
            wanted[(PermissionScopeType.TOOL, name)] = None
            if row["source_type"] in ("plugin", "mcp") and row["source_id"]:
                scope = (
                    PermissionScopeType.PLUGIN
                    if row["source_type"] == "plugin"
                    else PermissionScopeType.MCP_SERVER
                )
                wanted[(scope, str(row["source_id"]))] = None
        return [
            AgentPermissionInput(scope_type=scope, resource_id=resource, allowed=True)
            for scope, resource in wanted
        ]

    def missing_skills(self, names: list[str]) -> list[str]:
        available = self._available_skills(names, [])
        return [name for name in names if name not in available]

    def _available_skills(self, names: list[str], warnings: list[str]) -> list[str]:
        available: list[str] = []
        for name in names:
            row = self._skill_repo.get_skill(name)
            if row is not None and bool(row["enabled"]):
                available.append(name)
            else:
                warnings.append(f"Skill '{name}' is not turned on here.")
        return available

    def _audit(self, principal: Principal, action: str, template_id: str) -> None:
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action=action,
            target_type="agent_template",
            target_id=template_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )


def _template_from_row(row: sqlite3.Row) -> AgentTemplateResponse:
    return AgentTemplateResponse(
        id=str(row["id"]),
        is_builtin=False,
        blueprint=AgentBlueprint.model_validate_json(str(row["blueprint_json"])),
    )
