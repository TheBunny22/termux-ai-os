import { useCallback } from "react";
import { systemApi } from "../../api/modules/controlPlane";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { RefreshIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { formatBytes } from "../../utils/format";

export function SystemPage() {
  const loader = useCallback(async () => {
    const [info, metrics] = await Promise.all([systemApi.getInfo(), systemApi.getMetrics()]);
    return { info, metrics };
  }, []);

  const res = useAsyncResource(loader);

  if (res.state.status === "loading") {
    return (
      <div className="grouped-card">
        <LoadingState label="Loading live system status…" />
      </div>
    );
  }

  if (res.state.status === "error" || res.state.status === "empty") {
    return (
      <div className="grouped-card">
        <ErrorState
          message={res.state.status === "error" ? res.state.message : "No metrics available."}
          onRetry={res.reload}
        />
      </div>
    );
  }

  const { info, metrics } = res.state.data;

  return (
    <div className="page-stack">
      <div className="toolbar-row">
        <p className="text-muted-sm">Live FastAPI & SQLite telemetry (no simulated charts).</p>
        <button type="button" className="btn btn-secondary btn-compact" onClick={res.reload}>
          <RefreshIcon />
          <span>Refresh</span>
        </button>
      </div>

      <div className="kpi-grid">
        <div className="kpi-card">
          <span className="kpi-label">SQLite DB Size</span>
          <span className="kpi-value">{formatBytes(metrics.sqlite_size_bytes)}</span>
          <span className="kpi-meta">WAL mode enabled</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Registered Agents</span>
          <span className="kpi-value">{metrics.agents_total}</span>
          <span className="kpi-meta">{metrics.agents_running} running</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Active Runs</span>
          <span className="kpi-value">{metrics.active_runs}</span>
          <span className="kpi-meta">Streaming runs active</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Host Memory</span>
          <span className="kpi-value">
            {metrics.memory_used_bytes !== null && metrics.memory_total_bytes
              ? `${Math.round((metrics.memory_used_bytes / metrics.memory_total_bytes) * 100)}%`
              : "N/A"}
          </span>
          <span className="kpi-meta">
            {metrics.memory_used_bytes !== null && metrics.memory_total_bytes !== null
              ? `${formatBytes(metrics.memory_used_bytes)} / ${formatBytes(metrics.memory_total_bytes)}`
              : "Linux/Termux /proc only"}
          </span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Control Plane RSS</span>
          <span className="kpi-value">
            {metrics.process_rss_bytes !== null ? formatBytes(metrics.process_rss_bytes) : "N/A"}
          </span>
          <span className="kpi-meta">
            {metrics.load_average_1m !== null
              ? `1m load avg ${metrics.load_average_1m.toFixed(2)}`
              : "Unavailable on host"}
          </span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Disk Used</span>
          <span className="kpi-value">
            {metrics.disk_used_bytes !== null && metrics.disk_total_bytes
              ? `${Math.round((metrics.disk_used_bytes / metrics.disk_total_bytes) * 100)}%`
              : "N/A"}
          </span>
          <span className="kpi-meta">
            {metrics.disk_used_bytes !== null && metrics.disk_total_bytes !== null
              ? `${formatBytes(metrics.disk_used_bytes)} / ${formatBytes(metrics.disk_total_bytes)}`
              : "Unavailable on host"}
          </span>
        </div>
      </div>

      <section className="section-block">
        <div className="section-header">
          <h2>Runtime Environment</h2>
        </div>
        <div className="grouped-card">
          <dl className="grouped-list">
            <div className="grouped-row">
              <dt className="row-label">Service</dt>
              <dd className="row-value">{info.service}</dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Environment</dt>
              <dd className="row-value">{info.environment}</dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Python Version</dt>
              <dd className="row-value row-value-mono">{info.python_version}</dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Platform</dt>
              <dd className="row-value">{info.platform}</dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Bind Address</dt>
              <dd className="row-value row-value-mono">
                {info.bind_host}:{info.bind_port}
              </dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Termux Detected</dt>
              <dd className="row-value">
                <StatusBadge
                  label={info.termux_detected ? "Yes" : "No (Dev/Host)"}
                  tone={info.termux_detected ? "ok" : "muted"}
                />
              </dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Process Supervisor</dt>
              <dd className="row-value">
                <StatusBadge
                  label={info.runtime_execution_implemented ? "Active" : "Planned (M5)"}
                  tone={info.runtime_execution_implemented ? "ok" : "muted"}
                />
              </dd>
            </div>
          </dl>
        </div>
      </section>
    </div>
  );
}
