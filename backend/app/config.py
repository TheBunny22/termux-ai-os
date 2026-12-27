"""Typed runtime configuration loaded safely from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
Environment = Literal["development", "test", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


def default_data_dir() -> Path:
    """Default mutable data directory inside user home (never shared /sdcard)."""
    return Path.home() / ".local" / "share" / "termux-ai-os"


def default_frontend_dist_dir() -> Path:
    """Default compiled Vite output directory relative to repository root."""
    return Path(__file__).resolve().parents[2] / "frontend" / "dist"


class Settings(BaseSettings):
    """Control-plane settings validated via Pydantic v2."""

    model_config = SettingsConfigDict(
        env_prefix="TERMUX_AI_OS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    env: Environment = "development"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    allow_non_loopback: bool = False
    log_level: LogLevel = "INFO"
    data_dir: Path | None = None
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    serve_frontend: bool = True
    frontend_dist_dir: Path | None = None

    # Security & auth configuration (secrets supplied via env only, never defaults)
    master_key: str | None = None
    bootstrap_token: str | None = None
    cookie_secure: bool = False
    session_ttl_hours: int = Field(default=24, ge=1, le=720)
    session_idle_minutes: int = Field(default=120, ge=5, le=1440)
    login_max_attempts: int = Field(default=5, ge=3, le=20)
    allow_private_urls: bool = False

    # Inbound MCP server (disabled by default; read-only Tier 1 tools only)
    mcp_server_enabled: bool = False
    mcp_rate_limit_per_min: int = Field(default=60, ge=5, le=600)
    mcp_allowed_origins: str = ""
    mcp_tool_timeout_sec: float = Field(default=15.0, ge=1.0, le=60.0)

    # Developer Mode (Tier 2 MCP tools; OFF by default, env-only, auto-expires)
    dev_mode: bool = False
    dev_mode_ttl_minutes: int = Field(default=60, ge=1, le=240)
    dev_branch: str = "ai-dev"
    dev_project_root: Path | None = None
    oauth_issuer: str | None = None
    mcp_static_token: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "TERMUX_AI_OS_MCP_STATIC_TOKEN",
            "TERMUX_AI_OS_MCP_TOKEN",
        ),
    )

    # Public web research tools (read-only, SSRF-guarded)
    web_search_provider: Literal["duckduckgo", "tavily", "brave", "searxng"] = "duckduckgo"
    web_search_api_key: str | None = None
    web_search_base_url: str | None = None
    web_search_timeout_sec: float = Field(default=20.0, ge=2.0, le=60.0)
    web_search_rate_limit_per_min: int = Field(default=20, ge=1, le=120)
    github_token: str | None = None

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Host must not be empty.")
        return cleaned

    @field_validator("log_level", mode="before")
    @classmethod
    def normalize_log_level(cls, value: object) -> object:
        if isinstance(value, str):
            return value.upper().strip()
        return value

    @model_validator(mode="after")
    def enforce_loopback_policy(self) -> Settings:
        if self.host.lower() not in LOOPBACK_HOSTS and not self.allow_non_loopback:
            raise ValueError(
                "Binding to a non-loopback host requires TERMUX_AI_OS_ALLOW_NON_LOOPBACK=true."
            )
        return self

    @property
    def resolved_data_dir(self) -> Path:
        return (self.data_dir or default_data_dir()).expanduser()

    @property
    def db_path(self) -> Path:
        return self.resolved_data_dir / "db" / "termux_ai_os.db"

    @property
    def secrets_dir(self) -> Path:
        return self.resolved_data_dir / "secrets"

    @property
    def plugins_dir(self) -> Path:
        return self.resolved_data_dir / "plugins"

    @property
    def skills_dir(self) -> Path:
        return self.resolved_data_dir / "skills"

    @property
    def workspaces_dir(self) -> Path:
        return self.resolved_data_dir / "workspaces" / "agents"

    @property
    def logs_dir(self) -> Path:
        return self.resolved_data_dir / "logs"

    @property
    def backups_dir(self) -> Path:
        return self.resolved_data_dir / "backups"

    @property
    def resolved_frontend_dist_dir(self) -> Path:
        return (self.frontend_dist_dir or default_frontend_dist_dir()).expanduser()

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def mcp_allowed_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.mcp_allowed_origins.split(",") if origin.strip()]

    @property
    def is_loopback(self) -> bool:
        return self.host.lower() in LOOPBACK_HOSTS


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings instance; tests may clear cache or inject custom Settings."""
    return Settings()
