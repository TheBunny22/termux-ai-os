"""Unit tests for SQLite schema initialization, migrations, and integrity checks."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.db.connection import Database
from app.db.migrator import apply_migrations


def test_migrations_create_all_tables_idempotently(tmp_path: Path) -> None:
    db = Database(tmp_path / "db" / "test.db")
    applied = apply_migrations(db)
    assert applied == [
        "0001_initial",
        "0002_opencode_custom_providers",
        "0003_agent_core",
        "0004_skills",
        "0005_conversations",
        "0006_memory_vectors",
    ]

    second_run = apply_migrations(db)
    assert second_run == []

    fk_errors = db.fetch_all("PRAGMA foreign_key_check;")
    assert fk_errors == []

    rows = db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%';"
    )
    tables = {str(r["name"]) for r in rows}
    expected = {
        "schema_migrations",
        "users",
        "sessions",
        "api_tokens",
        "provider_configs",
        "provider_secrets",
        "agents",
        "agent_permissions",
        "agent_processes",
        "agent_runs",
        "agent_messages",
        "plugins",
        "mcp_servers",
        "registered_tools",
        "event_logs",
        "audit_logs",
        "system_settings",
        "metrics_snapshots",
        "skills",
        "agent_skills",
    }
    assert expected.issubset(tables)


def test_tampered_migration_checksum_fails_closed(tmp_path: Path) -> None:
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()
    mig_file = mig_dir / "0001_initial.sql"
    mig_file.write_text("CREATE TABLE sample (id TEXT PRIMARY KEY);", encoding="utf-8")

    db = Database(tmp_path / "db" / "test.db")
    apply_migrations(db, mig_dir)

    mig_file.write_text("CREATE TABLE sample (id TEXT PRIMARY KEY, extra TEXT);", encoding="utf-8")
    with pytest.raises(RuntimeError, match="checksum mismatch"):
        apply_migrations(db, mig_dir)
