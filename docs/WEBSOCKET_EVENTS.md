# Termux AI OS — WebSocket Event Contract

> **Endpoint:** `GET /api/v1/ws` (authenticated via `tao_session` cookie + `Origin` check, or single-use ticket from `POST /api/v1/auth/ws-ticket`).

---

## 1. Versioned Event Envelope

```json
{
  "version": 1,
  "id": "evt-9b81e2c4-...",
  "type": "run.status",
  "channel": "agent:b14a7f24-...",
  "sequence": 3,
  "timestamp": "2026-12-21T08:50:00.123Z",
  "payload": {
    "run_id": "f2a1c903-...",
    "agent_id": "b14a7f24-...",
    "sequence": 3,
    "status": "running",
    "stage": "connecting_provider",
    "message": "Connecting to configured model provider…"
  }
}
```

- **`version`:** Schema version (`1`).
- **`id`:** Unique event identifier (`evt-<uuid4>`). Used by `RealtimeClient` for duplicate suppression (bounded 512-entry FIFO cache).
- **`conversation_id`:** The chat a run belongs to, on run lifecycle and token events. Clients ignore events from chats that are not open.
- **`sequence`:** Monotonic per-run integer (`1, 2, 3, ...`) attached to run lifecycle and token events (omitted for non-run events). Clients ignore events with `sequence <= lastSeq` for the same `run_id`.
- **Redaction:** Every event payload passes through `security/redaction.py` (`redact_mapping`).

---

## 2. Run Event Types (`agent:<agent_id>` and `run:<run_id>`)

The channels of the system agent and its runs are only for signed-in administrators. Others see them in `denied`.

| Event Type | Persisted to `event_logs`? | Payload Highlights |
|---|---|---|
| `run.queued` | Yes (`info`) | `status="queued"`, `stage="queued"`, `model` |
| `run.started` | Yes (`info`) | `status="running"`, `stage="initializing"`, `model` |
| `run.status` | Yes (`info`) | `stage` (`connecting_provider`, `waiting_approval`, `generating_response`, `saving`), `message` |
| `run.token` | No | `delta` (raw text chunk) |
| `run.usage` | No | `prompt_tokens`, `completion_tokens`, `total_tokens` |
| `run.tool_call` | Via `ToolExecutor` | `tool_name`, redacted `arguments` |
| `run.tool_result` | Via `ToolExecutor` | `tool_name`, `status`, truncated `result`, `duration_ms` |
| `run.cancel_requested` | Yes (`warning`) | `stage="cancel_requested"`, `message` |
| `run.completed` | Yes (`info`) | `status="completed"`, `output_text`, `empty_response`, `latency_ms`, `total_tokens` |
| `run.failed` | Yes (`error`) | `status="failed"\|"timed_out"`, `error_code`, `error_message`, `latency_ms` |
| `run.cancelled` | Yes (`warning`) | `status="cancelled"`, `latency_ms` |

`approvals.changed` on channel `agents` says that the list of waiting approvals changed. It carries no details; clients then read `GET /approvals`.

---

## 3. Reliability, Heartbeat & Reconnection

- **Heartbeat:** Client sends `{ "type": "ping", "ts": "..." }` every 25 s; server replies `{ "type": "pong", "ts": "..." }`.
- **Backpressure:** Server enforces a 256-message bounded queue per subscriber; slow consumers close with `4408 SLOW_CONSUMER`.
- **Reconnection (`frontend/src/api/ws.ts`):**
  - Exponential backoff (`1 s -> 15 s` + jitter), hard cap of **10** attempts.
  - Stops immediately on auth rejection close code **`4401`** (no reconnect loop).
  - Listens for browser `online` / `offline` events on mobile networks.
  - Restores active channel subscriptions and invokes `onReconnect` listeners so `ConsolePage` re-fetches authoritative REST state (`messages`, `runs`, `activityLogs`).
- **Replay limitation:** Token deltas are ephemeral in memory. After a reconnect or page refresh, discrete run lifecycle events are recovered via `GET /api/v1/agents/{agent_id}/logs?category=run&run_id=<run_id>`, and completed responses come from `agent_messages`.
