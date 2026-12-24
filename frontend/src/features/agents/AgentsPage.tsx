import { useCallback, useMemo, useState } from "react";
import { agentsApi, type BackendAgent } from "../../api/modules/controlPlane";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import {
  ConsoleIcon,
  PlayIcon,
  PlusIcon,
  RefreshIcon,
  SearchIcon,
  StopIcon,
  TrashIcon,
} from "../../components/ui/Icons";
import { SegmentedControl } from "../../components/ui/SegmentedControl";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { useWebSocketEvents } from "../../hooks/useWebSocket";
import type { WsEnvelope } from "../../api/ws";
import { getAgentStateBadge } from "../../utils/agentStateBadge";
import { formatBytes } from "../../utils/format";

type FilterValue = "all" | "running" | "stopped" | "error";

interface AgentsPageProps {
  onNavigate: (path: string) => void;
}

const FILTER_OPTIONS: readonly { value: FilterValue; label: string }[] = [
  { value: "all", label: "All" },
  { value: "running", label: "Running" },
  { value: "stopped", label: "Stopped" },
  { value: "error", label: "Errors" },
];

export function AgentsPage({ onNavigate }: AgentsPageProps) {
  const loader = useCallback(() => agentsApi.list(), []);
  const isEmpty = useCallback((list: BackendAgent[]) => list.length === 0, []);
  const { state, reload, setData } = useAsyncResource(loader, isEmpty);
  const { notify } = useToast();

  const handleWsEvent = useCallback(
    (evt: WsEnvelope) => {
      if (evt.type === "agent.state_changed") {
        reload();
      }
    },
    [reload],
  );
  useWebSocketEvents(["agents"], handleWsEvent);

  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<FilterValue>("all");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<BackendAgent | null>(null);

  const filtered = useMemo(() => {
    if (state.status !== "success") return [];
    const needle = query.trim().toLowerCase();
    return state.data.filter((agent) => {
      if (filter === "running" && agent.lifecycle_state !== "running") return false;
      if (
        filter === "stopped" &&
        agent.lifecycle_state !== "stopped" &&
        agent.lifecycle_state !== "created" &&
        agent.lifecycle_state !== "disabled"
      ) {
        return false;
      }
      if (
        filter === "error" &&
        agent.lifecycle_state !== "error" &&
        agent.lifecycle_state !== "crashed"
      ) {
        return false;
      }
      if (!needle) return true;
      return (
        agent.name.toLowerCase().includes(needle) ||
        agent.slug.toLowerCase().includes(needle) ||
        agent.model.toLowerCase().includes(needle)
      );
    });
  }, [state, query, filter]);

  const handleLifecycle = async (agent: BackendAgent, action: "start" | "stop" | "restart") => {
    setBusyId(agent.id);
    try {
      const updated =
        action === "start"
          ? await agentsApi.start(agent.id)
          : action === "stop"
            ? await agentsApi.stop(agent.id)
            : await agentsApi.restart(agent.id);
      setData((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
      notify(
        `${agent.name} ${{ start: "started", stop: "stopped", restart: "restarted" }[action]}.`,
      );
    } catch (error) {
      notify(error instanceof Error ? error.message : "Action failed.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    setBusyId(deleteTarget.id);
    try {
      await agentsApi.remove(deleteTarget.id);
      setData((prev) => prev.filter((a) => a.id !== deleteTarget.id));
      notify(`Deleted ${deleteTarget.name}.`);
      setDeleteTarget(null);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Delete failed.", "error");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="page-stack">
      <div className="toolbar-row">
        <div className="search-box">
          <SearchIcon />
          <input
            type="search"
            className="input-plain"
            placeholder="Search agents by name, slug, or model…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Search agents"
          />
        </div>
        <button type="button" className="btn btn-primary" onClick={() => onNavigate("/agents/new")}>
          <PlusIcon />
          <span>Create Agent</span>
        </button>
      </div>

      <SegmentedControl
        label="Filter agents by state"
        options={FILTER_OPTIONS}
        value={filter}
        onChange={setFilter}
      />

      {state.status === "loading" ? (
        <div className="grouped-card">
          <LoadingState label="Loading agents from SQLite…" />
        </div>
      ) : null}

      {state.status === "error" ? (
        <div className="grouped-card">
          <ErrorState message={state.message} onRetry={reload} />
        </div>
      ) : null}

      {state.status === "empty" ? (
        <div className="grouped-card">
          <EmptyState
            title="No agents registered"
            description="Create your first AI agent to launch an isolated supervised worker process."
            actionLabel="Create Agent"
            onAction={() => onNavigate("/agents/new")}
          />
        </div>
      ) : null}

      {state.status === "success" ? (
        filtered.length === 0 ? (
          <div className="grouped-card">
            <EmptyState
              title="No matching agents"
              description="Try clearing your search query or switching the lifecycle filter."
              actionLabel="Clear Filters"
              onAction={() => {
                setQuery("");
                setFilter("all");
              }}
            />
          </div>
        ) : (
          <div className="grouped-card">
            <ul className="grouped-list">
              {filtered.map((agent) => {
                const badge = getAgentStateBadge(agent.lifecycle_state);
                const isBusy = busyId === agent.id;
                const isStarted =
                  agent.desired_state === "running" && agent.lifecycle_state !== "disabled";
                return (
                  <li key={agent.id} className="agent-row">
                    <div className="agent-row-info">
                      <div className="agent-row-title-line">
                        <button
                          type="button"
                          className="agent-name-link"
                          onClick={() => onNavigate(`/agents/${agent.id}`)}
                        >
                          {agent.name}
                        </button>
                        <StatusBadge label={badge.label} tone={badge.tone} />
                      </div>
                      <p className="agent-row-desc">{agent.description || "No description."}</p>
                      <div className="agent-row-meta">
                        <span className="mono">{agent.slug}</span>
                        <span>·</span>
                        <span>{agent.model}</span>
                        {agent.active_process?.pid ? (
                          <>
                            <span>·</span>
                            <span className="mono">
                              PID {agent.active_process.pid}
                              {agent.active_process.rss_bytes
                                ? ` (${formatBytes(agent.active_process.rss_bytes)})`
                                : ""}
                            </span>
                          </>
                        ) : null}
                      </div>
                    </div>

                    <div className="action-group">
                      {isStarted ? (
                        <>
                          <button
                            type="button"
                            className="btn btn-secondary btn-compact"
                            disabled={isBusy}
                            onClick={() => handleLifecycle(agent, "restart")}
                            aria-label={`Restart ${agent.name}`}
                          >
                            <RefreshIcon />
                            <span>Restart</span>
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary btn-compact"
                            disabled={isBusy}
                            onClick={() => handleLifecycle(agent, "stop")}
                            aria-label={`Stop ${agent.name}`}
                          >
                            <StopIcon />
                            <span>Stop</span>
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-secondary btn-compact"
                          disabled={isBusy || agent.lifecycle_state === "disabled"}
                          onClick={() => handleLifecycle(agent, "start")}
                          aria-label={`Start ${agent.name}`}
                        >
                          <PlayIcon />
                          <span>Start</span>
                        </button>
                      )}
                      <button
                        type="button"
                        className="btn btn-secondary btn-compact"
                        onClick={() => onNavigate(`/agents/${agent.id}/console`)}
                        title={`Open console for ${agent.name}`}
                      >
                        <ConsoleIcon width="15" height="15" />
                        <span>Console</span>
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary btn-compact"
                        onClick={() => onNavigate(`/agents/${agent.id}/edit`)}
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        className="icon-btn"
                        disabled={isBusy || isStarted || agent.lifecycle_state === "running"}
                        onClick={() => setDeleteTarget(agent)}
                        aria-label={`Delete ${agent.name}`}
                      >
                        <TrashIcon />
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        )
      ) : null}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title={`Delete ${deleteTarget?.name ?? "agent"}?`}
        description="This permanently deletes the agent configuration from SQLite."
        confirmLabel="Delete Agent"
        destructive
        busy={Boolean(deleteTarget && busyId === deleteTarget.id)}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
