"""CSPRNG token generation and SHA-256 hashing helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets


def hash_token(raw_token: str) -> str:
    """Return lowercase SHA-256 hex digest of a secret token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_token_hash(raw_token: str, expected_hash: str) -> bool:
    """Constant-time verification of a raw token against its SHA-256 hex digest."""
    return hmac.compare_digest(hash_token(raw_token), expected_hash)


def generate_session_token() -> str:
    """Generate a 256-bit URL-safe opaque session token."""
    return secrets.token_urlsafe(32)


def generate_csrf_token() -> str:
    """Generate a 256-bit URL-safe CSRF token paired with a session."""
    return secrets.token_urlsafe(32)


def generate_api_token() -> tuple[str, str, str]:
    """Generate a scoped Bearer API token returning ``(raw_token, prefix, token_hash)``."""
    entropy = secrets.token_urlsafe(32)
    raw = f"tao_{entropy}"
    prefix = raw[:8]
    return raw, prefix, hash_token(raw)


def generate_bootstrap_token() -> str:
    """Generate a one-time setup bootstrap token."""
    return secrets.token_urlsafe(24)
