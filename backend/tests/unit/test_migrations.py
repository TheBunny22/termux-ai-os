"""Unit tests for SQLite schema initialization, migrations, and integrity checks."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from app.db.connection import Database
from app.db.migrator import DEFAULT_MIGRATIONS_DIR, apply_migrations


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
        "0007_stored_secrets",
        "0008_templates_schedules",
        "0009_system_agent",
        "0010_system_actions",
        "0011_nvidia_provider",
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
        "system_actions",
    }
    assert expected.issubset(tables)


def test_adding_nvidia_keeps_providers_keys_and_agents(tmp_path: Path) -> None:
    old = tmp_path / "old"
    old.mkdir()
    for path in DEFAULT_MIGRATIONS_DIR.glob("*.sql"):
        if path.name < "0011":
            shutil.copy(path, old)
    db = Database(tmp_path / "test.db")
    apply_migrations(db, old)
    add = (
        "INSERT INTO provider_configs (id, name, provider_type, base_url, default_model, enabled,"
        " options_json, created_at, updated_at)"
        " VALUES (?, ?, ?, 'https://example.com/v1', 'm', 0, '{\"a\":1}', 't1', 't2');"
    )
    db.execute(add, ("p1", "Mine", "openrouter"))
    db.execute(
        "INSERT INTO provider_secrets (provider_id, ciphertext, nonce, masked_hint, updated_at)"
        " VALUES ('p1', X'0102', X'03', '...abcd', 't2');"
    )
    db.execute(
        "INSERT INTO agents (id, slug, name, provider_id, model, workspace_dir, created_at,"
        " updated_at) VALUES ('a1', 'a', 'A', 'p1', 'm', 'w', 't1', 't2');"
    )
    tables = ("provider_configs", "provider_secrets", "agents")

    def rows() -> list[list[tuple[object, ...]]]:
        return [[tuple(r) for r in db.fetch_all(f"SELECT * FROM {t};")] for t in tables]

    before = rows()
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(add, ("p2", "NVIDIA", "nvidia"))

    apply_migrations(db)

    assert rows() == before
    assert db.fetch_all("PRAGMA foreign_key_check;") == []
    db.execute(add, ("p2", "NVIDIA", "nvidia"))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(add, ("p3", "Other", "unknown"))
    db.execute("DELETE FROM provider_configs WHERE id = 'p1';")
    assert db.fetch_all("SELECT * FROM provider_secrets;") == []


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


def test_existing_database_is_backed_up_before_an_update(tmp_path: Path) -> None:
    old = tmp_path / "old"
    old.mkdir()
    for path in DEFAULT_MIGRATIONS_DIR.glob("000[1-4]_*.sql"):
        shutil.copy(path, old)
    db = Database(tmp_path / "test.db")
    backups = tmp_path / "backups"

    apply_migrations(db, old, backups_dir=backups)
    assert not backups.exists()  # A new database has nothing to save.

    # If the copy cannot be made, the update does not start.
    blocked = tmp_path / "blocked"
    blocked.write_text("a file, not a folder")
    with pytest.raises(OSError):
        apply_migrations(db, backups_dir=blocked)
    assert db.fetch_one("SELECT MAX(version) AS v FROM schema_migrations;")["v"] == 4  # type: ignore[index]

    newer = len(list(DEFAULT_MIGRATIONS_DIR.glob("*.sql"))) - 4
    assert len(apply_migrations(db, backups_dir=backups)) == newer
    apply_migrations(db, backups_dir=backups)
    [backup] = backups.iterdir()
    assert backup.name.startswith("pre-update-")

    # Restoring the older copy and updating it again gives a working database.
    db.restore_from(backup)
    assert len(apply_migrations(db)) == newer
    assert db.fetch_all("SELECT * FROM agent_conversations;") == []
