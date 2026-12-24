"""Independent agent process supervisor with heartbeats, recovery, and isolation."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.config import Settings
from app.db.connection import utc_now_iso
from app.db.repositories.agents import AgentRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import AgentDesiredState, AgentLifecycleState, RestartPolicy
from app.domain.errors import AppError, conflict, not_found, policy_denied
from app.events.bus import EventBus
from app.runtime.interface import RuntimeProcessHandle, RuntimeRegistry
from app.runtime.log_writer import AgentLogWriter
from app.runtime.protocol import AllowedToolSpec, IpcMessage, WorkerInitPayload
from app.runtime.resources import sample_process_rss_bytes
from app.runtime.subprocess_driver import SubprocessRuntimeDriver
from app.security.path_guard import resolve_within_root

logger = logging.getLogger("app.runtime.supervisor")


def _iso_after_seconds(seconds: float) -> str:
    return (datetime.now(UTC) + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.%f")[
        :-3
    ] + "Z"


@dataclass
class SupervisedEntry:
    agent_id: str
    process_id: str
    handle: RuntimeProcessHandle
    ready_event: asyncio.Event = field(default_factory=asyncio.Event)
    goodbye_event: asyncio.Event = field(default_factory=asyncio.Event)
    last_heartbeat_mono: float = field(default_factory=time.monotonic)
    started_mono: float = field(default_factory=time.monotonic)
    heartbeat_interval_sec: int = 10
    restart_attempt: int = 0
    stopping_intentionally: bool = False
    stop_reason: str = "crash"
    reported_cwd: str | None = None


class ProcessSupervisor:
    """Supervises independent agent worker processes via a pluggable RuntimeRegistry."""

    def __init__(
        self,
        settings: Settings,
        agent_repo: AgentRepository,
        system_repo: SystemRepository,
        *,
        event_bus: EventBus | None = None,
        registry: RuntimeRegistry | None = None,
        driver_name: str = "subprocess_ndjson",
        monitor_interval_sec: float = 0.5,
        startup_timeout_sec: float = 15.0,
        graceful_stop_sec: float = 3.0,
        terminate_timeout_sec: float = 2.0,
        backoff_base_sec: float = 2.0,
        backoff_cap_sec: float = 60.0,
        heartbeat_multiplier: float = 3.0,
    ) -> None:
        self._settings = settings
        self._agents = agent_repo
        self._system = system_repo
        self._bus = event_bus
        self._registry = registry or self._default_registry()
        self._driver_name = driver_name
        self._monitor_interval_sec = monitor_interval_sec
        self._startup_timeout_sec = startup_timeout_sec
        self._graceful_stop_sec = graceful_stop_sec
        self._terminate_timeout_sec = terminate_timeout_sec
        self._backoff_base_sec = backoff_base_sec
        self._backoff_cap_sec = backoff_cap_sec
        self._heartbeat_multiplier = heartbeat_multiplier
        self._log_writer = AgentLogWriter(settings.logs_dir)

        self._entries: dict[str, SupervisedEntry] = {}
        self._pending_restarts: dict[str, tuple[float, int]] = {}
        self._agent_locks: dict[str, asyncio.Lock] = {}
        self._monitor_task: asyncio.Task[None] | None = None
        self._shutdown_requested = False

    @staticmethod
    def _default_registry() -> RuntimeRegistry:
        reg = RuntimeRegistry()
        reg.register(SubprocessRuntimeDriver())
        return reg

    @property
    def registry(self) -> RuntimeRegistry:
        return self._registry

    def _lock_for(self, agent_id: str) -> asyncio.Lock:
        lock = self._agent_locks.get(agent_id)
        if lock is None:
            lock = asyncio.Lock()
            self._agent_locks[agent_id] = lock
        return lock

    def _max_running_agents(self) -> int:
        raw = self._system.get_all_settings().get("max_running_agents", 4)
        try:
            return max(1, int(raw))
        except (TypeError, ValueError):
            return 4

    def _record_log(
        self,
        agent_id: str,
        *,
        level: str,
        source: str,
        message: str,
        process_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        safe_level = level if level in ("debug", "info", "warning", "error", "critical") else "info"
        self._log_writer.write(
            agent_id,
            level=safe_level,
            source=source,
            message=message,
            process_id=process_id,
            payload=payload,
        )
        with contextlib.suppress(Exception):
            self._system.append_log(
                level=safe_level,
                category="supervisor",
                source=source,
                message=message,
                agent_id=agent_id,
                payload={"process_id": process_id, **(payload or {})},
            )
        if self._bus is not None:
            log_payload = {
                "level": safe_level,
                "category": "supervisor",
                "source": source,
                "agent_id": agent_id,
                "process_id": process_id,
                "message": message,
            }
            self._bus.publish(event_type="log.entry", channel="logs", payload=log_payload)
            self._bus.publish(
                event_type="agent.log", channel=f"agent:{agent_id}", payload=log_payload
            )

    def _emit_state(self, agent_id: str, lifecycle_state: str, pid: int | None = None) -> None:
        if self._bus is None:
            return
        payload = {"agent_id": agent_id, "lifecycle_state": lifecycle_state, "pid": pid}
        self._bus.publish(event_type="agent.state_changed", channel="agents", payload=payload)
        self._bus.publish(
            event_type="agent.state_changed", channel=f"agent:{agent_id}", payload=payload
        )

    def reconcile_orphans(self) -> int:
        """Mark stale active process rows from prior control-plane crashes as crashed.

        Whether the agent should run stays as the user left it.
        """
        now = utc_now_iso()
        stale = self._agents.list_active_processes()
        count = 0
        for row in stale:
            proc_id = str(row["id"])
            agent_id = str(row["agent_id"])
            self._agents.finish_process(
                proc_id,
                status="crashed",
                exited_at=now,
                exit_code=None,
                stop_reason="control_plane_restart",
            )
            agent_row = self._agents.get_agent(agent_id)
            assert agent_row is not None
            self._agents.set_states(
                agent_id,
                AgentLifecycleState.CRASHED.value,
                str(agent_row["desired_state"]),
                last_error="Control plane restarted while worker was active.",
            )
            self._record_log(
                agent_id,
                level="warning",
                source="supervisor.reconcile",
                message="Marked orphaned worker process as crashed after control-plane restart.",
                process_id=proc_id,
            )
            count += 1
        return count

    def _queue_started_agents(self) -> None:
        """Bring back the agents that were started, one per second to spare a phone's CPU."""
        now = time.monotonic()
        for position, row in enumerate(self._agents.list_started()):
            agent_id = str(row["id"])
            if str(row["restart_policy"]) == RestartPolicy.NEVER.value:
                stopped = AgentLifecycleState.STOPPED.value
                self._agents.set_states(agent_id, stopped, AgentDesiredState.STOPPED.value)
                continue
            self._pending_restarts[agent_id] = (now + position, 0)
            self._agents.set_states(
                agent_id, AgentLifecycleState.RESTARTING.value, AgentDesiredState.RUNNING.value
            )

    async def start(self) -> None:
        """Start the background heartbeat & crash-recovery monitor loop."""
        self._shutdown_requested = False
        self.reconcile_orphans()
        self._queue_started_agents()
        if self._monitor_task is None or self._monitor_task.done():
            self._monitor_task = asyncio.create_task(self._monitor_loop())

    async def shutdown(self) -> None:
        """Gracefully terminate all active agent processes on control-plane stop."""
        self._shutdown_requested = True
        self._pending_restarts.clear()
        if self._monitor_task is not None:
            self._monitor_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._monitor_task
            self._monitor_task = None

        agent_ids = list(self._entries.keys())
        for agent_id in agent_ids:
            with contextlib.suppress(Exception):
                await self._stop_internal(
                    agent_id,
                    stop_reason="shutdown",
                    persist_desired_stopped=False,
                )
        self._log_writer.close()

    def _build_init_payload(self, agent_row: Any, process_id: str) -> WorkerInitPayload:
        agent_id = str(agent_row["id"])
        params = json.loads(str(agent_row["parameters_json"]))
        perms = self._agents.list_permissions(agent_id)
        allowed_tools = [
            AllowedToolSpec(
                name=str(p["resource_id"]),
                scope_type=str(p["scope_type"]),
                action=str(p["action"]),
            )
            for p in perms
            if bool(p["allowed"])
        ]
        return WorkerInitPayload(
            agent_id=agent_id,
            process_id=process_id,
            slug=str(agent_row["slug"]),
            name=str(agent_row["name"]),
            provider_id=str(agent_row["provider_id"]) if agent_row["provider_id"] else None,
            model=str(agent_row["model"]),
            system_prompt=str(agent_row["system_prompt"]),
            workspace_dir=str(agent_row["workspace_dir"]),
            heartbeat_interval_sec=int(agent_row["heartbeat_interval_sec"]),
            max_concurrent_runs=int(agent_row["max_concurrent_runs"]),
            max_tool_steps=int(params.get("max_tool_steps") or 6),
            temperature=float(params.get("temperature", 0.2)),
            max_tokens=int(params.get("max_tokens", 1024)),
            allowed_tools=allowed_tools,
        )

    async def start_agent(self, agent_id: str, *, restart_attempt: int = 0) -> None:
        """Spawn and initialize an isolated agent worker process."""
        async with self._lock_for(agent_id):
            await self._start_internal(agent_id, restart_attempt=restart_attempt)

    async def _start_internal(self, agent_id: str, *, restart_attempt: int = 0) -> None:
        agent_row = self._agents.get_agent(agent_id)
        if not agent_row:
            raise not_found("Agent not found.")
        if str(agent_row["lifecycle_state"]) == AgentLifecycleState.DISABLED.value:
            raise conflict("Enable this agent before starting it.")
        if agent_id in self._entries:
            raise conflict("Agent process is already running.")

        cap = self._max_running_agents()
        if len(self._entries) >= cap:
            raise AppError(
                "CAPACITY_EXCEEDED",
                f"Maximum concurrent running agents ({cap}) reached.",
                status_code=429,
            )

        workspace_dir = resolve_within_root(self._settings.workspaces_dir, agent_id)
        if workspace_dir is None:
            raise policy_denied("Agent workspace escapes allowed root directory.")
        workspace_dir.mkdir(parents=True, exist_ok=True)

        self._pending_restarts.pop(agent_id, None)
        desired_before = str(agent_row["desired_state"])
        process_id = str(uuid.uuid4())
        init_payload = self._build_init_payload(agent_row, process_id)

        self._agents.create_process(
            process_id=process_id,
            agent_id=agent_id,
            restart_attempt=restart_attempt,
        )
        self._agents.set_states(
            agent_id,
            AgentLifecycleState.STARTING.value,
            AgentDesiredState.RUNNING.value,
            last_error=None,
        )

        entry_holder: list[SupervisedEntry] = []

        async def on_message(msg: IpcMessage) -> None:
            if not entry_holder:
                return
            await self._handle_worker_message(entry_holder[0], msg)

        async def on_stderr(level: str, text: str) -> None:
            self._record_log(
                agent_id,
                level=level,
                source="worker.stderr",
                message=text,
                process_id=process_id,
            )

        driver = self._registry.get(self._driver_name)
        handle = await driver.spawn(
            init_payload=init_payload,
            workspace_dir=workspace_dir,
            on_message=on_message,
            on_stderr=on_stderr,
        )

        entry = SupervisedEntry(
            agent_id=agent_id,
            process_id=process_id,
            handle=handle,
            heartbeat_interval_sec=init_payload.heartbeat_interval_sec,
            restart_attempt=restart_attempt,
        )
        entry_holder.append(entry)
        self._entries[agent_id] = entry

        now = utc_now_iso()
        self._agents.update_process_started(process_id, pid=handle.pid, status="starting")
        self._record_log(
            agent_id,
            level="info",
            source="supervisor.lifecycle",
            message=f"Spawned worker process PID {handle.pid} (attempt {restart_attempt}).",
            process_id=process_id,
        )

        try:
            await asyncio.wait_for(entry.ready_event.wait(), timeout=self._startup_timeout_sec)
            await handle.send("init", init_payload.model_dump())
        except TimeoutError as exc:
            await self._force_cleanup_entry(entry, status="killed", stop_reason="startup_timeout")
            self._entries.pop(agent_id, None)
            self._agents.set_states(
                agent_id,
                AgentLifecycleState.ERROR.value,
                desired_before,
                last_error="Worker failed ready handshake within startup timeout.",
            )
            raise AppError(
                "RUNTIME_ERROR",
                "Worker failed to report ready before startup timeout.",
                status_code=500,
            ) from exc
        except Exception as exc:
            await self._force_cleanup_entry(entry, status="crashed", stop_reason="init_failed")
            self._entries.pop(agent_id, None)
            self._agents.set_states(
                agent_id,
                AgentLifecycleState.ERROR.value,
                desired_before,
                last_error="Worker failed during initialization.",
            )
            raise AppError("RUNTIME_ERROR", "Worker failed during initialization.", 500) from exc

        self._agents.update_process_ready(
            process_id,
            ready_at=now,
            rss_bytes=sample_process_rss_bytes(handle.pid),
        )
        self._agents.set_states(
            agent_id,
            AgentLifecycleState.RUNNING.value,
            AgentDesiredState.RUNNING.value,
            last_error=None,
        )
        self._emit_state(agent_id, AgentLifecycleState.RUNNING.value, handle.pid)

    async def _handle_worker_message(self, entry: SupervisedEntry, msg: IpcMessage) -> None:
        if msg.type == "ready":
            entry.reported_cwd = str(msg.payload.get("cwd", "")) or None
            entry.last_heartbeat_mono = time.monotonic()
            entry.ready_event.set()
        elif msg.type == "heartbeat":
            entry.last_heartbeat_mono = time.monotonic()
            rss_raw = msg.payload.get("rss_bytes")
            rss_bytes = int(rss_raw) if isinstance(rss_raw, int) else None
            if rss_bytes is None:
                rss_bytes = sample_process_rss_bytes(entry.handle.pid)
            self._agents.update_process_heartbeat(
                entry.process_id,
                last_heartbeat_at=utc_now_iso(),
                rss_bytes=rss_bytes,
                cpu_percent=None,
            )
            if self._bus is not None:
                self._bus.publish(
                    event_type="agent.heartbeat",
                    channel=f"agent:{entry.agent_id}",
                    payload={
                        "agent_id": entry.agent_id,
                        "process_id": entry.process_id,
                        "pid": entry.handle.pid,
                        "rss_bytes": rss_bytes,
                    },
                )
            with contextlib.suppress(Exception):
                await entry.handle.send("heartbeat.ack", {"ts": utc_now_iso()})
        elif msg.type == "log":
            self._record_log(
                entry.agent_id,
                level=str(msg.payload.get("level", "info")),
                source="worker.ipc",
                message=str(msg.payload.get("message", "")),
                process_id=entry.process_id,
            )
        elif msg.type == "goodbye":
            entry.goodbye_event.set()

    async def stop_agent(self, agent_id: str, *, stop_reason: str = "user_stop") -> None:
        """Gracefully stop an agent with terminate/kill escalation."""
        async with self._lock_for(agent_id):
            await self._stop_internal(agent_id, stop_reason=stop_reason)

    async def _stop_internal(
        self,
        agent_id: str,
        *,
        stop_reason: str = "user_stop",
        persist_desired_stopped: bool = True,
    ) -> None:
        agent_row = self._agents.get_agent(agent_id)
        if not agent_row:
            raise not_found("Agent not found.")
        self._pending_restarts.pop(agent_id, None)

        entry = self._entries.get(agent_id)
        if entry is None:
            if persist_desired_stopped:
                next_state = (
                    AgentLifecycleState.DISABLED.value
                    if str(agent_row["lifecycle_state"]) == AgentLifecycleState.DISABLED.value
                    else AgentLifecycleState.STOPPED.value
                )
                self._agents.set_states(
                    agent_id,
                    next_state,
                    AgentDesiredState.STOPPED.value,
                    last_error=None,
                )
            return

        entry.stopping_intentionally = True
        entry.stop_reason = stop_reason
        self._agents.update_process_started(
            entry.process_id, pid=entry.handle.pid, status="stopping"
        )
        self._agents.set_states(
            agent_id,
            AgentLifecycleState.STOPPING.value,
            AgentDesiredState.STOPPED.value
            if persist_desired_stopped
            else AgentDesiredState.RUNNING.value,
        )

        final_status = "exited"
        exit_code: int | None = None
        try:
            with contextlib.suppress(Exception):
                await entry.handle.send(
                    "shutdown", {"deadline_ms": int(self._graceful_stop_sec * 1000)}
                )
            exit_code = await entry.handle.wait(timeout_sec=self._graceful_stop_sec)
            if exit_code is None:
                await entry.handle.terminate()
                exit_code = await entry.handle.wait(timeout_sec=self._terminate_timeout_sec)
            if exit_code is None:
                final_status = "killed"
                await entry.handle.kill()
                exit_code = await entry.handle.wait(timeout_sec=2.0)
        finally:
            await entry.handle.close()
            self._entries.pop(agent_id, None)

        self._agents.finish_process(
            entry.process_id,
            status=final_status,
            exited_at=utc_now_iso(),
            exit_code=exit_code,
            stop_reason=stop_reason,
        )
        if persist_desired_stopped:
            self._agents.set_states(
                agent_id,
                AgentLifecycleState.STOPPED.value,
                AgentDesiredState.STOPPED.value,
                last_error=None,
            )
            self._emit_state(agent_id, AgentLifecycleState.STOPPED.value, None)
        self._record_log(
            agent_id,
            level="info",
            source="supervisor.lifecycle",
            message=f"Worker PID {entry.handle.pid} stopped ({final_status}, code={exit_code}).",
            process_id=entry.process_id,
        )

    async def restart_agent(self, agent_id: str) -> None:
        async with self._lock_for(agent_id):
            if not self._agents.get_agent(agent_id):
                raise not_found("Agent not found.")
            await self._stop_internal(
                agent_id, stop_reason="restart", persist_desired_stopped=False
            )
            await self._start_internal(agent_id, restart_attempt=0)

    async def _force_cleanup_entry(
        self,
        entry: SupervisedEntry,
        *,
        status: str,
        stop_reason: str,
    ) -> int | None:
        entry.stopping_intentionally = True
        await entry.handle.kill()
        exit_code = await entry.handle.wait(timeout_sec=2.0)
        await entry.handle.close()
        self._agents.finish_process(
            entry.process_id,
            status=status,
            exited_at=utc_now_iso(),
            exit_code=exit_code,
            stop_reason=stop_reason,
        )
        return exit_code

    async def _monitor_loop(self) -> None:
        while not self._shutdown_requested:
            try:
                await self.reconcile_once()
            except Exception:
                logger.exception("Supervisor monitor cycle encountered an error.")
            await asyncio.sleep(self._monitor_interval_sec)

    async def reconcile_once(self) -> None:
        """Inspect active workers for crashes/heartbeat timeouts and process due restarts."""
        now_mono = time.monotonic()

        for agent_id, entry in list(self._entries.items()):
            if entry.stopping_intentionally:
                continue
            code = entry.handle.returncode
            if code is not None:
                await self._handle_unexpected_exit(agent_id, entry, code, "crash")
                continue
            timeout_sec = max(3.0, entry.heartbeat_interval_sec * self._heartbeat_multiplier)
            if now_mono - entry.last_heartbeat_mono > timeout_sec:
                await self._handle_heartbeat_timeout(agent_id, entry)

        for agent_id, (due_mono, next_attempt) in list(self._pending_restarts.items()):
            if now_mono >= due_mono:
                self._pending_restarts.pop(agent_id, None)
                try:
                    await self.start_agent(agent_id, restart_attempt=next_attempt)
                except Exception as exc:
                    reason = exc.message if isinstance(exc, AppError) else type(exc).__name__
                    full = isinstance(exc, AppError) and exc.code == "CAPACITY_EXCEEDED"
                    self._agents.set_states(
                        agent_id,
                        (AgentLifecycleState.STOPPED if full else AgentLifecycleState.ERROR).value,
                        (AgentDesiredState.STOPPED if full else AgentDesiredState.RUNNING).value,
                        last_error=reason,
                    )
                    self._record_log(
                        agent_id,
                        level="error",
                        source="supervisor.recovery",
                        message=f"Could not start the agent again: {reason}",
                    )

    async def _handle_heartbeat_timeout(self, agent_id: str, entry: SupervisedEntry) -> None:
        async with self._lock_for(agent_id):
            if self._entries.get(agent_id) is not entry or entry.stopping_intentionally:
                return
            code = await self._force_cleanup_entry(
                entry,
                status="crashed",
                stop_reason="heartbeat_timeout",
            )
            self._entries.pop(agent_id, None)
            self._schedule_recovery(
                agent_id,
                previous_attempt=entry.restart_attempt,
                exit_code=code,
                reason="Heartbeat timeout exceeded.",
            )

    async def _handle_unexpected_exit(
        self,
        agent_id: str,
        entry: SupervisedEntry,
        exit_code: int,
        reason: str,
    ) -> None:
        async with self._lock_for(agent_id):
            if self._entries.get(agent_id) is not entry or entry.stopping_intentionally:
                return
            await entry.handle.close()
            self._entries.pop(agent_id, None)
            self._agents.finish_process(
                entry.process_id,
                status="crashed",
                exited_at=utc_now_iso(),
                exit_code=exit_code,
                stop_reason=reason,
            )
            self._schedule_recovery(
                agent_id,
                previous_attempt=entry.restart_attempt,
                exit_code=exit_code,
                reason=f"Worker exited unexpectedly (exit_code={exit_code}).",
            )

    def _schedule_recovery(
        self,
        agent_id: str,
        *,
        previous_attempt: int,
        exit_code: int | None,
        reason: str,
    ) -> None:
        row = self._agents.get_agent(agent_id)
        if not row:
            return
        policy = RestartPolicy(str(row["restart_policy"]))
        max_restarts = int(row["max_restarts"])
        desired = str(row["desired_state"])

        # Runs do not need the helper process, so losing it reports an error but leaves the
        # agent answering. Only the user's Stop or Disable takes it offline.
        if desired != AgentDesiredState.RUNNING.value or policy == RestartPolicy.NEVER:
            self._agents.set_states(
                agent_id,
                AgentLifecycleState.ERROR.value,
                desired,
                last_error=reason,
            )
            self._record_log(
                agent_id,
                level="error",
                source="supervisor.crash",
                message=f"{reason} Policy '{policy.value}' prohibits restart.",
            )
            return

        next_attempt = previous_attempt + 1
        if next_attempt > max_restarts:
            self._agents.set_states(
                agent_id,
                AgentLifecycleState.ERROR.value,
                desired,
                last_error=f"{reason} Max restarts ({max_restarts}) exceeded.",
            )
            self._record_log(
                agent_id,
                level="critical",
                source="supervisor.crash",
                message=f"Max restarts ({max_restarts}) exceeded; agent transitioned to error.",
            )
            return

        base_delay = min(
            self._backoff_cap_sec, self._backoff_base_sec * (2 ** min(previous_attempt, 5))
        )
        jitter = random.uniform(0.0, min(0.5, base_delay * 0.25))
        delay = base_delay + jitter
        self._pending_restarts[agent_id] = (time.monotonic() + delay, next_attempt)
        self._agents.set_states(
            agent_id,
            AgentLifecycleState.RESTARTING.value,
            AgentDesiredState.RUNNING.value,
            last_error=reason,
        )
        self._record_log(
            agent_id,
            level="warning",
            source="supervisor.recovery",
            message=(
                f"{reason} Scheduling restart attempt {next_attempt}/{max_restarts} "
                f"in {delay:.2f}s (backoff_until={_iso_after_seconds(delay)})."
            ),
            payload={"exit_code": exit_code, "attempt": next_attempt},
        )
