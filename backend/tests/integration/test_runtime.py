"""Real subprocess lifecycle, crash recovery, isolation, and log persistence tests."""

from __future__ import annotations

import asyncio
import os
import signal
from pathlib import Path

import pytest

from app.config import Settings
from app.db.connection import Database
from app.db.migrator import apply_migrations
from app.db.repositories.agents import AgentRepository
from app.db.repositories.system import SystemRepository
from app.domain.errors import AppError
from app.runtime.protocol import decode_frame, encode_frame
from app.runtime.subprocess_driver import build_scrubbed_worker_env
from app.runtime.supervisor import ProcessSupervisor


def _make_agent(
    repo: AgentRepository,
    settings: Settings,
    slug: str,
    *,
    restart_policy: str = "on_failure",
    max_restarts: int = 2,
    heartbeat_interval_sec: int = 2,
) -> str:
    agent_id = f"agent-{slug}"
    ws = settings.workspaces_dir / agent_id
    ws.mkdir(parents=True, exist_ok=True)
    repo.create_agent(
        agent_id=agent_id,
        slug=slug,
        name=slug.title(),
        description="Runtime test agent",
        provider_id=None,
        model="gpt-4o-mini",
        system_prompt="Test prompt",
        restart_policy=restart_policy,
        max_restarts=max_restarts,
        heartbeat_interval_sec=heartbeat_interval_sec,
        max_concurrent_runs=1,
        workspace_dir=f"workspaces/agents/{agent_id}",
        parameters={"temperature": 0.1, "max_tokens": 256, "max_tool_steps": 3},
    )
    return agent_id


def test_scrubbed_env_drops_all_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TERMUX_AI_OS_MASTER_KEY", "super-secret-master")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-never-leak-to-worker")
    monkeypatch.setenv("TERMUX_AI_OS_BOOTSTRAP_TOKEN", "bootstrap-secret")

    env = build_scrubbed_worker_env("agent-1", "proc-1", tmp_path)
    assert "TERMUX_AI_OS_MASTER_KEY" not in env
    assert "OPENAI_API_KEY" not in env
    assert "TERMUX_AI_OS_BOOTSTRAP_TOKEN" not in env
    assert env["TERMUX_AI_OS_WORKER"] == "1"
    assert env["HOME"] == str(tmp_path)


def test_ipc_frame_encode_decode_roundtrip() -> None:
    raw = encode_frame("heartbeat", {"process_id": "p1", "active_runs": 0})
    parsed = decode_frame(raw)
    assert parsed.type == "heartbeat"
    assert parsed.payload["process_id"] == "p1"


async def test_real_start_heartbeat_restart_stop_and_logs(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        env="test",
        data_dir=tmp_path / "data",
        serve_frontend=False,
    )
    db = Database(settings.db_path)
    apply_migrations(db)
    agents = AgentRepository(db)
    system = SystemRepository(db)
    supervisor = ProcessSupervisor(
        settings,
        agents,
        system,
        monitor_interval_sec=0.1,
        backoff_base_sec=0.2,
    )

    agent_id = _make_agent(agents, settings, "alpha")
    await supervisor.start()
    try:
        await supervisor.start_agent(agent_id)
        proc1 = agents.get_active_process(agent_id)
        assert proc1 is not None
        pid1 = int(proc1["pid"])
        assert pid1 > 0
        assert str(agents.get_agent(agent_id)["lifecycle_state"]) == "running"  # type: ignore[index]

        # Wait briefly so worker emits init log + persists to rotating JSONL and SQLite
        await asyncio.sleep(0.4)
        log_file = settings.logs_dir / "agents" / agent_id / "worker.jsonl"
        assert log_file.is_file()
        lines = log_file.read_text(encoding="utf-8").splitlines()
        assert any("Worker initialized" in line for line in lines)
        db_logs = system.query_logs(agent_id=agent_id)
        assert len(db_logs) >= 1

        # Restart gives a fresh process generation & clean exit of previous process
        await supervisor.restart_agent(agent_id)
        proc2 = agents.get_active_process(agent_id)
        assert proc2 is not None
        assert str(proc2["id"]) != str(proc1["id"])

        # Graceful stop persists exit code 0 and user_stop reason
        await supervisor.stop_agent(agent_id, stop_reason="user_stop")
        assert agents.get_active_process(agent_id) is None
        assert str(agents.get_agent(agent_id)["lifecycle_state"]) == "stopped"  # type: ignore[index]
        history = agents.list_processes(agent_id)
        assert len(history) == 2
        assert history[0]["status"] == "exited"
        assert int(history[0]["exit_code"]) == 0
        assert history[0]["stop_reason"] == "user_stop"
    finally:
        await supervisor.shutdown()


async def test_real_crash_detection_and_automatic_recovery(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        env="test",
        data_dir=tmp_path / "data",
        serve_frontend=False,
    )
    db = Database(settings.db_path)
    apply_migrations(db)
    agents = AgentRepository(db)
    system = SystemRepository(db)
    supervisor = ProcessSupervisor(
        settings,
        agents,
        system,
        monitor_interval_sec=0.1,
        backoff_base_sec=0.15,
    )

    agent_id = _make_agent(
        agents, settings, "resilient", restart_policy="on_failure", max_restarts=2
    )
    await supervisor.start()
    try:
        await supervisor.start_agent(agent_id)
        proc1 = agents.get_active_process(agent_id)
        assert proc1 is not None
        pid1 = int(proc1["pid"])

        # Externally terminate the worker OS process to simulate a real crash
        os.kill(pid1, signal.SIGTERM)

        recovered_id: str | None = None
        for _ in range(40):
            await asyncio.sleep(0.15)
            cur = agents.get_active_process(agent_id)
            if (
                cur is not None
                and str(cur["id"]) != str(proc1["id"])
                and str(cur["status"]) == "running"
            ):
                recovered_id = str(cur["id"])
                break

        assert recovered_id is not None
        history = agents.list_processes(agent_id)
        assert any(str(row["status"]) == "crashed" for row in history)
        assert int(history[0]["restart_attempt"]) == 1
    finally:
        await supervisor.shutdown()


async def test_concurrent_isolation_capacity_and_orphan_reconciliation(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        env="test",
        data_dir=tmp_path / "data",
        serve_frontend=False,
    )
    db = Database(settings.db_path)
    apply_migrations(db)
    agents = AgentRepository(db)
    system = SystemRepository(db)
    system.upsert_setting("max_running_agents", 2)

    a1 = _make_agent(agents, settings, "worker-one")
    a2 = _make_agent(agents, settings, "worker-two")
    a3 = _make_agent(agents, settings, "worker-three")

    # Simulate an orphaned process left behind by a previous hard crash
    agents.create_process(process_id="stale-proc", agent_id=a3, restart_attempt=0)
    agents.update_process_started("stale-proc", pid=999999, status="running")

    supervisor = ProcessSupervisor(settings, agents, system, monitor_interval_sec=0.2)
    await supervisor.start()
    try:
        stale_row = agents.list_processes(a3)[0]
        assert stale_row["status"] == "crashed"
        assert stale_row["stop_reason"] == "control_plane_restart"

        await supervisor.start_agent(a1)
        await supervisor.start_agent(a2)

        # Third agent blocked by max_running_agents=2
        with pytest.raises(AppError) as exc_info:
            await supervisor.start_agent(a3)
        assert exc_info.value.code == "CAPACITY_EXCEEDED"

        # Stopping a1 leaves a2 completely unaffected
        p2_before = agents.get_active_process(a2)
        assert p2_before is not None
        await supervisor.stop_agent(a1)
        p2_after = agents.get_active_process(a2)
        assert p2_after is not None
        assert str(p2_after["pid"]) == str(p2_before["pid"])
    finally:
        await supervisor.shutdown()


async def test_started_agents_return_after_a_server_restart(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, env="test", data_dir=tmp_path / "data", serve_frontend=False
    )
    db = Database(settings.db_path)
    apply_migrations(db)
    agents = AgentRepository(db)
    system = SystemRepository(db)
    back = _make_agent(agents, settings, "comes-back")
    crashed = _make_agent(agents, settings, "was-killed")
    manual = _make_agent(agents, settings, "manual", restart_policy="never")
    stopped = _make_agent(agents, settings, "stopped-by-user")

    first = ProcessSupervisor(settings, agents, system)
    for agent_id in (back, manual, stopped):
        await first.start_agent(agent_id)
    await first.stop_agent(stopped)
    await first.shutdown()
    # Android killed the whole app while this one was running.
    agents.create_process(process_id="stale", agent_id=crashed, restart_attempt=0)
    agents.update_process_started("stale", pid=999999, status="running")
    agents.set_states(crashed, "running", "running")

    def states() -> dict[str, tuple[str, str]]:
        return {
            str(r["slug"]): (str(r["lifecycle_state"]), str(r["desired_state"]))
            for r in agents.list_agents()
        }

    second = ProcessSupervisor(settings, agents, system, monitor_interval_sec=0.05)
    await second.start()
    try:
        for _ in range(100):
            if states()["was-killed"][0] == states()["comes-back"][0] == "running":
                break
            await asyncio.sleep(0.05)
        assert states() == {
            "comes-back": ("running", "running"),
            "was-killed": ("running", "running"),
            "manual": ("stopped", "stopped"),
            "stopped-by-user": ("stopped", "stopped"),
        }
    finally:
        await second.shutdown()


async def test_losing_the_helper_process_reports_an_error_but_keeps_the_agent_on(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None, env="test", data_dir=tmp_path / "data", serve_frontend=False
    )
    db = Database(settings.db_path)
    apply_migrations(db)
    agents = AgentRepository(db)
    agent_id = _make_agent(agents, settings, "fragile", max_restarts=0)
    supervisor = ProcessSupervisor(
        settings, agents, SystemRepository(db), monitor_interval_sec=0.05
    )
    await supervisor.start()
    try:
        await supervisor.start_agent(agent_id)
        proc = agents.get_active_process(agent_id)
        assert proc is not None
        os.kill(int(proc["pid"]), signal.SIGTERM)
        for _ in range(100):
            row = agents.get_agent(agent_id)
            assert row is not None
            if row["lifecycle_state"] == "error":
                break
            await asyncio.sleep(0.05)
        assert (row["lifecycle_state"], row["desired_state"]) == ("error", "running")
        assert "Max restarts" in str(row["last_error"])
    finally:
        await supervisor.shutdown()
