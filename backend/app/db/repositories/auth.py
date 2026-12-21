"""SQLite repository for users, sessions, and scoped API tokens."""

from __future__ import annotations

import json
import sqlite3
import uuid

from app.db.connection import Database, utc_now_iso
from app.domain.enums import UserRole


class AuthRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def count_users(self) -> int:
        row = self._db.fetch_one("SELECT COUNT(*) AS cnt FROM users;")
        return int(row["cnt"]) if row else 0

    def create_user(self, username: str, password_hash: str, role: UserRole) -> sqlite3.Row:
        user_id = str(uuid.uuid4())
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO users (
                id, username, password_hash, role, is_active,
                failed_login_count, locked_until, last_login_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 1, 0, NULL, NULL, ?, ?);
            """,
            (user_id, username.lower(), password_hash, role.value, now, now),
        )
        row = self.get_user_by_id(user_id)
        assert row is not None
        return row

    def get_user_by_username(self, username: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            "SELECT * FROM users WHERE username = ?;",
            (username.lower(),),
        )

    def get_user_by_id(self, user_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one("SELECT * FROM users WHERE id = ?;", (user_id,))

    def record_login_failure(self, user_id: str, count: int, locked_until: str | None) -> None:
        self._db.execute(
            """
            UPDATE users
            SET failed_login_count = ?, locked_until = ?, updated_at = ?
            WHERE id = ?;
            """,
            (count, locked_until, utc_now_iso(), user_id),
        )

    def record_login_success(self, user_id: str) -> None:
        now = utc_now_iso()
        self._db.execute(
            """
            UPDATE users
            SET failed_login_count = 0, locked_until = NULL, last_login_at = ?, updated_at = ?
            WHERE id = ?;
            """,
            (now, now, user_id),
        )

    def update_password(self, user_id: str, password_hash: str) -> None:
        self._db.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?;",
            (password_hash, utc_now_iso(), user_id),
        )

    # --- Sessions ---
    def create_session(
        self,
        *,
        user_id: str,
        token_hash: str,
        csrf_token_hash: str,
        expires_at: str,
        user_agent: str | None,
        ip_address: str | None,
    ) -> sqlite3.Row:
        session_id = str(uuid.uuid4())
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO sessions (
                id, user_id, token_hash, csrf_token_hash, user_agent, ip_address,
                expires_at, last_seen_at, revoked_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?);
            """,
            (
                session_id,
                user_id,
                token_hash,
                csrf_token_hash,
                (user_agent or "")[:200] or None,
                ip_address,
                expires_at,
                now,
                now,
            ),
        )
        row = self._db.fetch_one("SELECT * FROM sessions WHERE id = ?;", (session_id,))
        assert row is not None
        return row

    def get_session_by_id(self, session_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            """
            SELECT s.*, u.is_active
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.id = ?;
            """,
            (session_id,),
        )

    def get_session_by_token_hash(self, token_hash: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            """
            SELECT
                s.*, u.username, u.role, u.is_active,
                u.last_login_at, u.created_at AS user_created_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ?;
            """,
            (token_hash,),
        )

    def touch_session(self, session_id: str) -> None:
        self._db.execute(
            "UPDATE sessions SET last_seen_at = ? WHERE id = ?;",
            (utc_now_iso(), session_id),
        )

    def revoke_session(self, session_id: str) -> bool:
        with self._db.write() as conn:
            cur = conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL;",
                (utc_now_iso(), session_id),
            )
            return cur.rowcount > 0

    def revoke_other_sessions(self, user_id: str, keep_session_id: str | None) -> None:
        if keep_session_id:
            self._db.execute(
                """
                UPDATE sessions SET revoked_at = ?
                WHERE user_id = ? AND id != ? AND revoked_at IS NULL;
                """,
                (utc_now_iso(), user_id, keep_session_id),
            )
        else:
            self._db.execute(
                "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL;",
                (utc_now_iso(), user_id),
            )

    def list_active_sessions(self, user_id: str) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            """
            SELECT * FROM sessions
            WHERE user_id = ? AND revoked_at IS NULL
            ORDER BY last_seen_at DESC;
            """,
            (user_id,),
        )

    # --- API tokens ---
    def create_api_token(
        self,
        *,
        user_id: str,
        name: str,
        token_prefix: str,
        token_hash: str,
        scopes: list[str],
        expires_at: str | None,
    ) -> sqlite3.Row:
        token_id = str(uuid.uuid4())
        now = utc_now_iso()
        self._db.execute(
            """
            INSERT INTO api_tokens (
                id, user_id, name, token_prefix, token_hash, scopes_json,
                expires_at, last_used_at, revoked_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?);
            """,
            (
                token_id,
                user_id,
                name,
                token_prefix,
                token_hash,
                json.dumps(scopes),
                expires_at,
                now,
            ),
        )
        row = self._db.fetch_one("SELECT * FROM api_tokens WHERE id = ?;", (token_id,))
        assert row is not None
        return row

    def get_api_token_by_id(self, token_id: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            """
            SELECT t.*, u.is_active
            FROM api_tokens t
            JOIN users u ON u.id = t.user_id
            WHERE t.id = ?;
            """,
            (token_id,),
        )

    def get_api_token_by_hash(self, token_hash: str) -> sqlite3.Row | None:
        return self._db.fetch_one(
            """
            SELECT
                t.*, u.username, u.role, u.is_active,
                u.last_login_at, u.created_at AS user_created_at
            FROM api_tokens t
            JOIN users u ON u.id = t.user_id
            WHERE t.token_hash = ?;
            """,
            (token_hash,),
        )

    def touch_api_token(self, token_id: str) -> None:
        self._db.execute(
            "UPDATE api_tokens SET last_used_at = ? WHERE id = ?;",
            (utc_now_iso(), token_id),
        )

    def list_api_tokens(self) -> list[sqlite3.Row]:
        return self._db.fetch_all(
            """
            SELECT id, user_id, name, token_prefix, scopes_json, expires_at,
                   last_used_at, revoked_at, created_at
            FROM api_tokens
            ORDER BY created_at DESC;
            """
        )

    def revoke_api_token(self, token_id: str) -> bool:
        with self._db.write() as conn:
            cur = conn.execute(
                "UPDATE api_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL;",
                (utc_now_iso(), token_id),
            )
            return cur.rowcount > 0
