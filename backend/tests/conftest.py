"""Shared pytest fixtures for backend unit and API integration tests."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app

TEST_BOOTSTRAP_TOKEN = "test-bootstrap-token-123456"
TEST_ADMIN_PASSWORD = "StrongTestPassword!2026"


def mark_started(app: FastAPI, agent_id: str) -> None:
    """Runs need a started agent, but not its helper process, so tests do not spawn one."""
    app.state.supervisor._agents.set_states(agent_id, "running", "running")


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        host="127.0.0.1",
        port=8000,
        data_dir=tmp_path / "data",
        serve_frontend=False,
        bootstrap_token=TEST_BOOTSTRAP_TOKEN,
        master_key="test-master-key-for-unit-tests-only",
    )


@pytest.fixture
async def client(test_settings: Settings) -> AsyncIterator[AsyncClient]:
    application = create_app(test_settings)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client


@pytest.fixture
async def admin_session(client: AsyncClient) -> tuple[AsyncClient, str]:
    """Bootstrap admin user, log in, and return ``(client_with_cookie, csrf_token)``."""
    setup_resp = await client.post(
        "/api/v1/auth/setup",
        json={
            "bootstrap_token": TEST_BOOTSTRAP_TOKEN,
            "username": "admin",
            "password": TEST_ADMIN_PASSWORD,
        },
    )
    assert setup_resp.status_code == 201

    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": TEST_ADMIN_PASSWORD},
    )
    assert login_resp.status_code == 200
    csrf_token = str(login_resp.json()["csrf_token"])
    return client, csrf_token
