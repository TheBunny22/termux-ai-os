"""Encrypted secrets in SQLite for everything except provider keys."""

from __future__ import annotations

from cryptography.exceptions import InvalidTag

from app.db.connection import Database, utc_now_iso
from app.domain.errors import AppError
from app.security.vault import SecretVault


class SecretStore:
    def __init__(self, db: Database, vault: SecretVault) -> None:
        self._db = db
        self._vault = vault

    def put(self, secret_id: str, plaintext: str) -> str:
        """Save or replace a secret and return the masked hint."""
        ciphertext, nonce, key_version, hint = self._vault.encrypt(plaintext, secret_id)
        self._db.execute(
            """
            INSERT INTO stored_secrets (id, ciphertext, nonce, key_version, masked_hint, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                ciphertext = excluded.ciphertext, nonce = excluded.nonce,
                key_version = excluded.key_version, masked_hint = excluded.masked_hint,
                updated_at = excluded.updated_at;
            """,
            (secret_id, ciphertext, nonce, key_version, hint, utc_now_iso()),
        )
        return hint

    def get(self, secret_id: str) -> str | None:
        row = self._db.fetch_one("SELECT * FROM stored_secrets WHERE id = ?;", (secret_id,))
        if row is None:
            return None
        try:
            return self._vault.decrypt(bytes(row["ciphertext"]), bytes(row["nonce"]), secret_id)
        except InvalidTag:
            raise AppError(
                "SECRET_UNREADABLE",
                "A saved secret cannot be read with the current master key. Save it again.",
                status_code=409,
            ) from None

    def hints(self, prefix: str) -> dict[str, str]:
        """Return the masked hints of ``prefix`` itself and of everything below it."""
        rows = self._db.fetch_all(
            "SELECT id, masked_hint FROM stored_secrets WHERE id = ? OR substr(id, 1, ?) = ?;",
            (prefix, len(prefix) + 1, f"{prefix}:"),
        )
        return {str(row["id"]): str(row["masked_hint"]) for row in rows}

    def delete(self, prefix: str) -> None:
        """Delete ``prefix`` itself and everything below it."""
        self._db.execute(
            "DELETE FROM stored_secrets WHERE id = ? OR substr(id, 1, ?) = ?;",
            (prefix, len(prefix) + 1, f"{prefix}:"),
        )
