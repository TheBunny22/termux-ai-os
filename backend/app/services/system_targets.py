"""What the Control Center may change, as plain fields. Writes go through the usual services."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.core.intelligence import (
    AgentIntelligenceConfig,
    AgentIntelligenceUpdateRequest,
    MemoryCreateRequest,
    MemoryUpdateRequest,
)
from app.core.memory_manager import sanitize_memory_content
from app.domain.enums import AgentDesiredState, PermissionScopeType
from app.domain.errors import conflict, not_found, validation_error
from app.schemas.agents import AgentParameters, AgentPermissionInput, AgentUpdateRequest
from app.schemas.blueprints import AgentBlueprint, AgentImportRequest
from app.schemas.extensions import RegisteredToolResponse, ToolUpdateRequest
from app.schemas.providers import ProviderUpdateRequest
from app.schemas.runs import RunCreateRequest
from app.schemas.system import SystemSettingsUpdateRequest
from app.services.agent_core_service import AgentCoreService
from app.services.agent_service import AgentService
from app.services.blueprint_service import BlueprintService
from app.services.extension_service import ExtensionService
from app.services.principal import Principal
from app.services.provider_service import ProviderService
from app.services.run_service import RunService
from app.services.skill_service import SKILL_TOOL_NAME, SkillService
from app.services.system_service import SystemService

Fields = dict[str, Any]

_PROFILE = (
    "name",
    "description",
    "model",
    "system_prompt",
    "restart_policy",
    "max_restarts",
    "max_concurrent_runs",
)
_PARAMETERS = ("temperature", "max_tokens")
_AGENT_SETTINGS = tuple(
    f"{section}.{key}"
    for section, values in AgentIntelligenceConfig().model_dump().items()
    for key in values
)
PLAIN_AGENT_FIELDS = (*_PROFILE, "provider", *_PARAMETERS, *_AGENT_SETTINGS)
# A provider's address and headers decide where its key goes, so they stay on the Providers page.
_PROVIDER_FIELDS = ("name", "default_model", "enabled")
_TOOL_FIELDS = ("enabled", "timeout_sec", "max_output_bytes")
_MEMORY_FIELDS = ("content", "importance", "memory_type")
# The address of a search service also receives that service's key.
_SETTINGS = tuple(k for k in SystemSettingsUpdateRequest.model_fields if k != "web_search_base_url")
# These run code or give instructions, so they are turned on only after a review on their page.
_REVIEWED = {"plugin": "Plugins", "mcp_server": "MCP", "skill": "Skills"}
# They happen once; there is no state to compare or to go back to.
ONE_TIME = frozenset({"restart", "test"})
_ASK_ORDER = ("never", "high", "medium", "all")


def _allow_only(changes: Fields, allowed: tuple[str, ...]) -> None:
    unknown = sorted(set(changes) - set(allowed))
    if unknown:
        raise validation_error(
            f"Cannot change here: {', '.join(unknown)}. Possible: {', '.join(allowed)}."
        )
    empty = sorted(k for k, v in changes.items() if v is None)
    if empty:
        raise validation_error(f"Give a value for: {', '.join(empty)}.")


def _names(value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise validation_error("Tools and skills must be lists of names.")
    return sorted(set(value))


class SystemTargets:
    def __init__(
        self,
        *,
        agents: AgentService,
        blueprints: BlueprintService,
        core: AgentCoreService,
        runs: RunService,
        providers: ProviderService,
        extensions: ExtensionService,
        skills: SkillService,
        system: SystemService,
    ) -> None:
        self._agents = agents
        self._blueprints = blueprints
        self._core = core
        self._runs = runs
        self._providers = providers
        self._extensions = extensions
        self._skills = skills
        self._system = system

    # ── Reading ─────────────────────────────────────────────────────────
    def read(self, person: Principal, kind: str, target_id: str) -> Fields | None:
        """Everything that can change on this target, or None when it does not exist."""
        if kind == "agent":
            return self._read_agent(person, target_id)
        if kind in ONE_TIME:
            return {} if self._read_agent(person, target_id) is not None else None
        if kind == "provider":
            for provider in self._providers.list_providers(person):
                if provider.id == target_id:
                    return {
                        "name": provider.name,
                        "default_model": provider.default_model or "",
                        "enabled": provider.enabled,
                    }
            return None
        if kind == "tool":
            tool = self._tool(person, target_id)
            return tool.model_dump(include=set(_TOOL_FIELDS)) if tool else None
        if kind in _REVIEWED:
            on = {
                "plugin": lambda: {p.id: p.enabled for p in self._extensions.list_plugins(person)},
                "mcp_server": lambda: {
                    m.id: m.enabled for m in self._extensions.list_mcp_servers(person)
                },
                "skill": lambda: {s.id: s.enabled for s in self._skills.list_skills(person)},
            }[kind]()
            return {"enabled": on[target_id]} if target_id in on else None
        if kind == "memory":
            agent_id, _, memory_id = target_id.partition("/")
            entry = self._core.get_memory(person, agent_id, memory_id) if memory_id else None
            return entry.model_dump(mode="json", include=set(_MEMORY_FIELDS)) if entry else None
        if kind == "settings":
            return self._system.get_settings(person).model_dump(mode="json", include=set(_SETTINGS))
        raise validation_error("This cannot be changed here.")

    def _tool(self, person: Principal, name: str) -> RegisteredToolResponse | None:
        return next((t for t in self._extensions.list_tools(person) if t.name == name), None)

    def _read_agent(self, person: Principal, agent_id: str) -> Fields | None:
        # From the ordinary list, so the system agent can never be a target.
        agent = next(
            (a for a in self._agents.list_all(person) if agent_id in (a.id, a.slug)),
            None,
        )
        if agent is None:
            return None
        provider = next(
            (p.name for p in self._providers.list_providers(person) if p.id == agent.provider_id),
            None,
        )
        config = self._core.get_intelligence(person, agent.id).config.model_dump(mode="json")
        return {
            "slug": agent.slug,
            **agent.model_dump(mode="json", include=set(_PROFILE)),
            "provider": provider,
            **agent.parameters.model_dump(include=set(_PARAMETERS)),
            "tools": sorted(
                p.resource_id
                for p in self._agents.list_permissions(person, agent.id)
                if p.scope_type is PermissionScopeType.TOOL
                and p.allowed
                and p.resource_id != SKILL_TOOL_NAME  # comes with the skills
            ),
            "skills": sorted(s.id for s in self._skills.list_agent_skills(person, agent.id)),
            **{f"{s}.{k}": v for s, values in config.items() for k, v in values.items()},
            "state": agent.desired_state.value,
        }

    # ── Checking ────────────────────────────────────────────────────────
    def check(
        self, person: Principal, kind: str, current: Fields | None, changes: Fields
    ) -> Fields:
        """Return the values as they will be stored, or say what is wrong with them."""
        try:
            return self._check(person, kind, current, changes)
        except ValidationError as exc:
            # Without the value itself: it goes back to the model.
            problems = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
            raise validation_error("; ".join(problems)[:280]) from exc

    def _check(
        self, person: Principal, kind: str, current: Fields | None, changes: Fields
    ) -> Fields:
        if kind == "agent":
            return self._check_agent(person, current, changes)
        if kind == "restart":
            _allow_only(changes, ())
            return {}
        if kind == "test":
            _allow_only(changes, ("message",))
            return {"message": RunCreateRequest(input_text=changes.get("message", "")).input_text}
        if kind == "memory":
            _allow_only(changes, _MEMORY_FIELDS if current is None else _MEMORY_FIELDS[:2])
            model = MemoryCreateRequest if current is None else MemoryUpdateRequest
            checked = model.model_validate(changes).model_dump(include=set(_MEMORY_FIELDS))
            if checked["content"] is not None:
                checked["content"] = sanitize_memory_content(checked["content"])
            return checked if current is None else {k: checked[k] for k in changes}
        if current is None:
            raise not_found("This no longer exists.")
        if kind == "provider":
            _allow_only(changes, _PROVIDER_FIELDS)
            provider = ProviderUpdateRequest.model_validate(changes).model_dump(exclude_unset=True)
            return {k: v.strip() if isinstance(v, str) else v for k, v in provider.items()}
        if kind == "tool":
            _allow_only(changes, _TOOL_FIELDS)
            return ToolUpdateRequest.model_validate(changes).model_dump(exclude_unset=True)
        if kind == "settings":
            _allow_only(changes, _SETTINGS)
            settings = SystemSettingsUpdateRequest.model_validate(changes)
            return settings.model_dump(mode="json", exclude_unset=True)
        _allow_only(changes, ("enabled",))
        if changes.get("enabled") is not False:
            raise validation_error(
                f"This can only be turned off here. Review it and turn it on on the "
                f"{_REVIEWED[kind]} page."
            )
        return {"enabled": False}

    def _check_agent(self, person: Principal, current: Fields | None, changes: Fields) -> Fields:
        extra = ("slug",) if current is None else ("state",)
        _allow_only(changes, (*PLAIN_AGENT_FIELDS, "tools", "skills", *extra))
        checked = dict(changes)
        for name in ("tools", "skills"):
            if name in changes:
                checked[name] = _names(changes[name])
        old = current or {"tools": [], "skills": []}
        self._new_grants(old, checked)
        missing = self._blueprints.missing_skills(
            [s for s in checked.get("skills", []) if s not in old["skills"]]
        )
        if missing:
            raise validation_error(f"Not turned on: {', '.join(missing)}. See the Skills page.")
        if "provider" in checked:
            self._provider_id(person, checked["provider"])
        if "state" in checked:
            checked["state"] = AgentDesiredState(checked["state"]).value

        if current is None:
            made = self._blueprint(checked)
            dump = made.blueprint.model_dump(mode="json")
            config = made.blueprint.intelligence
        else:
            dump = self._profile(current, checked).model_dump(mode="json")
            config = self._config(current, checked)
        for key in checked:
            if key in _PROFILE:
                value = dump[key]
                strip = key != "system_prompt" and isinstance(value, str)
                checked[key] = value.strip() if strip else value
            elif key in _PARAMETERS:
                checked[key] = dump["parameters"][key]
            elif key in _AGENT_SETTINGS:
                section, name = key.split(".")
                checked[key] = config.model_dump(mode="json")[section][name]
        if "" in (checked.get("name", "x"), checked.get("model", "x")):
            raise validation_error("Name and model cannot be empty.")
        return checked

    def _new_grants(self, current: Fields, changes: Fields) -> list[AgentPermissionInput]:
        added = [t for t in changes.get("tools", []) if t not in current["tools"]]
        missing: list[str] = []
        grants = self._blueprints.grants(added, missing)
        if missing or SKILL_TOOL_NAME in added:
            raise validation_error(" ".join(missing) or "This tool comes with the skills.")
        return grants

    def _provider_id(self, person: Principal, name: object) -> str:
        for provider in self._providers.list_providers(person):
            if provider.name == name:
                return provider.id
        raise not_found("No provider with that name. See system.providers.")

    @staticmethod
    def _config(current: Fields, changes: Fields) -> AgentIntelligenceConfig:
        config = AgentIntelligenceConfig().model_dump()
        for key, value in (current | changes).items():
            if key in _AGENT_SETTINGS:
                section, name = key.split(".")
                config[section][name] = value
        return AgentIntelligenceConfig.model_validate(config)

    @staticmethod
    def _profile(current: Fields, changes: Fields) -> AgentUpdateRequest:
        merged = current | changes
        return AgentUpdateRequest.model_validate(
            {k: changes[k] for k in _PROFILE if k in changes}
            | {"parameters": {k: merged[k] for k in _PARAMETERS}}
        )

    def _blueprint(self, fields: Fields) -> AgentImportRequest:
        plain = {k: v for k, v in fields.items() if k in (*_PROFILE, "provider", "tools", "skills")}
        parameters = AgentParameters.model_validate(
            {k: fields[k] for k in _PARAMETERS if k in fields}
        )
        blueprint = AgentBlueprint.model_validate(
            plain | {"parameters": parameters, "intelligence": self._config({}, fields)}
        )
        return AgentImportRequest(slug=fields.get("slug", ""), blueprint=blueprint)

    # ── What a person should notice ─────────────────────────────────────
    def notes(
        self, person: Principal, kind: str, before: Fields | None, after: Fields | None
    ) -> list[str]:
        """New access first, then other effects that the values alone do not make clear."""
        old, new = before or {}, after or {}
        notes: list[str] = []
        if kind == "agent":
            for name in new.get("tools", []):
                if name not in old.get("tools", []):
                    tool = self._tool(person, name)
                    risk = tool.risk_level.value if tool else "unknown"
                    notes.append(f"New access: {name} ({risk} risk).")
            notes += [
                f"New guide: {s}." for s in new.get("skills", []) if s not in old.get("skills", [])
            ]
        if kind == "tool" and new.get("enabled"):
            notes.append("New access: every agent that was given this tool can use it again.")
        ask = new.get("loop.ask_before")
        if ask and _ASK_ORDER.index(ask) < _ASK_ORDER.index(old.get("loop.ask_before", "medium")):
            notes.append("It asks you less often before it uses tools.")
        for key in ("loop.max_tokens_per_run", "loop.max_tokens_per_day", "daily_token_limit"):
            if key in new and key in old and old[key] and (not new[key] or new[key] > old[key]):
                notes.append("Allows more token use.")
                break
        if new.get("provider"):
            notes.append(f"Its chats and memories are sent to {new['provider']}.")
        if new.get("state") == "running":
            notes.append("It can then take tasks and use tokens.")
        if new.get("state") in ("stopped", "disabled") or kind == "restart":
            notes.append("Its running tasks are cancelled.")
        if kind == "agent" and before is None:
            notes.append("It is created stopped.")
        if kind == "test":
            notes.append("Uses tokens. The agent works on this task for real, with its tools.")
        if kind == "provider" and new.get("enabled") is False:
            notes.append("Agents that use it, and maybe this chat, stop answering.")
        if "log_retention_days" in new and new["log_retention_days"] < old["log_retention_days"]:
            notes.append("Older logs are deleted for good. Undo does not bring them back.")
        if new.get("session_idle_minutes", 0) > old.get("session_idle_minutes", 10**9):
            notes.append("People stay signed in longer.")
        if kind in _REVIEWED:
            notes.append(f"Turn it on again on the {_REVIEWED[kind]} page.")
        return notes

    # ── Writing ─────────────────────────────────────────────────────────
    async def write(
        self, person: Principal, kind: str, target_id: str, changes: Fields | None
    ) -> tuple[str, Fields]:
        """Apply. None removes the target. Returns its ID and values to add to the record."""
        current = self.read(person, kind, target_id)
        if changes is None:
            self._remove(person, kind, target_id, current)
            return target_id, {}
        changes = self.check(person, kind, current, changes)
        if kind == "agent":
            return await self._write_agent(person, target_id, current, changes), {}
        if kind == "restart":
            await self._agents.restart_agent(person, target_id)
        elif kind == "test":
            run = self._runs.create_run(
                person,
                target_id,
                RunCreateRequest(input_text=changes["message"]),
                even_if_stopped=True,
            )
            return target_id, {"run_id": run.id}
        elif kind == "provider":
            self._providers.update_provider(
                person, target_id, ProviderUpdateRequest.model_validate(changes)
            )
        elif kind == "tool":
            tool = self._tool(person, target_id)
            assert tool is not None
            self._extensions.update_tool(person, tool.id, ToolUpdateRequest.model_validate(changes))
        elif kind == "plugin":
            self._extensions.set_plugin_enabled(person, target_id, False)
        elif kind == "mcp_server":
            self._extensions.disconnect_mcp_server(person, target_id)
        elif kind == "skill":
            self._skills.disable(person, target_id)
        elif kind == "memory":
            agent_id, _, memory_id = target_id.partition("/")
            if current is None:
                entry = self._core.store_memory(
                    person, agent_id, MemoryCreateRequest.model_validate(changes)
                )
                return f"{agent_id}/{entry.id}", {}
            self._core.update_memory(
                person, agent_id, memory_id, MemoryUpdateRequest.model_validate(changes)
            )
        else:
            self._system.update_settings(
                person, SystemSettingsUpdateRequest.model_validate(changes)
            )
        return target_id, {}

    def _remove(self, person: Principal, kind: str, target_id: str, current: Fields | None) -> None:
        if current is None:
            raise not_found("This no longer exists.")
        if kind == "memory":
            agent_id, _, memory_id = target_id.partition("/")
            self._core.delete_memory(person, agent_id, memory_id)
        elif kind == "agent":  # only when its creation is undone
            if self._runs.list_runs(person, target_id):
                raise conflict("This agent already has tasks. Delete it on its own page.")
            self._agents.delete_agent(person, target_id)
        else:
            raise validation_error("This cannot be removed here.")

    async def _write_agent(
        self, person: Principal, agent_id: str, current: Fields | None, changes: Fields
    ) -> str:
        if current is None:
            return self._blueprints.import_agent(person, self._blueprint(changes)).agent.id
        if any(k in (*_PROFILE, *_PARAMETERS, "provider") for k in changes):
            payload = self._profile(current, changes)
            if "provider" in changes:
                payload.provider_id = self._provider_id(person, changes["provider"])
            self._agents.update_agent(person, agent_id, payload)
        if any(k in _AGENT_SETTINGS for k in changes):
            self._core.update_intelligence(
                person,
                agent_id,
                AgentIntelligenceUpdateRequest(config=self._config(current, changes)),
            )
        if "tools" in changes:
            removed = set(current["tools"]) - set(changes["tools"])
            kept = [
                AgentPermissionInput.model_validate(p.model_dump())
                for p in self._agents.list_permissions(person, agent_id)
                if not (p.scope_type is PermissionScopeType.TOOL and p.resource_id in removed)
            ]
            grants = {(g.scope_type, g.resource_id): g for g in kept}
            grants |= {(g.scope_type, g.resource_id): g for g in self._new_grants(current, changes)}
            self._agents.replace_permissions(person, agent_id, list(grants.values()))
        if "skills" in changes:
            self._skills.set_agent_skills(person, agent_id, changes["skills"])
        if "state" in changes:
            await self._set_state(person, agent_id, current["state"], changes["state"])
        return agent_id

    async def _set_state(self, person: Principal, agent_id: str, old: str, new: str) -> None:
        if new == AgentDesiredState.DISABLED:
            await self._agents.disable_agent(person, agent_id)
            return
        if old == AgentDesiredState.DISABLED:
            self._agents.enable_agent(person, agent_id)
        if new == AgentDesiredState.RUNNING:
            await self._agents.start_agent(person, agent_id)
        elif old == AgentDesiredState.RUNNING:
            await self._agents.stop_agent(person, agent_id)
