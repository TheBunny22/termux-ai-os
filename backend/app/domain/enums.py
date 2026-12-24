"""Framework-independent domain enumerations matching docs/DATABASE_DESIGN.md."""

from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"


ROLE_RANK: dict[UserRole, int] = {
    UserRole.VIEWER: 1,
    UserRole.OPERATOR: 2,
    UserRole.ADMIN: 3,
}


class ProviderType(StrEnum):
    OPENAI = "openai"
    GEMINI = "gemini"
    OPENROUTER = "openrouter"
    DEEPSEEK = "deepseek"
    ANTHROPIC = "anthropic"
    NVIDIA = "nvidia"
    OPENCODE = "opencode"
    CUSTOM = "custom"
    LLAMACPP = "llamacpp"


class AgentLifecycleState(StrEnum):
    CREATED = "created"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    RESTARTING = "restarting"
    CRASHED = "crashed"
    ERROR = "error"
    DISABLED = "disabled"


class AgentDesiredState(StrEnum):
    RUNNING = "running"
    STOPPED = "stopped"
    DISABLED = "disabled"


class RestartPolicy(StrEnum):
    NEVER = "never"
    ON_FAILURE = "on_failure"
    ALWAYS = "always"


class PermissionScopeType(StrEnum):
    TOOL = "tool"
    PLUGIN = "plugin"
    MCP_SERVER = "mcp_server"
    WORKSPACE_PATH = "workspace_path"


class PermissionAction(StrEnum):
    INVOKE = "invoke"
    READ = "read"
    WRITE = "write"


class PluginStatus(StrEnum):
    DISCOVERED = "discovered"
    LOADED = "loaded"
    DISABLED = "disabled"
    ERROR = "error"


class McpTransport(StrEnum):
    STDIO = "stdio"
    HTTP = "http"


class McpStatus(StrEnum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"


class ToolSourceType(StrEnum):
    BUILTIN = "builtin"
    PLUGIN = "plugin"
    MCP = "mcp"


class ToolRiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class LogLevel(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class AuditOutcome(StrEnum):
    SUCCESS = "success"
    DENIED = "denied"
    FAILURE = "failure"
