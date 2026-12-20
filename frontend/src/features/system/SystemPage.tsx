import { useCallback } from "react";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { RefreshIcon } from "../../components/ui/Icons";
import { PreviewBanner } from "../../components/ui/PreviewBanner";
import { Sparkline } from "../../components/ui/Sparkline";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { mockApi } from "../../mocks/mockApi";
import { formatBytes, formatDuration } from "../../utils/format";

export function SystemPage() {
  const sysLoader = useCallback(() => mockApi.getSystemOverview(), []);
  const agentsLoader = useCallback(() => mockApi.listAgents(), []);

  const sysRes = useAsyncResource(sysLoader);
  const agentsRes = useAsyncResource(agentsLoader);

  if (sysRes.state.status === "loading") {
    return (
      <div className="grouped-card">
        <LoadingState label="Sampling system metrics…" />
      </div>
    );
  }

  if (sysRes.state.status === "error" || sysRes.state.status === "empty") {
    return (
      <div className="grouped-card">
        <ErrorState
          message={
            sysRes.state.status === "error" ? sysRes.state.message : "No metrics available."
          }
          onRetry={sysRes.reload}
        />
      </div>
    );
  }

  const data = sysRes.state.data;
  const memPercent = Math.round(
    (data.latest.memoryUsedMb / Math.max(data.latest.memoryTotalMb, 1)) * 100,
  );
  const diskPercent = Math.round(
    (data.latest.diskUsedGb / Math.max(data.latest.diskTotalGb, 1)) * 100,
  );
  const activeProcesses =
    agentsRes.state.status === "success"
      ? agentsRes.state.data.filter((a) => a.activeProcess !== null)
      : [];

  return (
    <div className="page-stack">
      <PreviewBanner text="Preview Mode — Metrics and sparklines are simulated locally. Real /proc & SQLite stats land in Milestone M8." />

      <div className="toolbar-row">
        <p className="text-muted-sm">{data.environmentLabel}</p>
        <button
          type="button"
          className="btn btn-secondary btn-compact"
          onClick={() => {
            sysRes.reload();
            agentsRes.reload();
          }}
        >
          <RefreshIcon />
          <span>Refresh Metrics</span>
        </button>
      </div>

      <div className="kpi-grid kpi-grid-2">
        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">CPU Utilization</span>
            <span className="kpi-value">{data.latest.cpuPercent}%</span>
          </div>
          <Sparkline values={data.cpuHistory} label="CPU utilization history" tone="accent" />
          <span className="kpi-meta">Rolling 12-sample preview</span>
        </div>

        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Memory Usage</span>
            <span className="kpi-value">{memPercent}%</span>
          </div>
          <Sparkline values={data.memoryHistory} label="Memory usage history" tone="ok" />
          <span className="kpi-meta">
            {data.latest.memoryUsedMb} MB / {data.latest.memoryTotalMb} MB
          </span>
        </div>
      </div>

      <section className="section-block">
        <div className="section-header">
          <h2>Host & Storage</h2>
        </div>
        <div className="grouped-card">
          <dl className="grouped-list">
            <div className="grouped-row">
              <dt className="row-label">Disk Usage</dt>
              <dd className="row-value">
                {data.latest.diskUsedGb} GB / {data.latest.diskTotalGb} GB ({diskPercent}%)
              </dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">SQLite Database Size</dt>
              <dd className="row-value">{data.sqliteSizeMb} MB</dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Uptime</dt>
              <dd className="row-value">{formatDuration(data.uptimeSeconds)}</dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Bind Address</dt>
              <dd className="row-value row-value-mono">{data.bindAddress}</dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Termux Environment</dt>
              <dd className="row-value">
                <StatusBadge
                  label={data.termuxDetected ? "Detected" : "Desktop / Dev"}
                  tone="muted"
                />
              </dd>
            </div>
          </dl>
        </div>
      </section>

      <section className="section-block">
        <div className="section-header">
          <h2>Supervised Agent Processes</h2>
        </div>
        <div className="grouped-card">
          {activeProcesses.length === 0 ? (
            <div className="state-card">
              <h3>No running workers</h3>
              <p>Start an agent from Agent Manager to observe live PID metrics.</p>
            </div>
          ) : (
            <ul className="grouped-list">
              {activeProcesses.map((agent) => (
                <li key={agent.id} className="grouped-row grouped-row-inline">
                  <div className="row-main">
                    <span className="row-title">{agent.name}</span>
                    <span className="row-sub mono">
                      PID {agent.activeProcess?.pid} · Restarts:{" "}
                      {agent.activeProcess?.restartAttempt ?? 0}
                    </span>
                  </div>
                  <div className="row-end">
                    <span className="mono text-muted-sm">
                      {agent.activeProcess ? formatBytes(agent.activeProcess.rssBytes) : "—"} ·{" "}
                      {agent.activeProcess?.cpuPercent ?? 0}% CPU
                    </span>
                    <StatusBadge label="Running" tone="ok" />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </div>
  );
}
