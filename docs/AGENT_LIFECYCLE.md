# Termux AI OS — Agent Lifecycle & Process Supervision

> **Status:** Phase 4 Implemented (`runtime/interface.py`, `runtime/protocol.py`, `runtime/worker.py`, `runtime/subprocess_driver.py`, `runtime/supervisor.py`, `runtime/log_writer.py`, `runtime/resources.py`)  
> **Core Principle:** Every running agent is an independently supervised OS subprocess (`python -m app.runtime.worker`) managed through a pluggable `AgentRuntimeDriver` / `RuntimeRegistry` interface. Workers hold **no database connection** and **no raw provider API keys**.

---

## 1. Agent Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> created
    created --> starting : start() / desired=running
    starting --> running : IPC ready handshake
    starting --> crashed : exit / startup timeout
    starting --> error : fatal config error
    running --> stopping : stop() / restart()
    stopping --> stopped : graceful exit / force kill
    running --> crashed : unexpected exit / heartbeat timeout
    crashed --> restarting : policy allows & retries left
    crashed --> error : policy=never OR max_restarts exceeded
    restarting --> starting : backoff elapsed
    restarting --> stopping : stop() requested during backoff
    stopped --> starting : start()
    error --> starting : explicit start() / restart()
    created --> disabled : disable()
    stopped --> disabled : disable()
    crashed --> disabled : disable()
    error --> disabled : disable()
    disabled --> stopped : enable()
```

### Canonical States

| State | Meaning | Active PID? | Accepts New Runs? |
|-------|---------|-------------|-------------------|
| `created` | Persisted in DB; never launched | No | No |
| `starting` | Process spawned; awaiting IPC `ready` handshake (default timeout: 15 s) | Yes | No |
| `running` | Healthy worker emitting heartbeats | Yes | Yes (up to `max_concurrent_runs`) |
| `stopping` | Graceful `shutdown` IPC sent; waiting before kill escalation | Yes | No |
| `stopped` | Cleanly stopped (`desired_state = stopped`) | No | No |
| `restarting` | Waiting out exponential backoff before respawn | No | No |
| `crashed` | Unexpected exit or missed heartbeat threshold | No | No |
| `error` | Fatal configuration error or `max_restarts` exhausted | No | No |
| `disabled` | Administratively disabled; supervisor ignores on reconciliation | No | No |

**Runs follow the desired state.** A run, retry, delegated task, or schedule is accepted only when `desired_state` is `running`; otherwise the answer is `409` with the text "Start '<name>' first". Agents that were never started, including those from earlier versions, need one Start. A brief worker restart does not block runs.

An agent without its own restart policy uses the default from Settings.

---

## 2. Desired State Reconciliation

Every agent stores both:
- **`desired_state`:** `running | stopped | disabled` (persisted intent)
- **`lifecycle_state`:** observed runtime truth

The supervisor runs a lightweight reconciliation loop (default every 2 s):
1. On **control-plane startup**, any `agent_processes` rows still marked `starting`/`running`/`stopping` from a prior crash/Android kill are reconciled:
   - Marked `crashed` with `stop_reason = "control_plane_restart"`.
   - Agents with `desired_state = running` and eligible `restart_policy` are queued for controlled staggered startup (to avoid Android CPU/RAM spikes).
2. During steady state:
   - Checks missed heartbeats (`now - last_heartbeat_at > 3 * heartbeat_interval_sec`).
   - Checks exited child processes and records `exit_code`.
   - Respects `max_running_agents` global capacity limit before spawning.
   - The restart counter is not reset while an agent runs; a manual start begins again at `0`.

---

## 3. Process Isolation & Spawn Contract

When launching an agent, `ProcessHandle` enforces:

1. **Command:** `[sys.executable, "-m", "app.runtime.worker", "--agent-id", agent_id, "--process-id", process_id]` (strict `argv` list, `shell=False` always).
2. **Working Directory:** Canonicalized `$TERMUX_AI_OS_DATA_DIR/workspaces/agents/<agent_id>/` (created if missing, verified inside allowed root via `path_guard`, symlink escapes rejected).
3. **Scrubbed Environment:** Worker inherits **only** minimal safe variables (`PATH` restricted, `HOME` set to workspace or safe dir, `LANG`/`LC_ALL=C.UTF-8`, `PYTHONUTF8=1`, `TERMUX_AI_OS_WORKER=1`). **Never** passes provider API keys, master key, DB path, or session secrets.
4. **Resource Guardrails:**
   - Runs are limited in the control plane (iterations, tool calls, tokens, output size, run timeout).
   - Best-effort POSIX `resource.setrlimit` on Linux/Termux where permitted by Android kernel (gracefully skipped with warning if denied).
   - Windows compatibility during dev: skips POSIX-only `setrlimit`/`SIGTERM` specifics and uses `process.terminate()` fallback.
5. **Bounded Stderr Capture:** `stderr` is drained asynchronously by the supervisor, redacted, written to rotating JSONL files (`5 MB x 3` per agent), and emitted as `agent.log` events (capped per line).

---

## 4. IPC Protocol (Supervisor <-> Worker)

> **Implemented today:** `init`, `heartbeat.ack`, `shutdown`, `ready`, `heartbeat`, `log`, and `goodbye`. The `run.*`, `llm.*`, and `tool.*` messages and the broker below are a design only: runs execute in the control plane (section 8).

Transport: **Newline-Delimited JSON (NDJSON)** over private `stdin` / `stdout` pipes.
- Why NDJSON over pipes? Zero extra open TCP ports, works identically on Windows dev and Termux Android, automatic EOF detection when either side dies, easy to fuzz/unit test.
- Max single IPC frame size: **1 MB** (oversized frames trigger structured error and worker termination).

### Supervisor -> Worker Messages

| Type | Payload Summary |
|------|-----------------|
| `init` | Agent config snapshot (slug, model, system prompt, parameters, allowed tool schemas — **no secrets**) |
| `run.start` | `{ run_id, input_text, history_messages }` |
| `run.cancel` | `{ run_id }` |
| `llm.stream_chunk` | Brokered provider response delta for active `request_id` |
| `llm.result` | Final brokered completion / usage / normalized error |
| `tool.result` | Brokered tool execution result / normalized error |
| `heartbeat.ack` | Timestamp acknowledgment |
| `shutdown` | Graceful stop request (`deadline_ms`) |

### Worker -> Supervisor Messages

| Type | Payload Summary |
|------|-----------------|
| `ready` | `{ process_id, pid, protocol_version }` |
| `heartbeat` | `{ process_id, active_runs, rss_bytes?, uptime_sec }` |
| `llm.request` | `{ request_id, run_id, messages, tool_names, stream: true }` |
| `tool.invoke` | `{ request_id, run_id, tool_name, arguments }` |
| `run.event` | `{ run_id, event: "token"|"status", data }` |
| `run.complete` | `{ run_id, output_text, usage }` |
| `run.failed` | `{ run_id, error_code, message }` |
| `log` | `{ level, message, fields }` |
| `goodbye` | Clean shutdown confirmation |

### Broker Enforcement (design only, not implemented)
Whenever the worker sends `llm.request` or `tool.invoke`:
1. Supervisor verifies `run_id` belongs to this `agent_id` and is still active (not cancelled/timed out).
2. For `llm.request`: looks up the agent's bound `provider_id`, decrypts key inside memory strictly for the duration of the outbound HTTPS call, applies token/timeout limits, streams chunks back via `llm.stream_chunk`, and records token usage.
3. For `tool.invoke`: validates tool exists in `ToolRegistry`, is globally enabled, **and** is explicitly allowed in `agent_permissions` (default-deny), validates arguments against `input_schema_json`, executes inside `ToolExecutor` with timeout + output cap + workspace path guard.

---

## 5. Graceful Stop & Kill Escalation

1. Set `lifecycle_state = stopping`, persist `stop_reason`.
2. Mark active runs as cancelling (grace period default: 5 s).
3. Send `shutdown` IPC frame (`deadline_ms = 5000`).
4. Wait up to **5 s** for `goodbye` + clean exit.
5. If still alive: send `SIGTERM` (POSIX) / `terminate()` (Windows); wait up to **3 s**.
6. If still alive: send `SIGKILL` (POSIX) / `kill()` (Windows); kill child process group if spawned with `start_new_session=True`.
7. Close pipes, update `agent_processes` (`status`, `exited_at`, `exit_code`), set `lifecycle_state = stopped`, emit `agent.state_changed`.

---

## 6. Restart Policies & Exponential Backoff

| Policy | Behavior on Unexpected Crash | Behavior on Clean Stop (`desired=stopped`) |
|--------|------------------------------|--------------------------------------------|
| `never` | Transition to `error`; do not restart | Stay `stopped` |
| `on_failure` | Restart with backoff up to `max_restarts`, then `error` | Stay `stopped` |
| `always` | Always restart with backoff up to `max_restarts` (prevents tight crash loops), then `error` | Stay `stopped` |

**Backoff Formula:**
```text
delay_sec = min(60, 2 ** min(restart_attempt, 6)) + random.uniform(0, 1.0)
```
Progression: ~2 s -> 4 s -> 8 s -> 16 s -> 32 s -> 60 s (capped with jitter).

---

## 7. Android / Termux Supervision Considerations

- **Staggered startup:** Max 1 agent spawned per second during bulk recovery to prevent mobile CPU spikes and ANR/LMK pressure.
- **Orphan cleanup:** Workers exit immediately if `stdin` hits EOF (control plane died), preventing zombie Python processes eating Android battery.
- **Process group cleanup:** POSIX `start_new_session=True` allows terminating stubborn trees cleanly.
- **Memory sampling:** Uses `/proc/<pid>/status` (`VmRSS`) on Termux/Linux with graceful fallback to `null` if unavailable (no mandatory `psutil` C build dependency).

---

## 8. Agent Run Lifecycle (`services/run_service.py`)

Note: LLM runs currently execute inside the FastAPI control plane (`asyncio.create_task`) rather than inside the heartbeat-only worker subprocess.

```mermaid
stateDiagram-v2
    [*] --> queued : create_run()
    queued --> running : _execute_run() / mark_running()
    queued --> cancelled : cancel_run() before start
    running --> completed : stream finished + persisted
    running --> failed : provider/config error or CONTROL_PLANE_RESTART
    running --> cancelled : cooperative cancel / shutdown
    running --> timed_out : run_timeout_sec exceeded (RUN_TIMEOUT)
```

- **Real stage milestones (`run.status`):** `queued` -> `initializing` -> `connecting_provider` -> `generating_response` (on first token delta) -> `saving` -> terminal status. A run that waits for a person is in `waiting_approval`.
- **Terminal-state guard:** `RunRepository.complete_run()` updates rows strictly `WHERE id = ? AND status IN ('queued', 'running')`, preventing late or duplicate writes from clobbering terminal state.
- **Startup orphan recovery:** `RunService.reconcile_orphaned_runs()` runs during FastAPI lifespan startup and marks stale `queued`/`running` rows as `failed` (`CONTROL_PLANE_RESTART`).
- **Retry:** `POST /api/v1/agents/{agent_id}/runs/{run_id}/retry` creates a fresh run from any terminal run's prompt using the exact same RBAC (`operator`), scope (`runs:execute`), concurrency cap, and audit checks.
- **Activity persistence:** Discrete non-token lifecycle events persist in `event_logs` (`category="run"`, redacted).
