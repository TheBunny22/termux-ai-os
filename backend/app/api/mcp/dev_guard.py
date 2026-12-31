"""Safety guards, TTL state, allowlist, and append-only audit log for Tier 2 MCP tools."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.domain.errors import policy_denied
from app.security.path_guard import resolve_within_root
from app.security.redaction import redact_mapping, redact_text
from app.services.principal import Principal

COMMAND_ALLOWLIST: frozenset[str] = frozenset(
    {"git", "python", "pytest", "ruff", "mypy", "node", "npm", "curl"}
)

_BLOCKED_NAMES: frozenset[str] = frozenset(
    {".env", "master.key", "id_rsa", "id_ed25519", "credentials.json", ".npmrc", ".netrc"}
)
_BLOCKED_SUFFIXES: tuple[str, ...] = (
    ".key",
    ".pem",
    ".p12",
    ".pfx",
    ".db",
    ".db-wal",
    ".db-shm",
    ".sqlite",
    ".sqlite3",
)
_BLOCKED_SEGMENTS: frozenset[str] = frozenset({"secrets", ".ssh", ".gnupg"})

# Dev tools must never modify auth, allowlist, dev-mode, or audit code.
_PROTECTED_WRITE_PREFIXES: tuple[str, ...] = (
    "backend/app/security/",
    "backend/app/api/dependencies.py",
    "backend/app/api/mcp/dev_guard.py",
    "backend/app/api/mcp/dev_tools.py",
    "backend/app/api/mcp/oauth.py",
    "backend/app/db/repositories/system.py",
)

_SAFE_ENV_KEYS: tuple[str, ...] = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")


def _env_dev_mode_flag() -> bool:
    """Support both DEV_MODE=true and TERMUX_AI_OS_DEV_MODE=true (env-only)."""
    raw = os.environ.get("DEV_MODE", "") or os.environ.get("TERMUX_AI_OS_DEV_MODE", "")
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class DevModeState:
    """Tracks whether Tier 2 Dev Mode is enabled and within its auto-expiry TTL."""

    enabled: bool
    ttl_seconds: float
    started_at: float = field(default_factory=time.monotonic)
    last_checkpoint: str | None = None

    @classmethod
    def from_settings(cls, *, settings_enabled: bool, ttl_minutes: int) -> DevModeState:
        return cls(
            enabled=bool(settings_enabled or _env_dev_mode_flag()),
            ttl_seconds=float(max(1, ttl_minutes) * 60),
        )

    def remaining_seconds(self) -> float:
        if not self.enabled:
            return 0.0
        return max(0.0, self.ttl_seconds - (time.monotonic() - self.started_at))

    def is_active(self) -> bool:
        return self.enabled and self.remaining_seconds() > 0.0


def _is_blocked_path(rel_posix: str) -> str | None:
    parts = [p.lower() for p in Path(rel_posix).parts]
    if not parts:
        return None
    name = parts[-1]
    if name in _BLOCKED_NAMES or name.startswith(".env."):
        return f"Access to sensitive file '{name}' is blocked."
    if name.endswith(_BLOCKED_SUFFIXES):
        return f"Access to key/database file '{name}' is blocked."
    if any(seg in _BLOCKED_SEGMENTS for seg in parts):
        return "Access to secrets/SSH directory is blocked."
    if "token" in name and name.endswith(".json"):
        return f"Access to token file '{name}' is blocked."
    return None


def resolve_project_path(root: Path, relative_path: str) -> tuple[Path, str]:
    """Resolve ``relative_path`` inside project ``root`` and block sensitive files."""
    if not relative_path or not relative_path.strip():
        raise policy_denied("Path must not be empty.")
    resolved_root = root.resolve()
    resolved = resolve_within_root(resolved_root, relative_path.strip())
    if resolved is None:
        raise policy_denied("Path escapes the project root directory.")
    rel_posix = resolved.relative_to(resolved_root).as_posix()
    reason = _is_blocked_path(rel_posix)
    if reason:
        raise policy_denied(reason)
    return resolved, rel_posix


def assert_writable_path(root: Path, relative_path: str) -> tuple[Path, str]:
    """Ensure ``relative_path`` is inside root, not sensitive, and not self-protected."""
    resolved, rel_posix = resolve_project_path(root, relative_path)
    for prefix in _PROTECTED_WRITE_PREFIXES:
        if rel_posix == prefix or rel_posix.startswith(prefix):
            raise policy_denied(
                f"Modifying protected security/dev-mode/audit path '{rel_posix}' is forbidden."
            )
    return resolved, rel_posix


def build_safe_env() -> dict[str, str]:
    env = {k: os.environ[k] for k in _SAFE_ENV_KEYS if k in os.environ}
    env["PYTHONUNBUFFERED"] = "1"
    return env


def append_dev_audit(
    audit_file: Path,
    principal: Principal,
    *,
    tool: str,
    outcome: str,
    details: dict[str, Any],
) -> None:
    """Append one redacted JSONL audit entry for every Tier 2 write or command."""
    audit_file.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "timestamp": datetime.now(UTC).isoformat(),
        "user_id": principal.user_id,
        "username": principal.username,
        "token_id": principal.token_id,
        "tool": tool,
        "outcome": outcome,
        "details": redact_mapping(details),
    }
    line = redact_text(json.dumps(entry, ensure_ascii=False)) + "\n"
    with audit_file.open("a", encoding="utf-8") as fh:
        fh.write(line)
