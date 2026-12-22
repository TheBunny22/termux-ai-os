import type { BackendRun } from "../../api/modules/controlPlane";
import { EmptyState } from "../../components/states/EmptyState";
import { RefreshIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { formatRelativeTime } from "../../utils/format";
import { getRunBadgeTone } from "../../utils/runStatusBadge";

interface RunsPanelProps {
  runs: BackendRun[];
  activeRunId: string | null;
  onSelectRun: (run: BackendRun) => void;
  onRetryRun: (run: BackendRun) => void;
  disableRetry: boolean;
}

const TERMINAL = new Set(["completed", "failed", "cancelled", "timed_out"]);

export function RunsPanel({
  runs,
  activeRunId,
  onSelectRun,
  onRetryRun,
  disableRetry,
}: RunsPanelProps) {
  return (
    <aside className="chat-runs-panel" aria-label="Run history">
      <div className="chat-runs-header">
        <h3>Run History</h3>
        <span className="badge badge-muted mono">{runs.length}</span>
      </div>
      {runs.length === 0 ? (
        <EmptyState
          title="No runs yet"
          description="Send a prompt to create the first run for this agent."
        />
      ) : (
        <ul className="chat-runs-list">
          {runs.map((run) => {
            const selected = run.id === activeRunId;
            const canRetry = TERMINAL.has(run.status);
            return (
              <li
                key={run.id}
                className={`chat-run-item ${selected ? "chat-run-item-active" : ""}`}
              >
                <button
                  type="button"
                  className="chat-run-select"
                  onClick={() => onSelectRun(run)}
                >
                  <div className="chat-run-top">
                    <StatusBadge label={run.status} tone={getRunBadgeTone(run.status)} />
                    <span className="chat-run-time mono">{formatRelativeTime(run.created_at)}</span>
                  </div>
                  <p className="chat-run-preview">
                    {run.input_text.length > 90
                      ? `${run.input_text.slice(0, 90)}…`
                      : run.input_text}
                  </p>
                  <div className="chat-run-meta mono">
                    {run.latency_ms !== null ? `${run.latency_ms} ms` : "—"}
                    {run.total_tokens !== null ? ` · ${run.total_tokens} tok` : ""}
                  </div>
                </button>
                {canRetry ? (
                  <button
                    type="button"
                    className="btn btn-secondary btn-compact chat-run-retry"
                    onClick={() => onRetryRun(run)}
                    disabled={disableRetry}
                    aria-label={`Retry run ${run.id}`}
                  >
                    <RefreshIcon width="13" height="13" />
                    <span>Retry</span>
                  </button>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </aside>
  );
}
