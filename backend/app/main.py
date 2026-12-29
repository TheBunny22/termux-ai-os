"""FastAPI application factory wiring SQLite, security, services, and routers."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response

from app.api.error_handlers import register_error_handlers
from app.api.mcp import router as inbound_mcp_router
from app.api.mcp.dev_guard import DevModeState
from app.api.mcp.oauth import router as oauth_router
from app.api.middleware import RequestContextMiddleware
from app.api.rest.agent_core import profiles_router as execution_profiles_router
from app.api.rest.agent_core import router as agent_core_router
from app.api.rest.agent_setup import router as agent_setup_router
from app.api.rest.agent_setup import templates_router
from app.api.rest.agents import router as agents_router
from app.api.rest.approvals import router as approvals_router
from app.api.rest.auth import router as auth_router
from app.api.rest.browser import router as browser_router
from app.api.rest.control import router as control_router
from app.api.rest.conversations import router as conversations_router
from app.api.rest.extensions import mcp_router, plugins_router, tools_router
from app.api.rest.health import router as health_router
from app.api.rest.providers import router as providers_router
from app.api.rest.runs import router as runs_router
from app.api.rest.skills import agent_skills_router
from app.api.rest.skills import router as skills_router
from app.api.rest.system import router as system_router
from app.api.rpc.dispatcher import router as rpc_router
from app.api.ws.gateway import router as ws_router
from app.api.ws.registry import WsConnectionRegistry
from app.api.ws.tickets import WsTicketStore
from app.config import Settings, get_settings
from app.db.connection import Database
from app.db.migrator import apply_migrations
from app.db.repositories.agent_core import AgentCoreRepository
from app.db.repositories.agents import AgentRepository
from app.db.repositories.auth import AuthRepository
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.extensions import ExtensionRepository
from app.db.repositories.providers import ProviderRepository
from app.db.repositories.runs import RunRepository
from app.db.repositories.schedules import ScheduleRepository
from app.db.repositories.skills import SkillRepository
from app.db.repositories.system import SystemRepository
from app.db.repositories.system_actions import SystemActionRepository
from app.db.repositories.templates import TemplateRepository
from app.events.bus import EventBus
from app.logging_config import configure_logging
from app.mcp.manager import McpManager
from app.runtime.supervisor import ProcessSupervisor
from app.schemas.system import SystemSettingsResponse
from app.security.path_guard import resolve_within_root
from app.security.secret_store import SecretStore
from app.security.vault import SecretVault
from app.services.agent_core_service import AgentCoreService
from app.services.agent_files import AgentFileService
from app.services.agent_service import AgentService
from app.services.approvals import ApprovalService
from app.services.auth_service import AuthService
from app.services.blueprint_service import BlueprintService
from app.services.conversation_service import ConversationService
from app.services.doc_search import DocSearch
from app.services.extension_service import ExtensionService
from app.services.health_service import HealthService
from app.services.memory_embedder import MemoryEmbedder
from app.services.provider_service import ProviderService
from app.services.run_service import RunService
from app.services.schedule_service import ScheduleService
from app.services.search_settings import SearchSettings
from app.services.skill_service import SkillService
from app.services.system_action_service import SystemActionService
from app.services.system_agent_service import SystemAgentService
from app.services.system_service import SystemService
from app.services.system_targets import SystemTargets
from app.tools.builtins.delegation import get_delegation_tools
from app.tools.builtins.media import get_media_tools
from app.tools.builtins.memory import get_memory_tools
from app.tools.builtins.research import get_research_tools
from app.tools.builtins.skills import get_skill_tools
from app.tools.builtins.system import get_system_tools
from app.tools.builtins.system_changes import get_system_change_tools
from app.tools.builtins.video_studio import get_video_studio_tools
from app.tools.builtins.workspace import get_builtin_tools
from app.tools.executor import ToolExecutor
from app.tools.registry import ToolRegistry

logger = logging.getLogger("app.main")

_PLUGIN_LOAD_WAIT_SEC = 15.0


def _mount_frontend(app: FastAPI, dist_dir: Path) -> None:
    """Serve compiled frontend/dist safely without masking /api/* 404s."""
    index_file = dist_dir / "index.html"
    if not index_file.is_file():
        return

    @app.get("/", include_in_schema=False)
    async def serve_root() -> Response:
        return FileResponse(index_file, headers={"Cache-Control": "no-store"})

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> Response:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found.")
        if full_path == "mcp" or full_path.startswith("mcp/"):
            raise HTTPException(status_code=404, detail="MCP endpoint not enabled.")

        resolved = resolve_within_root(dist_dir, full_path)
        if resolved is not None and resolved.is_file():
            headers = (
                {"Cache-Control": "public, max-age=31536000, immutable"}
                if full_path.startswith("assets/")
                else None
            )
            return FileResponse(resolved, headers=headers)

        # Missing hashed JS/CSS chunks must 404, never return index.html with 200.
        if full_path.startswith("assets/"):
            raise HTTPException(status_code=404, detail="Asset not found.")

        return FileResponse(index_file, headers={"Cache-Control": "no-store"})


async def _prune_logs_daily(system_repo: SystemRepository) -> None:
    """Apply the log_retention_days setting at startup and once a day after that."""
    while True:
        try:
            settings = SystemSettingsResponse.model_validate(system_repo.get_all_settings())
            system_repo.prune_logs(settings.log_retention_days)
        except Exception as exc:
            logger.warning("Log pruning failed: %s.", type(exc).__name__)
        await asyncio.sleep(24 * 60 * 60)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create a configured FastAPI control-plane instance."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    db = Database(resolved_settings.db_path)
    apply_migrations(db, backups_dir=resolved_settings.backups_dir)

    vault = SecretVault(
        secrets_dir=resolved_settings.secrets_dir,
        env_master_key=resolved_settings.master_key,
    )

    auth_repo = AuthRepository(db)
    provider_repo = ProviderRepository(db)
    agent_repo = AgentRepository(db)
    ext_repo = ExtensionRepository(db)
    system_repo = SystemRepository(db)
    runs_repo = RunRepository(db)
    agent_core_repo = AgentCoreRepository(db)

    event_bus = EventBus()
    ws_tickets = WsTicketStore()
    ws_registry = WsConnectionRegistry()

    auth_service = AuthService(
        resolved_settings,
        auth_repo,
        system_repo,
        on_revoke_session=ws_registry.revoke_session,
        on_revoke_token=ws_registry.revoke_token,
        on_revoke_user_other_sessions=ws_registry.revoke_user_other_sessions,
    )

    tool_registry = ToolRegistry(db)
    for definition, handler in get_builtin_tools():
        tool_registry.register(definition, handler)
    for definition, handler in get_media_tools():
        tool_registry.register(definition, handler)
    for definition, handler in get_video_studio_tools():
        tool_registry.register(definition, handler)
    tool_executor = ToolExecutor(
        resolved_settings,
        tool_registry,
        agent_repo,
        ext_repo,
        system_repo,
        event_bus=event_bus,
        refresh_principal=auth_service.refresh_principal,
    )
    secret_store = SecretStore(db, vault)
    search_settings = SearchSettings(resolved_settings, system_repo, secret_store)
    for definition, handler in get_research_tools(resolved_settings, search_settings.current):
        tool_registry.register(definition, handler)
    mcp_manager = McpManager(resolved_settings, db, ext_repo, tool_registry, secret_store)

    health_service = HealthService(resolved_settings)
    provider_service = ProviderService(resolved_settings, provider_repo, system_repo, vault)
    supervisor = ProcessSupervisor(resolved_settings, agent_repo, system_repo, event_bus=event_bus)
    ext_service = ExtensionService(
        resolved_settings,
        ext_repo,
        system_repo,
        tool_registry,
        tool_executor,
        mcp_manager,
    )
    agent_core_service = AgentCoreService(
        agent_core_repo,
        agent_repo,
        system_repo,
        MemoryEmbedder(agent_core_repo, agent_repo, provider_service),
    )
    for definition, handler in get_memory_tools(agent_core_service):
        tool_registry.register(definition, handler)
    skill_repo = SkillRepository(db)
    skill_service = SkillService(resolved_settings, skill_repo, agent_repo, system_repo)
    skill_service.sync()
    for definition, handler in get_skill_tools(skill_service):
        tool_registry.register(definition, handler)
    conversation_service = ConversationService(
        ConversationRepository(db), agent_repo, provider_service, system_repo
    )
    approval_service = ApprovalService(system_repo, event_bus, agent_repo)
    run_service = RunService(
        runs_repo,
        agent_repo,
        provider_repo,
        provider_service,
        system_repo,
        event_bus,
        conversation_service,
        ext_repo=ext_repo,
        tool_registry=tool_registry,
        tool_executor=tool_executor,
        agent_core=agent_core_service,
        skills=skill_service,
        approvals=approval_service,
    )
    for definition, handler in get_delegation_tools(run_service):
        tool_registry.register(definition, handler)
    agent_service = AgentService(
        resolved_settings,
        agent_repo,
        provider_repo,
        system_repo,
        supervisor,
        run_service.cancel_agent_runs,
    )
    blueprint_service = BlueprintService(
        TemplateRepository(db),
        agent_repo,
        provider_repo,
        ext_repo,
        skill_repo,
        system_repo,
        agent_service,
        agent_core_service,
        skill_service,
    )
    schedule_service = ScheduleService(ScheduleRepository(db), agent_repo, system_repo, run_service)
    system_service = SystemService(
        resolved_settings,
        db,
        system_repo,
        agent_repo,
        provider_repo,
        ext_repo,
    )
    for definition, handler in get_system_tools(
        system=system_service,
        agents=agent_service,
        core=agent_core_service,
        runs=run_service,
        providers=provider_service,
        extensions=ext_service,
        skills=skill_service,
        schedules=schedule_service,
        docs=DocSearch(),
    ):
        tool_registry.register(definition, handler)
    system_targets = SystemTargets(
        agents=agent_service,
        blueprints=blueprint_service,
        core=agent_core_service,
        runs=run_service,
        providers=provider_service,
        extensions=ext_service,
        skills=skill_service,
        system=system_service,
    )
    system_action_service = SystemActionService(
        SystemActionRepository(db), system_targets, agent_repo, system_repo, event_bus
    )
    for definition, handler in get_system_change_tools(
        actions=system_action_service,
        targets=system_targets,
        agents=agent_service,
        core=agent_core_service,
        providers=provider_service,
        extensions=ext_service,
        skills=skill_service,
    ):
        tool_registry.register(definition, handler)
    system_agent_service = SystemAgentService(
        agent_repo,
        provider_repo,
        agent_core_repo,
        skill_repo,
        system_repo,
        agent_service,
        run_service,
    )
    system_agent_service.sync()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if not resolved_settings.is_loopback:
            logger.warning(
                "Server configured for non-loopback host '%s'. Use TLS/VPN and auth.",
                resolved_settings.host,
            )
        if (
            auth_service.needs_setup()
            and auth_service.bootstrap_token
            and resolved_settings.env != "test"
        ):
            print(
                "[termux-ai-os] Initial setup required. "
                f"One-time bootstrap token: {auth_service.bootstrap_token}",
                flush=True,
            )
        run_service.reconcile_orphaned_runs()
        # Plugins are ready before the first request, but a hanging one cannot block the start.
        plugin_task = asyncio.create_task(asyncio.to_thread(ext_service.load_enabled_plugins))
        await asyncio.wait({plugin_task}, timeout=_PLUGIN_LOAD_WAIT_SEC)
        await supervisor.start()
        background = [
            plugin_task,
            asyncio.create_task(_prune_logs_daily(system_repo)),
            asyncio.create_task(mcp_manager.reconnect_enabled()),
            asyncio.create_task(schedule_service.run_forever()),
        ]
        try:
            yield
        finally:
            for task in background:
                task.cancel()
            await run_service.shutdown()
            await supervisor.shutdown()

    application = FastAPI(
        title="Termux AI OS Control Plane",
        version="0.5.0",
        docs_url="/api/docs" if resolved_settings.env != "production" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if resolved_settings.env != "production" else None,
        lifespan=lifespan,
    )

    application.state.settings = resolved_settings
    application.state.db = db
    application.state.event_bus = event_bus
    application.state.ws_tickets = ws_tickets
    application.state.ws_registry = ws_registry
    application.state.tool_registry = tool_registry
    application.state.tool_executor = tool_executor
    application.state.auth_repo = auth_repo
    application.state.dev_mode_state = DevModeState.from_settings(
        settings_enabled=resolved_settings.dev_mode,
        ttl_minutes=resolved_settings.dev_mode_ttl_minutes,
    )
    application.state.mcp_manager = mcp_manager
    application.state.supervisor = supervisor
    application.state.health_service = health_service
    application.state.auth_service = auth_service
    application.state.provider_service = provider_service
    application.state.agent_service = agent_service
    application.state.agent_core_service = agent_core_service
    application.state.extension_service = ext_service
    application.state.run_service = run_service
    application.state.blueprint_service = blueprint_service
    application.state.agent_file_service = AgentFileService(
        resolved_settings, agent_repo, system_repo
    )
    application.state.schedule_service = schedule_service
    application.state.secret_store = secret_store
    application.state.search_settings = search_settings
    application.state.approval_service = approval_service
    application.state.conversation_service = conversation_service
    application.state.skill_service = skill_service
    application.state.system_service = system_service
    application.state.system_action_service = system_action_service
    application.state.system_agent_service = system_agent_service

    application.add_middleware(RequestContextMiddleware)

    if resolved_settings.env == "development" and resolved_settings.cors_origin_list:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-Id", "Authorization"],
        )

    register_error_handlers(application)
    application.include_router(health_router, prefix="/api/v1")
    application.include_router(auth_router, prefix="/api/v1")
    application.include_router(providers_router, prefix="/api/v1")
    application.include_router(browser_router, prefix="/api/v1")
    application.include_router(control_router, prefix="/api/v1")
    application.include_router(agents_router, prefix="/api/v1")
    application.include_router(agent_setup_router, prefix="/api/v1")
    application.include_router(templates_router, prefix="/api/v1")
    application.include_router(execution_profiles_router, prefix="/api/v1")
    application.include_router(agent_core_router, prefix="/api/v1")
    application.include_router(runs_router, prefix="/api/v1")
    application.include_router(approvals_router, prefix="/api/v1")
    application.include_router(conversations_router, prefix="/api/v1")
    application.include_router(skills_router, prefix="/api/v1")
    application.include_router(agent_skills_router, prefix="/api/v1")
    application.include_router(plugins_router, prefix="/api/v1")
    application.include_router(mcp_router, prefix="/api/v1")
    application.include_router(tools_router, prefix="/api/v1")
    application.include_router(system_router, prefix="/api/v1")
    application.include_router(rpc_router, prefix="/api/v1")
    application.include_router(ws_router, prefix="/api/v1")

    if resolved_settings.mcp_server_enabled:
        application.include_router(inbound_mcp_router)
        application.include_router(oauth_router)

    if resolved_settings.serve_frontend:
        _mount_frontend(application, resolved_settings.resolved_frontend_dist_dir)

    return application


if __name__ == "__main__":
    import uvicorn

    _settings = get_settings()
    uvicorn.run(
        create_app,
        factory=True,
        host=_settings.host,
        port=_settings.port,
        reload=False,
        access_log=False,
    )
