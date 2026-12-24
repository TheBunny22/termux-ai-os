"""Tools of the system agent that propose a change. An administrator decides on the card."""

from __future__ import annotations

import re

from app.domain.enums import ToolRiskLevel, ToolSourceType
from app.domain.errors import conflict, not_found, validation_error
from app.services.agent_core_service import AgentCoreService
from app.services.agent_service import AgentService
from app.services.extension_service import ExtensionService
from app.services.provider_service import ProviderService
from app.services.skill_service import SkillService
from app.services.system_action_service import SystemActionService
from app.services.system_targets import PLAIN_AGENT_FIELDS, Fields, SystemTargets
from app.tools.base import ToolDefinition, ToolExecutionContext, ToolHandler
from app.tools.builtins.system import choice, person_of, untrusted

_WAITING = (
    "Nothing has changed yet. The administrator sees a card with the exact values and approves or "
    "refuses it there. Do not say that it is done. system.changes shows the outcome."
)


def _changes(args: Fields) -> Fields:
    changes = args.get("changes")
    if not isinstance(changes, dict) or not changes:
        raise validation_error("'changes' must name at least one field and its new value.")
    return dict(changes)


def get_system_change_tools(
    *,
    actions: SystemActionService,
    targets: SystemTargets,
    agents: AgentService,
    core: AgentCoreService,
    providers: ProviderService,
    extensions: ExtensionService,
    skills: SkillService,
) -> list[tuple[ToolDefinition, ToolHandler]]:
    def propose(
        ctx: ToolExecutionContext,
        tool: str,
        kind: str,
        target_id: str,
        title: str,
        changes: Fields | None,
    ) -> Fields:
        action = actions.propose(
            person_of(ctx),
            tool_name=tool,
            kind=kind,
            target_id=target_id,
            title=title,
            changes=changes,
            run_id=ctx.run_id,
        )
        shown = action.model_dump(mode="json", include={"title", "changes", "notes"})
        return untrusted({"status": "waiting for approval", "next": _WAITING, **shown})

    async def create_agent(args: Fields, ctx: ToolExecutionContext) -> Fields:
        name = str(args["name"]).strip()
        slug = str(args.get("slug") or "") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        settings = args.get("settings") or {}
        plain = {
            k: args[k]
            for k in ("description", "model", "system_prompt", "temperature", "max_tokens")
            if k in args
        }
        person = person_of(ctx)
        if targets.read(person, "agent", slug) is not None:
            raise conflict(f"The ID '{slug}' is taken. Choose another 'slug'.")
        changes = {
            "name": name,
            "slug": slug,
            "tools": args.get("tools") or [],
            "skills": args.get("skills") or [],
            "provider": _provider(ctx, str(args["provider"]))[1],
            **plain,
            # A new agent asks before it uses riskier tools, unless the card says otherwise.
            "loop.ask_before": "medium",
            **settings,
        }
        return propose(
            ctx, "system.create_agent", "agent", slug, f"Create the agent '{name}'", changes
        )

    async def update_agent(args: Fields, ctx: ToolExecutionContext) -> Fields:
        agent = agents.find_agent(person_of(ctx), str(args["agent"]))
        changes = _changes(args)
        other = set(changes) - set(PLAIN_AGENT_FIELDS)
        if other:
            raise validation_error(
                f"Not possible here: {', '.join(sorted(other))}. Use system.agent_access for tools "
                "and skills, and system.control_agent to start or stop."
            )
        if "provider" in changes:
            changes["provider"] = _provider(ctx, str(changes["provider"]))[1]
        title = f"Change the agent '{agent.name}'"
        return propose(ctx, "system.update_agent", "agent", agent.id, title, changes)

    async def agent_access(args: Fields, ctx: ToolExecutionContext) -> Fields:
        person = person_of(ctx)
        agent = agents.find_agent(person, str(args["agent"]))
        now = targets.read(person, "agent", agent.id) or {}
        changes: Fields = {}
        for what in ("tools", "skills"):
            add, remove = args.get(f"add_{what}") or [], args.get(f"remove_{what}") or []
            if add or remove:
                changes[what] = [x for x in (*now[what], *add) if x not in remove]
        if not changes:
            raise validation_error("Say which tools or skills to add or remove.")
        title = f"Change what the agent '{agent.name}' may use"
        return propose(ctx, "system.agent_access", "agent", agent.id, title, changes)

    async def control_agent(args: Fields, ctx: ToolExecutionContext) -> Fields:
        states = {
            "start": "running",
            "stop": "stopped",
            "disable": "disabled",
            "enable": "stopped",
        }
        action = choice(args, "action", (*states, "restart")) or ""
        agent = agents.find_agent(person_of(ctx), str(args["agent"]))
        title = f"{action.capitalize()} the agent '{agent.name}'"
        if action == "restart":
            if agent.desired_state != "running":
                raise conflict("This agent is not running. Use 'start'.")
            return propose(ctx, "system.control_agent", "restart", agent.id, title, {})
        if action not in states:
            raise validation_error("Say what to do with the agent.")
        if agent.desired_state == "disabled" and action == "stop":
            raise conflict("This agent is turned off already.")
        if action == "enable" and agent.desired_state != "disabled":
            raise conflict("This agent is not turned off.")
        changes = {"state": states[action]}
        return propose(ctx, "system.control_agent", "agent", agent.id, title, changes)

    async def test_agent(args: Fields, ctx: ToolExecutionContext) -> Fields:
        agent = agents.find_agent(person_of(ctx), str(args["agent"]))
        if agent.desired_state == "disabled":
            raise conflict("This agent is turned off. Enable it first.")
        title = f"Give the agent '{agent.name}' a test task"
        changes = {"message": args["message"]}
        return propose(ctx, "system.test_agent", "test", agent.id, title, changes)

    def _provider(ctx: ToolExecutionContext, wanted: str) -> tuple[str, str]:
        wanted = wanted.strip().lower()
        for provider in providers.list_providers(person_of(ctx)):
            if wanted in (provider.id, provider.name.lower()):
                return provider.id, provider.name
        raise not_found("No provider with that name or ID. See system.providers.")

    async def update_provider(args: Fields, ctx: ToolExecutionContext) -> Fields:
        provider_id, name = _provider(ctx, str(args["provider"]))
        title = f"Change the provider '{name}'"
        return propose(
            ctx, "system.update_provider", "provider", provider_id, title, _changes(args)
        )

    async def update_extension(args: Fields, ctx: ToolExecutionContext) -> Fields:
        person = person_of(ctx)
        kind = choice(args, "kind", ("tool", "plugin", "mcp", "skill"))
        wanted = str(args["name"]).strip().lower()
        known: dict[str, str] = {}
        if kind == "tool":
            known = {t.name: t.name for t in extensions.list_tools(person)}
        elif kind == "plugin":
            known = {p.id: p.name for p in extensions.list_plugins(person)}
        elif kind == "mcp":
            known = {m.id: m.name for m in extensions.list_mcp_servers(person)}
        elif kind == "skill":
            known = {s.id: s.id for s in skills.list_skills(person)}
        for item_id, name in known.items():
            if wanted in (item_id.lower(), name.lower()):
                break
        else:
            raise not_found("Nothing with that name. See system.extensions.")
        return propose(
            ctx,
            "system.update_extension",
            "mcp_server" if kind == "mcp" else str(kind),
            item_id,
            f"Change the {'MCP server' if kind == 'mcp' else kind} '{name}'",
            _changes(args),
        )

    async def update_memory(args: Fields, ctx: ToolExecutionContext) -> Fields:
        person = person_of(ctx)
        action = choice(args, "action", ("add", "change", "remove"))
        agent = agents.find_agent(person, str(args["agent"]))
        memory_id = str(args.get("memory_id") or "")
        changes: Fields | None = {k: args[k] for k in ("content", "importance") if k in args}
        if action == "add":
            # Saving the same text again would update the old entry, and undo would delete it.
            # ponytail: looks at the newest 200, which is all that system.memory shows too.
            old = core.list_memories(person, agent.id, limit=200)
            if any(m.content == str(args.get("content", "")).strip() for m in old):
                raise conflict("The agent already remembers this.")
            memory_id = ""
        elif not memory_id or core.get_memory(person, agent.id, memory_id) is None:
            raise not_found("Give the 'memory_id' from system.memory.")
        elif action == "remove":
            changes = None
        elif not changes:
            raise validation_error("Give new 'content' or 'importance'.")
        verb = {"add": "Add a", "change": "Change a", "remove": "Remove a"}[str(action)]
        title = f"{verb} memory of the agent '{agent.name}'"
        target_id = f"{agent.id}/{memory_id}"
        return propose(ctx, "system.update_memory", "memory", target_id, title, changes)

    async def update_settings(args: Fields, ctx: ToolExecutionContext) -> Fields:
        title = "Change the app's settings"
        return propose(ctx, "system.update_settings", "settings", "app", title, _changes(args))

    async def change_info(args: Fields, ctx: ToolExecutionContext) -> Fields:
        rows = actions.list_actions(person_of(ctx), limit=15)
        fields = {"title", "status", "error", "changes", "created_at", "decided_at"}
        return untrusted([r.model_dump(mode="json", include=fields) for r in rows])

    text = {"type": "string"}
    number = {"type": "number"}
    names = {"type": "array", "items": {"type": "string"}}
    agent_arg = {"type": "string", "description": "Name, ID, or short ID (slug) of an agent."}

    def values(description: str) -> Fields:
        return {"type": "object", "description": description}

    specs: list[tuple[str, str, Fields, list[str], ToolHandler]] = [
        (
            "system.create_agent",
            "Propose a new agent. Look at existing agents, providers, tools, and skills first. "
            "Give it only the tools its job needs. It is created stopped.",
            {
                "name": text,
                "slug": {"type": "string", "description": "Optional short ID, like news-helper."},
                "description": text,
                "provider": text,
                "model": text,
                "system_prompt": {"type": "string", "description": "Its instructions."},
                "temperature": number,
                "max_tokens": {"type": "integer"},
                "tools": names,
                "skills": names,
                "settings": values("Optional, for example {'loop.max_iterations': 8}."),
            },
            ["name", "provider", "model", "system_prompt"],
            create_agent,
        ),
        (
            "system.update_agent",
            "Propose new values for an agent. Put everything in one call: a second proposal "
            "for the same agent replaces the first.",
            {
                "agent": agent_arg,
                "changes": values(
                    "New values for name, description, provider, model, system_prompt, "
                    "temperature, max_tokens, restart_policy, max_restarts, max_concurrent_runs, "
                    "or a setting shown by system.agents, written as 'loop.timeout_sec', "
                    "'memory.enabled', 'context.history_budget', or 'planning.enabled'."
                ),
            },
            ["agent", "changes"],
            update_agent,
        ),
        (
            "system.agent_access",
            "Propose which tools and skills an agent may use. Add only what its job needs.",
            {
                "agent": agent_arg,
                "add_tools": names,
                "remove_tools": names,
                "add_skills": names,
                "remove_skills": names,
            },
            ["agent"],
            agent_access,
        ),
        (
            "system.control_agent",
            "Propose to start, stop, restart, disable, or enable an agent.",
            {
                "agent": agent_arg,
                "action": {
                    "type": "string",
                    "enum": ["start", "stop", "restart", "disable", "enable"],
                },
            },
            ["agent", "action"],
            control_agent,
        ),
        (
            "system.test_agent",
            "Propose one test task for an agent, also while it is stopped. Afterwards read the "
            "result with system.runs and report what really happened.",
            {"agent": agent_arg, "message": text},
            ["agent", "message"],
            test_agent,
        ),
        (
            "system.update_provider",
            "Propose a new name or default model for a provider, or to turn it on or off. Its "
            "address and key can only be changed on the Providers page.",
            {"provider": text, "changes": values("name, default_model, or enabled.")},
            ["provider", "changes"],
            update_provider,
        ),
        (
            "system.update_extension",
            "Propose to turn a tool on or off or to change its limits, or to turn off a plugin, "
            "MCP server, or skill. Those three are turned on only on their own page.",
            {
                "kind": {"type": "string", "enum": ["tool", "plugin", "mcp", "skill"]},
                "name": text,
                "changes": values("enabled; for a tool also timeout_sec and max_output_bytes."),
            },
            ["kind", "name", "changes"],
            update_extension,
        ),
        (
            "system.update_memory",
            "Propose to add, change, or remove one memory of an agent.",
            {
                "agent": agent_arg,
                "action": {"type": "string", "enum": ["add", "change", "remove"]},
                "memory_id": text,
                "content": text,
                "importance": {"type": "number", "description": "0 to 1."},
            },
            ["agent", "action"],
            update_memory,
        ),
        (
            "system.update_settings",
            "Propose new values for the app's settings, as shown by system.status.",
            {
                "changes": values(
                    "max_running_agents, log_retention_days, default_restart_policy, "
                    "session_idle_minutes, daily_token_limit (0 is no limit), or "
                    "web_search_provider."
                )
            },
            ["changes"],
            update_settings,
        ),
        (
            "system.changes",
            "List recent proposals and whether they were approved, refused, applied, or failed.",
            {},
            [],
            change_info,
        ),
    ]
    return [
        (
            ToolDefinition(
                source_type=ToolSourceType.BUILTIN,
                name=name,
                description=description,
                input_schema={"type": "object", "required": required, "properties": properties},
                permission_scope="system:read" if handler is change_info else "system:propose",
                risk_level=ToolRiskLevel.LOW if handler is change_info else ToolRiskLevel.MEDIUM,
                max_output_bytes=32 * 1024,
            ),
            handler,
        )
        for name, description, properties, required, handler in specs
    ]
