"""AES-256-GCM encrypted credential vault for backend-only provider secrets."""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
import stat
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = logging.getLogger(__name__)

_KEY_BYTES = 32
_NONCE_BYTES = 12
_PASSPHRASE_SALT = b"termux-ai-os:vault:v1"
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1


def _decode_or_derive_key(raw_value: str) -> bytes:
    """Decode base64 32-byte key or derive 32 bytes via scrypt with a warning."""
    stripped = raw_value.strip()
    try:
        decoded = base64.b64decode(stripped, validate=True)
        if len(decoded) == _KEY_BYTES:
            return decoded
    except Exception:
        pass
    logger.warning(
        "Vault master key is not a base64-encoded 32-byte key; "
        "deriving key via scrypt. Prefer a randomly generated 32-byte base64 key."
    )
    return hashlib.scrypt(
        stripped.encode("utf-8"),
        salt=_PASSPHRASE_SALT,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_KEY_BYTES,
    )


def _enforce_key_file_mode(key_file: Path) -> None:
    if os.name == "nt":
        return
    try:
        mode = stat.S_IMODE(key_file.stat().st_mode)
        if mode & 0o077:
            os.chmod(key_file, 0o600)
            logger.warning(
                "Tightened master.key permissions from %o to 0600.",
                mode,
            )
    except OSError as exc:
        logger.warning("Could not verify/tighten master.key permissions: %s", exc)


def make_masked_hint(plaintext: str) -> str:
    """Produce a safe UI hint exposing at most the last 4 characters."""
    cleaned = plaintext.strip()
    if len(cleaned) <= 4:
        return "••••"
    return f"••••{cleaned[-4:]}"


class SecretVault:
    """Envelope-style AES-256-GCM encryption bound to resource ID via AAD."""

    def __init__(
        self,
        secrets_dir: Path,
        env_master_key: str | None = None,
        key_version: int = 1,
    ) -> None:
        self._secrets_dir = secrets_dir
        self._key_version = key_version
        self._key = self._load_master_key(env_master_key)

    @property
    def key_version(self) -> int:
        return self._key_version

    def _load_master_key(self, env_master_key: str | None) -> bytes:
        if env_master_key and env_master_key.strip():
            return _decode_or_derive_key(env_master_key)

        self._secrets_dir.mkdir(parents=True, exist_ok=True)
        key_file = self._secrets_dir / "master.key"
        if key_file.is_file():
            _enforce_key_file_mode(key_file)
            raw = key_file.read_text(encoding="utf-8").strip()
            if raw:
                return _decode_or_derive_key(raw)

        generated = base64.b64encode(secrets.token_bytes(_KEY_BYTES)).decode("ascii")
        key_file.write_text(generated, encoding="utf-8")
        _enforce_key_file_mode(key_file)
        return _decode_or_derive_key(generated)

    def encrypt(self, plaintext: str, associated_id: str) -> tuple[bytes, bytes, int, str]:
        """Encrypt ``plaintext`` returning ``(ciphertext, nonce, key_version, masked_hint)``."""
        cleaned = plaintext.strip()
        if not cleaned:
            raise ValueError("Secret value must not be empty.")
        nonce = secrets.token_bytes(_NONCE_BYTES)
        aesgcm = AESGCM(self._key)
        ciphertext = aesgcm.encrypt(
            nonce,
            cleaned.encode("utf-8"),
            associated_id.encode("utf-8"),
        )
        return ciphertext, nonce, self._key_version, make_masked_hint(cleaned)

    def decrypt(self, ciphertext: bytes, nonce: bytes, associated_id: str) -> str:
        """Decrypt ciphertext strictly for backend-side outbound provider calls."""
        aesgcm = AESGCM(self._key)
        plaintext = aesgcm.decrypt(nonce, ciphertext, associated_id.encode("utf-8"))
        return plaintext.decode("utf-8")
