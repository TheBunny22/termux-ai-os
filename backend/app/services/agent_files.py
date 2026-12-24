"""Files in an agent's own workspace folder, for people. Agents use the workspace tools."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

from app.config import Settings
from app.db.repositories.agents import AgentRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import UserRole
from app.domain.errors import AppError, not_found, validation_error
from app.schemas.schedules import AgentFileResponse
from app.security.path_guard import resolve_within_root
from app.security.rbac import require_role
from app.services.agent_access import require_agent
from app.services.principal import Principal
from app.tools.builtins.workspace import MAX_FILE_BYTES

_MAX_LISTED = 500


class AgentFileService:
    def __init__(
        self, settings: Settings, agent_repo: AgentRepository, system_repo: SystemRepository
    ) -> None:
        self._settings = settings
        self._agents = agent_repo
        self._system = system_repo

    def _workspace(self, principal: Principal, agent_id: str) -> Path:
        require_agent(self._agents, principal, agent_id)
        root = resolve_within_root(self._settings.workspaces_dir, agent_id)
        if root is None:
            raise not_found("Agent not found.")
        return root

    def _file(self, root: Path, path: str) -> Path:
        target = resolve_within_root(root, path)
        if target is None or target == root or len(path) > 400:
            raise validation_error("Choose a file name inside the agent's folder.")
        return target

    def list_files(self, principal: Principal, agent_id: str) -> list[AgentFileResponse]:
        require_role(principal.role, UserRole.VIEWER)
        root = self._workspace(principal, agent_id)
        found: list[AgentFileResponse] = []
        for path in sorted(root.rglob("*")) if root.is_dir() else []:
            if path.is_symlink() or not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            if resolve_within_root(root, relative) is None:
                continue
            info = path.stat()
            found.append(
                AgentFileResponse(
                    path=relative,
                    size_bytes=info.st_size,
                    modified_at=datetime.fromtimestamp(info.st_mtime, UTC).isoformat(),
                )
            )
            if len(found) == _MAX_LISTED:
                break
        return found

    def path_for_download(self, principal: Principal, agent_id: str, path: str) -> Path:
        require_role(principal.role, UserRole.VIEWER)
        target = self._file(self._workspace(principal, agent_id), path)
        if not target.is_file():
            raise not_found("File not found.")
        return target

    async def save(
        self, principal: Principal, agent_id: str, path: str, body: AsyncIterator[bytes]
    ) -> AgentFileResponse:
        """Store an upload. The limit is what the agent's own tools can read."""
        require_role(principal.role, UserRole.OPERATOR)
        root = self._workspace(principal, agent_id)
        target = self._file(root, path)
        content = bytearray()
        async for chunk in body:
            content += chunk
            if len(content) > MAX_FILE_BYTES:
                raise AppError(
                    "PAYLOAD_TOO_LARGE", "The file is larger than 1 MB.", status_code=413
                )
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        except OSError as exc:
            raise validation_error("The file could not be saved under this name.") from exc
        self._audit(principal, "agent.file_uploaded", agent_id, path)
        info = target.stat()
        return AgentFileResponse(
            path=target.relative_to(root).as_posix(),
            size_bytes=info.st_size,
            modified_at=datetime.fromtimestamp(info.st_mtime, UTC).isoformat(),
        )

    def delete(self, principal: Principal, agent_id: str, path: str) -> None:
        require_role(principal.role, UserRole.OPERATOR)
        target = self._file(self._workspace(principal, agent_id), path)
        if not target.is_file():
            raise not_found("File not found.")
        target.unlink()
        self._audit(principal, "agent.file_deleted", agent_id, path)

    def _audit(self, principal: Principal, action: str, agent_id: str, path: str) -> None:
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action=action,
            target_type="agent",
            target_id=agent_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
            metadata={"path": path},
        )
