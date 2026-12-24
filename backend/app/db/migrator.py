"""Versioned SQLite migration runner with SHA-256 checksum verification."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
from pathlib import Path

from app.db.connection import Database, utc_now_iso

_MIGRATION_PATTERN = re.compile(r"^(\d+)_([a-z0-9_]+)\.sql$")

DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def _ensure_migrations_table(db: Database) -> None:
    with db.write() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                checksum TEXT NOT NULL,
                applied_at TEXT NOT NULL
            );
            """
        )


def _discover_migrations(migrations_dir: Path) -> list[tuple[int, str, Path]]:
    found: list[tuple[int, str, Path]] = []
    if not migrations_dir.is_dir():
        return found
    for entry in sorted(migrations_dir.iterdir()):
        if not entry.is_file():
            continue
        match = _MIGRATION_PATTERN.match(entry.name)
        if not match:
            continue
        version = int(match.group(1))
        name = entry.stem
        found.append((version, name, entry))
    found.sort(key=lambda item: item[0])
    return found


def apply_migrations(
    db: Database,
    migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
    *,
    backups_dir: Path | None = None,
) -> list[str]:
    """Apply pending SQL migrations in deterministic version order.

    With ``backups_dir``, an existing database is copied there first. If the copy fails, so
    does the call, and the database is left as it was.

    Raises RuntimeError if an already-applied migration file was modified.
    """
    _ensure_migrations_table(db)
    applied_rows = db.fetch_all("SELECT version, name, checksum FROM schema_migrations;")
    applied: dict[int, tuple[str, str]] = {
        int(row["version"]): (str(row["name"]), str(row["checksum"])) for row in applied_rows
    }

    migrations = _discover_migrations(migrations_dir)
    if backups_dir is not None and applied and any(m[0] not in applied for m in migrations):
        stamp = utc_now_iso().replace(":", "-").replace(".", "-")
        backup = backups_dir / f"pre-update-{stamp}.db"
        db.backup_to(backup)
        with contextlib.suppress(OSError):
            os.chmod(backup, 0o600)

    newly_applied: list[str] = []
    for version, name, path in migrations:
        sql = path.read_text(encoding="utf-8")
        checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()

        if version in applied:
            existing_name, existing_checksum = applied[version]
            if existing_name != name or existing_checksum != checksum:
                raise RuntimeError(f"Migration checksum mismatch for version {version} ({name}).")
            continue

        with db.write() as conn:
            conn.executescript(sql)
            conn.execute(
                """
                INSERT INTO schema_migrations (version, name, checksum, applied_at)
                VALUES (?, ?, ?, ?);
                """,
                (version, name, checksum, utc_now_iso()),
            )
        newly_applied.append(name)

    return newly_applied
