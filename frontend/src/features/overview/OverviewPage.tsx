import { useCallback, useEffect, useRef } from "react";
import { agentCoreApi } from "../../api/modules/agentCore";
import { systemApi } from "../../api/modules/controlPlane";
import type { WsEnvelope } from "../../api/ws";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { PlusIcon, RefreshIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { useHealthStatus } from "../../hooks/useHealthStatus";
import { useWebSocketEvents, useWebSocketReconnect } from "../../hooks/useWebSocket";
import { formatRelativeTime } from "../../utils/format";
import { WorkforceOffice } from "./WorkforceOffice";

interface OverviewPageProps {
  onNavigate?: (path: string) => void;
}

const CHANNELS = ["*"];
const REFRESH_ON = new Set([
  "run.queued",
  "run.started",
  "run.completed",
  "run.failed",
  "run.cancelled",
]);
const REFRESH_DELAY_MS = 400;

export function OverviewPage({ onNavigate }: OverviewPageProps) {
  const { state, retry } = useHealthStatus();
  const overviewLoader = useCallback(() => systemApi.getOverview(), []);
  const overview = useAsyncResource(overviewLoader);
  const workforceLoader = useCallback(
    () => agentCoreApi.getWorkforceStats().catch(() => null),
    [],
  );
  const workforce = useAsyncResource(workforceLoader);

  // Replace the numbers in place: a loading state would close the office on every event.
  const setOverview = overview.setData;
  const setWorkforce = workforce.setData;
  const timer = useRef<number | undefined>(undefined);
  const refresh = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      overviewLoader().then(setOverview, () => undefined);
      workforceLoader().then((stats) => {
        if (stats) setWorkforce(stats);
      }, () => undefined);
    }, REFRESH_DELAY_MS);
  }, [overviewLoader, workforceLoader, setOverview, setWorkforce]);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const handleEvent = useCallback(
    (evt: WsEnvelope) => {
      if (REFRESH_ON.has(evt.type)) refresh();
    },
    [refresh],
  );
  useWebSocketEvents(CHANNELS, handleEvent);
  useWebSocketReconnect(refresh);

  return (
    <div className="overview-stack">
      <section className="section-block" aria-labelledby="control-plane-heading">
        <div className="section-header">
          <h2 id="control-plane-heading">Backend Control Plane (Live)</h2>
          {state.status === "success" ? (
            <StatusBadge label="Online" tone="ok" />
          ) : state.status === "error" ? (
            <StatusBadge label="Offline" tone="error" />
          ) : state.status === "empty" ? (
            <StatusBadge label="No Data" tone="muted" />
          ) : (
            <StatusBadge label="Checking" tone="warning" />
          )}
        </div>

        <div className="grouped-card">
          {state.status === "loading" ? (
            <LoadingState label="Checking FastAPI health endpoint…" />
          ) : null}

          {state.status === "empty" ? (
            <EmptyState
              title="No health data returned"
              description="The backend responded without a status payload."
              actionLabel="Check Again"
              onAction={retry}
            />
          ) : null}

          {state.status === "error" ? (
            <ErrorState title="Unable to reach backend" message={state.message} onRetry={retry} />
          ) : null}

          {state.status === "success" ? (
            <>
              <dl className="grouped-list">
                <div className="grouped-row">
                  <dt className="row-label">Service</dt>
                  <dd className="row-value">{state.data.service}</dd>
                </div>
                <div className="grouped-row">
                  <dt className="row-label">Status</dt>
                  <dd className="row-value">{state.data.status}</dd>
                </div>
                <div className="grouped-row">
                  <dt className="row-label">Environment</dt>
                  <dd className="row-value">{state.data.environment}</dd>
                </div>
                <div className="grouped-row">
                  <dt className="row-label">Server Time (UTC)</dt>
                  <dd className="row-value row-value-mono">
                    {new Date(state.data.timestamp).toISOString()}
                  </dd>
                </div>
              </dl>
              <div className="row-actions">
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => {
                    retry();
                    overview.reload();
                    workforce.reload();
                  }}
                >
                  <RefreshIcon />
                  <span>Refresh Status</span>
                </button>
              </div>
            </>
          ) : null}
        </div>
      </section>

      {overview.state.status === "loading" ? (
        <div className="grouped-card">
          <LoadingState label="Loading SQLite control-plane summary…" />
        </div>
      ) : null}

      {overview.state.status === "error" ? (
        <div className="grouped-card">
          <ErrorState
            title="Could not load system overview"
            message={overview.state.message}
            onRetry={overview.reload}
          />
        </div>
      ) : null}

      {overview.state.status === "success" ? (
        <>
          <section className="section-block" aria-labelledby="metrics-heading">
            <div className="section-header">
              <h2 id="metrics-heading">SQLite Registry Summary (Live)</h2>
              {onNavigate ? (
                <button
                  type="button"
                  className="btn btn-primary btn-compact"
                  onClick={() => onNavigate("/agents/new")}
                >
                  <PlusIcon />
                  <span>New Agent</span>
                </button>
              ) : null}
            </div>

            <div className="kpi-grid">
              <div className="kpi-card">
                <span className="kpi-label">Registered Agents</span>
                <span className="kpi-value">{overview.state.data.agents_total}</span>
                <span className="kpi-meta">
                  {overview.state.data.agents_running} running · {overview.state.data.agents_error}{" "}
                  error
                </span>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Providers</span>
                <span className="kpi-value">{overview.state.data.providers_total}</span>
                <span className="kpi-meta">
                  {overview.state.data.providers_configured} with encrypted key
                </span>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Plugins</span>
                <span className="kpi-value">{overview.state.data.plugins_total}</span>
                <span className="kpi-meta">{overview.state.data.plugins_enabled} enabled</span>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">MCP Servers</span>
                <span className="kpi-value">{overview.state.data.mcp_servers_total}</span>
                <span className="kpi-meta">{overview.state.data.tools_total} registered tools</span>
              </div>
            </div>
          </section>

          {workforce.state.status === "success" && workforce.state.data ? (
            <>
              <section className="section-block" aria-labelledby="workforce-stats-heading">
                <div className="section-header">
                  <h2 id="workforce-stats-heading">Live Execution & Usage</h2>
                </div>
                <div className="kpi-grid">
                  <div className="kpi-card">
                    <span className="kpi-label">Workforce</span>
                    <span className="kpi-value">{workforce.state.data.agents_active} active</span>
                    <span className="kpi-meta">
                      {workforce.state.data.agents_idle} idle · {workforce.state.data.agents_queued} queued ·{" "}
                      {workforce.state.data.agents_failed} failed
                    </span>
                  </div>
                  <div className="kpi-card">
                    <span className="kpi-label">Runs</span>
                    <span className="kpi-value">{workforce.state.data.runs_completed}</span>
                    <span className="kpi-meta">
                      {workforce.state.data.runs_active} active · {workforce.state.data.runs_failed} failed
                      {workforce.state.data.avg_duration_ms !== null
                        ? ` · avg ${workforce.state.data.avg_duration_ms} ms`
                        : ""}
                    </span>
                  </div>
                  <div className="kpi-card">
                    <span className="kpi-label">Provider Tokens</span>
                    <span className="kpi-value">
                      {workforce.state.data.total_tokens.toLocaleString()}
                    </span>
                    <span className="kpi-meta">
                      {workforce.state.data.total_prompt_tokens.toLocaleString()} in ·{" "}
                      {workforce.state.data.total_completion_tokens.toLocaleString()} out
                    </span>
                  </div>
                  <div className="kpi-card">
                    <span className="kpi-label">Tools & Memory</span>
                    <span className="kpi-value">{workforce.state.data.tool_calls_total} calls</span>
                    <span className="kpi-meta">
                      {workforce.state.data.tool_failures_total} failed ·{" "}
                      {workforce.state.data.memories_total} memories
                    </span>
                  </div>
                </div>
              </section>

              <WorkforceOffice
                agents={workforce.state.data.agents}
                memoriesTotal={workforce.state.data.memories_total}
                toolsEnabled={workforce.state.data.tools_enabled}
                onNavigate={onNavigate}
              />
            </>
          ) : null}

          <section className="section-block" aria-labelledby="recent-events-heading">
            <div className="section-header">
              <h2 id="recent-events-heading">Recent Events (Live)</h2>
              {onNavigate ? (
                <button type="button" className="link-btn" onClick={() => onNavigate("/logs")}>
                  Open Logs
                </button>
              ) : null}
            </div>
            <div className="grouped-card">
              {overview.state.data.recent_logs.length === 0 ? (
                <EmptyState
                  title="No events recorded yet"
                  description="Events will appear here as agents, providers, plugins, and MCP servers are configured."
                />
              ) : (
                <ul className="grouped-list">
                  {overview.state.data.recent_logs.map((entry) => (
                    <li key={entry.id} className="grouped-row">
                      <div className="row-main">
                        <span className="row-title">{entry.message}</span>
                        <span className="row-sub">
                          {entry.source} · {formatRelativeTime(entry.created_at)}
                        </span>
                      </div>
                      <StatusBadge
                        label={entry.level}
                        tone={
                          entry.level === "error" || entry.level === "critical"
                            ? "error"
                            : entry.level === "warning"
                              ? "warning"
                              : "muted"
                        }
                      />
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}
