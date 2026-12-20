import { useCallback } from "react";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { PlusIcon, RefreshIcon } from "../../components/ui/Icons";
import { PreviewBanner } from "../../components/ui/PreviewBanner";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { useHealthStatus } from "../../hooks/useHealthStatus";
import { mockApi } from "../../mocks/mockApi";
import { getAgentStateBadge } from "../../utils/agentStateBadge";
import { formatRelativeTime } from "../../utils/format";

interface OverviewPageProps {
  onNavigate?: (path: string) => void;
}

async function loadOverviewPreview() {
  const [agents, providers, plugins, mcpServers, logs] = await Promise.all([
    mockApi.listAgents(),
    mockApi.listProviders(),
    mockApi.listPlugins(),
    mockApi.listMcpServers(),
    mockApi.listLogs(),
  ]);
  return { agents, providers, plugins, mcpServers, logs: logs.slice(0, 4) };
}

export function OverviewPage({ onNavigate }: OverviewPageProps) {
  const { state, retry } = useHealthStatus();
  const previewLoader = useCallback(() => loadOverviewPreview(), []);
  const preview = useAsyncResource(previewLoader);

  const runningCount =
    preview.state.status === "success"
      ? preview.state.data.agents.filter((a) => a.lifecycleState === "running").length
      : 0;
  const errorCount =
    preview.state.status === "success"
      ? preview.state.data.agents.filter(
          (a) => a.lifecycleState === "error" || a.lifecycleState === "crashed",
        ).length
      : 0;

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
            <ErrorState
              title="Unable to reach backend"
              message={state.message}
              onRetry={retry}
            />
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
                <button type="button" className="btn btn-secondary" onClick={retry}>
                  <RefreshIcon />
                  <span>Refresh Status</span>
                </button>
              </div>
            </>
          ) : null}
        </div>
      </section>

      <PreviewBanner text="Preview Mode below — Fleet counts, agents, providers, plugins, MCP, logs, metrics, and settings use isolated local mock data until backend milestones M1–M8 land." />

      {preview.state.status === "success" ? (
        <>
          <section className="section-block" aria-labelledby="metrics-heading">
            <div className="section-header">
              <h2 id="metrics-heading">Fleet Summary (Preview)</h2>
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
                <span className="kpi-label">Running Agents</span>
                <span className="kpi-value">{runningCount}</span>
                <span className="kpi-meta">
                  {preview.state.data.agents.length} total registered
                </span>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Agents Needing Attention</span>
                <span className="kpi-value">{errorCount}</span>
                <span className="kpi-meta">Error or crashed state</span>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Active Providers</span>
                <span className="kpi-value">
                  {preview.state.data.providers.filter((p) => p.enabled).length}
                </span>
                <span className="kpi-meta">
                  {preview.state.data.providers.filter((p) => !p.planned).length} configured adapters
                </span>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Plugins & MCP</span>
                <span className="kpi-value">
                  {preview.state.data.plugins.filter((p) => p.enabled).length +
                    preview.state.data.mcpServers.filter((s) => s.status === "connected").length}
                </span>
                <span className="kpi-meta">Enabled plugins & connected servers</span>
              </div>
            </div>
          </section>

          <section className="section-block" aria-labelledby="recent-agents-heading">
            <div className="section-header">
              <h2 id="recent-agents-heading">Agents Snapshot (Preview)</h2>
              {onNavigate ? (
                <button
                  type="button"
                  className="link-btn"
                  onClick={() => onNavigate("/agents")}
                >
                  Manage All
                </button>
              ) : null}
            </div>
            <div className="grouped-card">
              <ul className="grouped-list">
                {preview.state.data.agents.slice(0, 4).map((agent) => {
                  const badge = getAgentStateBadge(agent.lifecycleState);
                  return (
                    <li key={agent.id} className="grouped-row grouped-row-inline">
                      <div className="row-main">
                        <span className="row-title">{agent.name}</span>
                        <span className="row-sub">
                          {agent.slug} · {agent.model}
                        </span>
                      </div>
                      <div className="row-end">
                        <StatusBadge label={badge.label} tone={badge.tone} />
                        {onNavigate ? (
                          <button
                            type="button"
                            className="btn btn-secondary btn-compact"
                            onClick={() => onNavigate(`/agents/${agent.id}`)}
                          >
                            View
                          </button>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          </section>

          <section className="section-block" aria-labelledby="recent-events-heading">
            <div className="section-header">
              <h2 id="recent-events-heading">Recent Events (Preview)</h2>
              {onNavigate ? (
                <button
                  type="button"
                  className="link-btn"
                  onClick={() => onNavigate("/logs")}
                >
                  Open Logs
                </button>
              ) : null}
            </div>
            <div className="grouped-card">
              <ul className="grouped-list">
                {preview.state.data.logs.map((entry) => (
                  <li key={entry.id} className="grouped-row">
                    <div className="row-main">
                      <span className="row-title">{entry.message}</span>
                      <span className="row-sub">
                        {entry.source} · {formatRelativeTime(entry.createdAt)}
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
            </div>
          </section>
        </>
      ) : preview.state.status === "loading" ? (
        <div className="grouped-card">
          <LoadingState label="Loading preview workspace summary…" />
        </div>
      ) : null}
    </div>
  );
}
