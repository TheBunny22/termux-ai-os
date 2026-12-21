"""SQLite repository for provider configs and strictly isolated encrypted secrets."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from app.db.connection import Database, utc_now_iso


class ProviderRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def list_providers(self) -> list[sqlite3.Row]:
        """Return non-secret metadata joined only with masked hint/update timestamp."""
        return self._db.fetch_all(
            """
            SELECT
                p.*,
                CASE WHEN s.provider_id IS NOT NULL THEN 1 ELSE 0 END AS has_secret,
                s.masked_hint,
                s.updated_at AS secret_updated_at
            FROM provider_configs p
            LEFT JOIN provider_secrets s ON s.provider_id = p.id
            ORDER BY p.created_at ASC;
            """
        )

    def get_provider(self, provider_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            """
            SELECT
                p.*,
                CASE WHEN s.provider_id IS NOT NULL THEN 1 ELSE 0 END AS has_secret,
                s.masked_hint,
                s.updated_at AS secret_updated_at
            FROM provider_configs p
            LEFT JOIN provider_secrets s ON s.provider_id = p.id
            WHERE p.id = ?;
            """,
            (provider_id,),
        )

    def get_by_name(self, name: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT id FROM provider_configs WHERE name = ?;", (name,))

    def create_provider(
        self,
        *,
        name: str,
        provider_type: str,
        base_url: str,
        default_model: str | None,
        enabled: bool,
        options: dict[str, Any],
    ) -> sqlite3.Row:
        provider_id = str(uuid.uuid4())
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO provider_configs (
                id, name, provider_type, base_url, default_model, enabled,
                options_json, last_test_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'untested', ?, ?);
            """,
            (
                provider_id,
                name,
                provider_type,
                base_url,
                default_model,
                1 if enabled else 0,
                json.dumps(options),
                now,
                now,
            ),
        )
        row = self.get_provider(provider_id)
        assert row is not None
        return row

    def update_provider(
        self,
        provider_id: str,
        *,
        name: str,
        base_url: str,
        default_model: str | None,
        enabled: bool,
        options: dict[str, Any],
    ) -> sqlite3.Row | None:
        self._db.execute(
            """
            UPDATE provider_configs
            SET name = ?, base_url = ?, default_model = ?, enabled = ?,
                options_json = ?, updated_at = ?
            WHERE id = ?;
            """,
            (
                name,
                base_url,
                default_model,
                1 if enabled else 0,
                json.dumps(options),
                utc_now_iso(),
                provider_id,
            ),
        )
        return self.get_provider(provider_id)

    def delete_provider(self, provider_id: str) -> bool:
        with self._db.write() as conn:
            cur = conn.execute("DELETE FROM provider_configs WHERE id = ?;", (provider_id,))
            return cur.rowcount > 0

    def upsert_secret(
        self,
        provider_id: str,
        ciphertext: bytes,
        nonce: bytes,
        key_version: int,
        masked_hint: str,
    ) -> None:
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO provider_secrets (
                provider_id, ciphertext, nonce, key_version, masked_hint, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(provider_id) DO UPDATE SET
                ciphertext = excluded.ciphertext,
                nonce = excluded.nonce,
                key_version = excluded.key_version,
                masked_hint = excluded.masked_hint,
                updated_at = excluded.updated_at;
            """,
            (provider_id, ciphertext, nonce, key_version, masked_hint, now),
        )

    def delete_secret(self, provider_id: str) -> bool:
        with self._db.write() as conn:
            cur = conn.execute(
                "DELETE FROM provider_secrets WHERE provider_id = ?;",
                (provider_id,),
            )
            return cur.rowcount > 0

    def get_encrypted_secret(self, provider_id: str) -> sqlite3.Row | None:
        """Internal vault access only — never return directly from API layers."""
        return self._db.fetch_one(
            "SELECT * FROM provider_secrets WHERE provider_id = ?;",
            (provider_id,),
        )

    def update_test_result(
        self,
        provider_id: str,
        *,
        status: str,
        error: str | None,
    ) -> None:
        now = utc_now_iso()
        self._db.execute(
            """
            UPDATE provider_configs
            SET last_test_status = ?, last_test_at = ?, last_test_error = ?, updated_at = ?
            WHERE id = ?;
            """,
            (status, now, error, now, provider_id),
        )

    def count_providers(self) -> tuple[int, int]:
        total_row = self._db.fetch_one("SELECT COUNT(*) AS cnt FROM provider_configs;")
        conf_row = self._db.fetch_one("SELECT COUNT(*) AS cnt FROM provider_secrets;")
        return (int(total_row["cnt"]) if total_row else 0, int(conf_row["cnt"]) if conf_row else 0)
