"""Unit tests for typed configuration and loopback safety policy."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_defaults_are_loopback_and_safe() -> None:
    settings = Settings(_env_file=None)
    assert settings.host == "127.0.0.1"
    assert settings.port == 8000
    assert settings.is_loopback is True
    assert settings.allow_non_loopback is False


def test_non_loopback_host_rejected_without_explicit_opt_in() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, host="0.0.0.0", allow_non_loopback=False)


def test_non_loopback_host_allowed_with_explicit_opt_in() -> None:
    settings = Settings(_env_file=None, host="0.0.0.0", allow_non_loopback=True)
    assert settings.is_loopback is False


def test_invalid_port_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, port=70000)


def test_log_level_normalization() -> None:
    settings = Settings(_env_file=None, log_level="debug")  # type: ignore[arg-type]
    assert settings.log_level == "DEBUG"
