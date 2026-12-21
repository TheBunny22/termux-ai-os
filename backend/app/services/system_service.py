"""System overview, logs, audit trail, settings, and online SQLite backups."""

from __future__ import annotations

import contextlib
import json
import os
import platform
import shutil
import sqlite3
import sys
from datetime import UTC, datetime

from app.config import Settings
from app.db.connection import Database, utc_now_iso
from app.db.repositories.agents import AgentRepository
from app.db.repositories.extensions import ExtensionRepository
from app.db.repositories.providers import ProviderRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import AuditOutcome, LogLevel, UserRole
from app.domain.errors import AppError, not_found, policy_denied
from app.runtime.resources import (
    sample_host_memory_bytes,
    sample_load_average_1m,
    sample_self_rss_bytes,
)
from app.schemas.system import (
    AuditEntryResponse,
    BackupResponse,
    BackupRestoreResponse,
    LogEntryResponse,
    ReadinessResponse,
    SystemInfoResponse,
    SystemMetricsResponse,
    SystemOverviewResponse,
    SystemSettingsResponse,
    SystemSettingsUpdateRequest,
)
from app.security.path_guard import resolve_within_root
from app.security.rbac import require_role
from app.services.principal import Principal


def _log_from_row(row: sqlite3.Row) -> LogEntryResponse:
    return LogEntryResponse(
        id=int(row["id"]),
        level=LogLevel(str(row["level"])),
        category=str(row["category"]),
        agent_id=str(row["agent_id"]) if row["agent_id"] else None,
        run_id=str(row["run_id"]) if row["run_id"] else None,
        source=str(row["source"]),
        message=str(row["message"]),
        payload=dict(json.loads(str(row["payload_json"]))),
        created_at=str(row["created_at"]),
    )


def _audit_from_row(row: sqlite3.Row) -> AuditEntryResponse:
    return AuditEntryResponse(
        id=int(row["id"]),
        actor_type=str(row["actor_type"]),
        actor_id=str(row["actor_id"]) if row["actor_id"] else None,
        action=str(row["action"]),
        target_type=str(row["target_type"]),
        target_id=str(row["target_id"]) if row["target_id"] else None,
        outcome=AuditOutcome(str(row["outcome"])),
        request_id=str(row["request_id"]) if row["request_id"] else None,
        ip_address=str(row["ip_address"]) if row["ip_address"] else None,
        metadata=dict(json.loads(str(row["metadata_json"]))),
        created_at=str(row["created_at"]),
    )


class SystemService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        system_repo: SystemRepository,
        agent_repo: AgentRepository,
        provider_repo: ProviderRepository,
        ext_repo: ExtensionRepository,
    ) -> None:
        self._settings = settings
        self._db = db
        self._system = system_repo
        self._agents = agent_repo
        self._providers = provider_repo
        self._ext = ext_repo

    def get_readiness(self, principal: Principal) -> ReadinessResponse:
        require_role(principal.role, UserRole.VIEWER)
        db_ok = self._db.ping()
        row = self._db.fetch_one("SELECT COUNT(*) AS cnt FROM schema_migrations;")
        count = int(row["cnt"]) if row else 0
        return ReadinessResponse(
            status="ready" if db_ok else "degraded",
            database_ok=db_ok,
            migrations_applied=count,
            runtime_supervisor_status="running",
        )

    def get_overview(self, principal: Principal) -> SystemOverviewResponse:
        require_role(principal.role, UserRole.VIEWER)
        agents_total, agents_running, agents_error = self._agents.get_counts()
        providers_total, providers_configured = self._providers.count_providers()
        plugins_total, plugins_enabled = self._ext.count_plugins()
        mcp_total, mcp_connected = self._ext.count_mcp_servers()
        tools_total = self._ext.count_tools()
        recent_logs = [_log_from_row(r) for r in self._system.query_logs(limit=6)]
        return SystemOverviewResponse(
            agents_total=agents_total,
            agents_running=agents_running,
            agents_error=agents_error,
            providers_total=providers_total,
            providers_configured=providers_configured,
            plugins_total=plugins_total,
            plugins_enabled=plugins_enabled,
            mcp_servers_total=mcp_total,
            mcp_servers_connected=mcp_connected,
            tools_total=tools_total,
            recent_logs=recent_logs,
        )

    def get_info(self, principal: Principal) -> SystemInfoResponse:
        require_role(principal.role, UserRole.VIEWER)
        termux = "TERMUX_VERSION" in os.environ or "com.termux" in os.environ.get("PREFIX", "")
        return SystemInfoResponse(
            service="termux-ai-os",
            environment=self._settings.env,
            platform=platform.platform(),
            python_version=sys.version.split()[0],
            termux_detected=termux,
            sqlite_size_bytes=self._db.file_size_bytes(),
            bind_host=self._settings.host,
            bind_port=self._settings.port,
            runtime_execution_implemented=True,
        )

    def get_metrics(self, principal: Principal) -> SystemMetricsResponse:
        require_role(principal.role, UserRole.VIEWER)
        agents_total, agents_running, _ = self._agents.get_counts()
        disk_total: int | None = None
        disk_used: int | None = None
        try:
            usage = shutil.disk_usage(self._settings.resolved_data_dir)
            disk_total = usage.total
            disk_used = usage.used
        except OSError:
            pass
        mem_total, mem_used = sample_host_memory_bytes()
        return SystemMetricsResponse(
            sqlite_size_bytes=self._db.file_size_bytes(),
            agents_total=agents_total,
            agents_running=agents_running,
            active_runs=self._system.count_active_runs(),
            memory_total_bytes=mem_total,
            memory_used_bytes=mem_used,
            process_rss_bytes=sample_self_rss_bytes(),
            load_average_1m=sample_load_average_1m(),
            disk_total_bytes=disk_total,
            disk_used_bytes=disk_used,
            collected_at=utc_now_iso(),
        )

    def query_logs(
        self,
        principal: Principal,
        *,
        level: str | None = None,
        category: str | None = None,
        agent_id: str | None = None,
        run_id: str | None = None,
        query: str | None = None,
        before_id: int | None = None,
        limit: int = 50,
    ) -> list[LogEntryResponse]:
        require_role(principal.role, UserRole.VIEWER)
        rows = self._system.query_logs(
            level=level,
            category=category,
            agent_id=agent_id,
            run_id=run_id,
            query=query,
            before_id=before_id,
            limit=limit,
        )
        return [_log_from_row(r) for r in rows]

    def query_audit(
        self,
        principal: Principal,
        *,
        action: str | None = None,
        before_id: int | None = None,
        limit: int = 50,
    ) -> list[AuditEntryResponse]:
        require_role(principal.role, UserRole.ADMIN)
        rows = self._system.query_audit(action=action, before_id=before_id, limit=limit)
        return [_audit_from_row(r) for r in rows]

    def record_audit(
        self,
        principal: Principal,
        *,
        action: str,
        target_type: str,
        target_id: str | None,
        outcome: str,
        metadata: dict[str, object] | None = None,
    ) -> None:
        """Record a transport-level audit entry without exposing the repository layer."""
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            outcome=outcome,
            request_id=principal.request_id,
            ip_address=principal.ip_address,
            metadata=metadata,
        )

    def get_settings(self, principal: Principal) -> SystemSettingsResponse:
        require_role(principal.role, UserRole.VIEWER)
        raw = self._system.get_all_settings()
        return SystemSettingsResponse.model_validate(raw)

    def update_settings(
        self,
        principal: Principal,
        payload: SystemSettingsUpdateRequest,
    ) -> SystemSettingsResponse:
        require_role(principal.role, UserRole.ADMIN)
        current = self.get_settings(principal)
        merged = current.model_dump()
        for key, value in payload.model_dump(exclude_none=True).items():
            merged[key] = value
        validated = SystemSettingsResponse.model_validate(merged)
        for key, value in validated.model_dump(mode="json").items():
            self._system.upsert_setting(key, value, updated_by=principal.user_id)
        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="settings.updated",
            target_type="settings",
            target_id=None,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return validated

    def _check_sqlite_integrity(self, db_file: str) -> bool:
        conn = sqlite3.connect(db_file)
        try:
            check_row = conn.execute("PRAGMA integrity_check;").fetchone()
            return bool(check_row and str(check_row[0]).lower() == "ok")
        except sqlite3.Error:
            return False
        finally:
            conn.close()

    def list_backups(self, principal: Principal) -> list[BackupResponse]:
        require_role(principal.role, UserRole.VIEWER)
        backups_dir = self._settings.backups_dir
        if not backups_dir.is_dir():
            return []
        entries: list[BackupResponse] = []
        for path in sorted(
            (p for p in backups_dir.iterdir() if p.is_file() and p.suffix == ".db"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        ):
            stat_res = path.stat()
            created_iso = (
                datetime.fromtimestamp(stat_res.st_mtime, tz=UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[
                    :-3
                ]
                + "Z"
            )
            entries.append(
                BackupResponse(
                    filename=path.name,
                    size_bytes=stat_res.st_size,
                    integrity_ok=self._check_sqlite_integrity(str(path)),
                    created_at=created_iso,
                )
            )
        return entries

    def create_backup(self, principal: Principal) -> BackupResponse:
        require_role(principal.role, UserRole.ADMIN)
        now = utc_now_iso()
        stamp = now.replace(":", "-").replace(".", "-")
        filename = f"termux-ai-os-{stamp}.db"
        destination = self._settings.backups_dir / filename
        self._db.backup_to(destination)
        with contextlib.suppress(OSError):
            os.chmod(destination, 0o600)

        integrity_ok = self._check_sqlite_integrity(str(destination))

        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="system.backup_created",
            target_type="backup",
            target_id=filename,
            outcome="success" if integrity_ok else "failure",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return BackupResponse(
            filename=filename,
            size_bytes=destination.stat().st_size,
            integrity_ok=integrity_ok,
            created_at=now,
        )

    def restore_backup(self, principal: Principal, filename: str) -> BackupRestoreResponse:
        require_role(principal.role, UserRole.ADMIN)
        cleaned = filename.strip()
        if not cleaned or not cleaned.endswith(".db") or "/" in cleaned or "\\" in cleaned:
            raise policy_denied("Invalid backup filename.")
        source = resolve_within_root(self._settings.backups_dir, cleaned)
        if source is None:
            raise policy_denied("Backup path escapes allowed backups directory.")
        if not source.is_file():
            raise not_found("Backup file not found.")
        if not self._check_sqlite_integrity(str(source)):
            raise AppError(
                "CONFLICT",
                "Backup failed SQLite integrity check; refusing to restore.",
                status_code=409,
            )

        now = utc_now_iso()
        stamp = now.replace(":", "-").replace(".", "-")
        safety_name = f"pre-restore-{stamp}.db"
        safety_path = self._settings.backups_dir / safety_name
        self._db.backup_to(safety_path)
        with contextlib.suppress(OSError):
            os.chmod(safety_path, 0o600)

        self._db.restore_from(source)
        integrity_ok = self._check_sqlite_integrity(str(self._db.path))

        self._system.append_audit(
            actor_type=principal.audit_actor_type,
            actor_id=principal.user_id,
            action="system.backup_restored",
            target_type="backup",
            target_id=cleaned,
            outcome="success" if integrity_ok else "failure",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
            metadata={"safety_backup": safety_name},
        )
        return BackupRestoreResponse(
            restored_from=cleaned,
            safety_backup=safety_name,
            integrity_ok=integrity_ok,
            restored_at=now,
        )
