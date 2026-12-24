"""Unit tests for password hashing, vault encryption, SSRF guard, and redaction."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from app.domain.errors import AppError
from app.security.passwords import hash_password, verify_password
from app.security.redaction import redact_mapping, redact_text
from app.security.url_guard import validate_outbound_url
from app.security.vault import SecretVault


def test_password_hash_and_verify() -> None:
    encoded = hash_password("MyStrongPassword#99")
    assert encoded.startswith("scrypt$")
    assert verify_password("MyStrongPassword#99", encoded) is True
    assert verify_password("WrongPassword#99", encoded) is False


def test_password_policy_rejects_short_passwords() -> None:
    with pytest.raises(ValueError):
        hash_password("short")


def test_vault_roundtrip_and_aad_isolation(tmp_path: Path) -> None:
    vault = SecretVault(secrets_dir=tmp_path / "secrets", env_master_key=None)
    ciphertext, nonce, version, hint = vault.encrypt("sk-1234567890abcdef", "prov-1")

    assert version == 1
    assert hint == "••••cdef"
    assert b"sk-1234567890abcdef" not in ciphertext
    assert vault.decrypt(ciphertext, nonce, "prov-1") == "sk-1234567890abcdef"

    with pytest.raises(Exception):  # noqa: B017
        vault.decrypt(ciphertext, nonce, "prov-other")


def test_url_guard_allows_https_and_blocks_ssrf() -> None:
    assert validate_outbound_url("https://api.openai.com/v1") == "https://api.openai.com/v1"
    assert (
        validate_outbound_url("http://127.0.0.1:8081/v1", allow_loopback_http=True)
        == "http://127.0.0.1:8081/v1"
    )

    for bad in [
        "http://api.openai.com/v1",
        "file:///etc/passwd",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.5/internal",
        "http://127.0.0.1:8000/secret",
        "https://user:pass@api.openai.com/v1",
    ]:
        with pytest.raises(AppError) as exc_info:
            validate_outbound_url(bad)
        assert exc_info.value.code == "POLICY_DENIED"


@pytest.mark.parametrize(
    ("translated", "allowed"),
    [
        ("64:ff9b::6353:8867", True),  # 99.83.136.103
        ("64:ff9b::7f00:1", False),  # 127.0.0.1
        ("64:ff9b::a00:5", False),  # 10.0.0.5
        ("64:ff9b::a9fe:a9fe", False),  # 169.254.169.254
        ("64:ff9b::", False),  # 0.0.0.0
        ("64:ff9b:1::6353:8867", False),  # Another range, for private use.
    ],
)
def test_addresses_translated_by_mobile_networks(
    translated: str, allowed: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """IPv6-only networks answer with IPv4 addresses inside 64:ff9b::/96 (NAT64)."""
    answers = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("99.83.136.103", 443)),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", (translated, 443, 0, 0)),
    ]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_args, **_kwargs: answers)
    url = "https://integrate.api.nvidia.com/v1"
    if allowed:
        assert validate_outbound_url(url, resolve_dns=True) == url
        return
    for target in (url, f"https://[{translated}]/v1"):
        with pytest.raises(AppError) as exc_info:
            validate_outbound_url(target, resolve_dns=True)
        assert exc_info.value.code == "POLICY_DENIED"


def test_redaction_scrubs_secrets_and_headers() -> None:
    raw = "Failed with sk-abc123def456ghi789, nvapi-Abc_123-def456g, Bearer mysecrettokenvalue"
    clean = redact_text(raw)
    assert "sk-abc123def456ghi789" not in clean
    assert "nvapi-" not in clean
    assert "mysecrettokenvalue" not in clean
    assert "[REDACTED]" in clean

    mapped = redact_mapping({"api_key": "secret123", "note": "ok"})
    assert mapped["api_key"] == "[REDACTED]"
    assert mapped["note"] == "ok"
