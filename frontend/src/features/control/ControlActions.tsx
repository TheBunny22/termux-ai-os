import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { WsEnvelope } from "../../api/ws";
import { controlApi, type ControlAction, type ControlActionStatus } from "../../api/modules/control";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { ChevronDownIcon, ShieldIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useWebSocketEvents, useWebSocketReconnect } from "../../hooks/useWebSocket";

const POLL_MS = 30_000;

const STATUS: Record<ControlActionStatus, [string, "ok" | "warning" | "error" | "muted"]> = {
  pending: ["Waiting for you", "warning"],
  applying: ["Working", "warning"],
  applied: ["Done", "ok"],
  refused: ["Refused", "muted"],
  expired: ["Expired", "muted"],
  failed: ["Failed", "error"],
  unknown: ["Check this", "error"],
  undoing: ["Undoing", "warning"],
  undone: ["Undone", "muted"],
};

const NAMES: Record<string, string> = {
  system_prompt: "Instructions",
  slug: "ID",
  state: "State",
  message: "Task",
  run_id: "Run",
  "loop.ask_before": "Asks you first",
};

function fieldName(field: string): string {
  if (NAMES[field]) return NAMES[field];
  const words = field.replace(".", ": ").replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const ASK: Record<string, string> = {
  never: "Never",
  high: "Before high-risk tools",
  medium: "Before medium- and high-risk tools",
  all: "Before every tool",
};

function shown(value: unknown, field: string): string {
  if (field === "loop.ask_before") return ASK[String(value)] ?? "None";
  if (value === 0 && /tokens_per|token_limit/.test(field)) return "No limit";
  if (value === null || value === undefined || value === "") return "None";
  if (Array.isArray(value)) return value.length ? value.join(", ") : "None";
  if (typeof value === "boolean") return value ? "On" : "Off";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function Changes({ action }: { action: ControlAction }) {
  // Something new has no old values, and something that is removed has no new ones.
  const hasBefore = action.changes.some((c) => c.before !== null);
  const hasAfter = action.changes.some((c) => c.after !== null);
  return (
    <dl className="change-list">
      {action.changes.map((change) => (
        <div key={change.field}>
          <dt>{fieldName(change.field)}</dt>
          {hasBefore ? (
            <dd>
              <span className="change-label">{hasAfter ? "Now" : "Will be removed"}</span>
              <span className="change-value">{shown(change.before, change.field)}</span>
            </dd>
          ) : null}
          {hasAfter ? (
            <dd>
              {hasBefore ? <span className="change-label">New</span> : null}
              <span className="change-value change-new">{shown(change.after, change.field)}</span>
            </dd>
          ) : null}
        </div>
      ))}
    </dl>
  );
}

function resultText(action: ControlAction): [string, "success" | "error"] {
  if (action.error) return [`${action.title}: ${action.error}`, "error"];
  const [label] = STATUS[action.status];
  return [`${action.title}: ${label.toLowerCase()}.`, "success"];
}

/** Changes that the Control Center proposed. The values shown are the ones the server applies. */
export function ControlActions({
  agentId,
  showHistory,
}: {
  agentId: string;
  showHistory: boolean;
}) {
  const [actions, setActions] = useState<ControlAction[] | null>(null);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const { notify } = useToast();
  const latest = useRef(0);

  const load = useCallback(() => {
    const request = ++latest.current;
    controlApi.listActions().then(
      (list) => {
        if (request !== latest.current) return;
        setActions(list);
        setError("");
      },
      (err: unknown) => {
        if (request !== latest.current) return;
        setError(err instanceof Error ? err.message : "Could not load the proposed changes.");
      },
    );
  }, []);

  useEffect(() => {
    load();
    const timer = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  const channels = useMemo(() => [`agent:${agentId}`], [agentId]);
  const handleEvent = useCallback(
    (event: WsEnvelope) => {
      if (event.type === "control.actions_changed") load();
    },
    [load],
  );
  useWebSocketEvents(channels, handleEvent);
  useWebSocketReconnect(load);

  const send = async (action: ControlAction, request: () => Promise<ControlAction>) => {
    setBusyId(action.id);
    try {
      const next = await request();
      setActions((prev) => prev && prev.map((a) => (a.id === next.id ? next : a)));
      notify(...resultText(next));
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not send your answer.", "error");
    } finally {
      setBusyId(null);
      load();
    }
  };

  const pending = (actions ?? []).filter((a) => a.status === "pending");
  const past = (actions ?? []).filter((a) => a.status !== "pending");
  if (!showHistory && pending.length === 0 && !error) return null;

  return (
    <div className="control-changes">
      {error ? (
        <ErrorState title="Could not load the proposed changes" message={error} onRetry={load} />
      ) : null}
      {pending.length > 0 ? (
        <section className="page-stack" aria-label="Changes waiting for your approval">
          {pending.map((action) => (
            <article key={action.id} className="approval-card" aria-label={action.title}>
              <div className="action-group">
                <ShieldIcon />
                <strong className="change-value">{action.title}?</strong>
              </div>
              {action.notes.length > 0 ? (
                <ul className="change-notes">
                  {action.notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              ) : null}
              <Changes action={action} />
              <div className="toolbar-row">
                <span className="field-hint">
                  Nothing has changed yet.
                  {action.expires_at
                    ? ` Expires ${new Date(action.expires_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}.`
                    : ""}
                </span>
                <div className="control-actions">
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={busyId !== null}
                    aria-label={`Refuse: ${action.title}`}
                    onClick={() => void send(action, () => controlApi.decide(action.id, false))}
                  >
                    Refuse
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busyId !== null}
                    aria-label={`Approve: ${action.title}`}
                    onClick={() => void send(action, () => controlApi.decide(action.id, true))}
                  >
                    {busyId === action.id ? "Working…" : "Approve"}
                  </button>
                </div>
              </div>
            </article>
          ))}
        </section>
      ) : null}
      {showHistory ? (
        <section className="section-block" aria-label="Recent changes">
          <div className="section-header">
            <h2>Recent Changes</h2>
          </div>
          <div className="grouped-card">
            {actions === null ? (
              error ? null : (
                <LoadingState label="Loading changes…" />
              )
            ) : past.length === 0 ? (
              <EmptyState
                title="No changes yet"
                description="Ask the Control Center to create or change something. You approve it first."
              />
            ) : (
              past.map((action) => (
                <details key={action.id} className="change-row">
                  <summary>
                    <span className="change-value">{action.title}</span>
                    <StatusBadge label={STATUS[action.status][0]} tone={STATUS[action.status][1]} />
                    <ChevronDownIcon width="15" height="15" />
                  </summary>
                  {action.error ? <p className="field-hint">{action.error}</p> : null}
                  <Changes action={action} />
                  {action.undoable ? (
                    <div className="control-actions">
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={busyId !== null}
                        aria-label={`Undo: ${action.title}`}
                        onClick={() => void send(action, () => controlApi.undo(action.id))}
                      >
                        {busyId === action.id ? "Undoing…" : "Undo"}
                      </button>
                    </div>
                  ) : null}
                </details>
              ))
            )}
          </div>
        </section>
      ) : null}
    </div>
  );
}
