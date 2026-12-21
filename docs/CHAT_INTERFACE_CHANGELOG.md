# Interactive Console Upgrade — Detailed Change Record

- **Date:** 2026-12-21
- **Dependencies Added/Removed:** **None** (zero new npm or Python dependencies).
- **Database Schema Changes:** **None** (reused existing `agent_runs`, `agent_messages`, and `event_logs.run_id`).

## Backend Files
- `backend/app/events/bus.py` — Added `version: int = 1` and optional `sequence: int | None = None` to `DomainEvent` / `EventBus.publish()`.
- `backend/app/db/repositories/runs.py` — Added `WHERE status IN ('queued', 'running')` terminal-state guard in `complete_run()`, `status = 'queued'` guard in `mark_running()`, and `reconcile_orphaned_runs()`.
- `backend/app/db/repositories/system.py` — Added optional `run_id` filter to `query_logs()`.
- `backend/app/services/system_service.py` — Passed optional `run_id` through `query_logs()`.
- `backend/app/services/run_service.py` — Added per-run monotonic sequencing, truthful stage events (`run.queued`, `run.status`, `run.cancel_requested`), `event_logs` persistence, timeout enforcement, empty-response metadata, `retry_run()`, and `reconcile_orphaned_runs()`.
- `backend/app/api/rest/runs.py` — Added `POST /api/v1/agents/{agent_id}/runs/{run_id}/retry`.
- `backend/app/api/rest/agents.py` — Added optional `run_id` and `category` query parameters to `GET /api/v1/agents/{agent_id}/logs`.
- `backend/app/main.py` — Called `run_service.reconcile_orphaned_runs()` during lifespan startup.
- `backend/tests/integration/test_chat_runs.py` — Added backend integration tests for sequencing, persistence, retry, orphan recovery, and terminal-state protection.

## Frontend Files
- `frontend/src/api/ws.ts` — Bounded reconnect with jitter, stop on `4401`, `online`/`offline` listeners, duplicate event-ID suppression, `onReconnect` hook.
- `frontend/src/hooks/useWebSocket.tsx` — Added `useWebSocketReconnect`.
- `frontend/src/api/modules/controlPlane.ts` — Added `runsApi.get`, `runsApi.retry`, `runsApi.activityLogs`, and `metadata` on `BackendMessage`.
- `frontend/src/components/ui/Icons.tsx` — Added `CopyIcon`, `CheckIcon`, `ArrowDownIcon`, `HistoryIcon`, `ChevronDownIcon`.
- `frontend/src/utils/runStatusBadge.ts` — Extracted shared `getRunBadgeTone` helper.
- `frontend/src/features/console/codeHighlight.tsx` — Safe pure-React syntax highlighter.
- `frontend/src/features/console/ChatMarkdown.tsx` — Full zero-dependency GFM Markdown renderer.
- `frontend/src/features/console/ToolActivityCard.tsx` — Collapsible tool call/result card.
- `frontend/src/features/console/ActivityTimeline.tsx` — Compact live status + expandable persisted timeline.
- `frontend/src/features/console/RunsPanel.tsx` — Collapsible run history panel with Retry.
- `frontend/src/features/console/ConsolePage.tsx` — Upgraded full chat workspace.
- `frontend/src/index.css` — Responsive styles, light/dark syntax tokens (`>= 4.5:1`), `prefers-reduced-motion`.
- `frontend/src/test/ConsolePage.test.tsx` — Component & security tests for Markdown, activity, composer, search, and runs panel.
