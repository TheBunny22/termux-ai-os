import { useCallback, useEffect, useMemo, useState } from "react";
import { systemApi } from "../../api/modules/controlPlane";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { DownloadIcon, RefreshIcon, SearchIcon } from "../../components/ui/Icons";
import { SegmentedControl } from "../../components/ui/SegmentedControl";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { useWebSocketEvents } from "../../hooks/useWebSocket";
import type { WsEnvelope } from "../../api/ws";
import type { AuditEntry, LogEntry, LogLevel } from "../../types/domain";
import { formatRelativeTime } from "../../utils/format";

type LogsTab = "logs" | "audit";

const TAB_OPTIONS: readonly { value: LogsTab; label: string }[] = [
  { value: "logs", label: "Operational Logs" },
  { value: "audit", label: "Audit Trail" },
];

export function LogsPage() {
  const [tab, setTab] = useState<LogsTab>("logs");
  const [levelFilter, setLevelFilter] = useState<"all" | LogLevel>("all");
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const { notify } = useToast();

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [query]);

  const logsLoader = useCallback(
    () => systemApi.queryLogs({ level: levelFilter, q: debouncedQuery, limit: 100 }),
    [levelFilter, debouncedQuery],
  );
  const auditLoader = useCallback(() => systemApi.queryAudit(), []);
  const isEmptyList = useCallback((list: LogEntry[] | AuditEntry[]) => list.length === 0, []);

  const logsRes = useAsyncResource(logsLoader, isEmptyList);
  const auditRes = useAsyncResource(auditLoader, isEmptyList);

  const reloadLogs = logsRes.reload;
  const handleLogEvent = useCallback(
    (evt: WsEnvelope) => {
      if (evt.type === "log.entry") {
        reloadLogs();
      }
    },
    [reloadLogs],
  );
  useWebSocketEvents(["logs"], handleLogEvent);

  const filteredLogs = useMemo(() => {
    if (logsRes.state.status !== "success") return [];
    return logsRes.state.data;
  }, [logsRes.state]);

  const filteredAudit = useMemo(() => {
    if (auditRes.state.status !== "success") return [];
    const q = query.trim().toLowerCase();
    return auditRes.state.data.filter((item) => {
      if (!q) return true;
      return (
        item.action.toLowerCase().includes(q) ||
        item.target.toLowerCase().includes(q) ||
        item.actor.toLowerCase().includes(q)
      );
    });
  }, [auditRes.state, query]);

  const handleExport = () => {
    const payload = tab === "logs" ? filteredLogs : filteredAudit;
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `termux-ai-os-${tab}.json`;
    link.click();
    URL.revokeObjectURL(url);
    notify(`Exported ${payload.length} ${tab} entries.`);
  };

  return (
    <div className="page-stack">
      <div className="toolbar-row">
        <SegmentedControl label="Log view" options={TAB_OPTIONS} value={tab} onChange={setTab} />
        <div className="action-group">
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={() => (tab === "logs" ? logsRes.reload() : auditRes.reload())}
          >
            <RefreshIcon />
            <span>Refresh</span>
          </button>
          <button type="button" className="btn btn-secondary btn-compact" onClick={handleExport}>
            <DownloadIcon />
            <span>Export JSON</span>
          </button>
        </div>
      </div>

      <div className="toolbar-row">
        <div className="search-box">
          <SearchIcon />
          <input
            type="search"
            className="input-plain"
            aria-label="Filter entries"
            placeholder={
              tab === "logs" ? "Search message or source…" : "Search actor, action, or target…"
            }
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>

        {tab === "logs" ? (
          <select
            className="input input-compact"
            aria-label="Filter by log level"
            value={levelFilter}
            onChange={(e) => setLevelFilter(e.target.value as "all" | LogLevel)}
          >
            <option value="all">All Levels</option>
            <option value="info">Info</option>
            <option value="warning">Warning</option>
            <option value="error">Error</option>
            <option value="critical">Critical</option>
          </select>
        ) : null}
      </div>

      {tab === "logs" ? (
        logsRes.state.status === "loading" ? (
          <div className="grouped-card">
            <LoadingState label="Loading operational logs…" />
          </div>
        ) : logsRes.state.status === "error" ? (
          <div className="grouped-card">
            <ErrorState message={logsRes.state.message} onRetry={logsRes.reload} />
          </div>
        ) : filteredLogs.length === 0 ? (
          <div className="grouped-card">
            <EmptyState
              title="No matching log entries"
              description="Logs are written as agents, providers, and plugins are managed."
            />
          </div>
        ) : (
          <div className="grouped-card">
            <ul className="grouped-list">
              {filteredLogs.map((entry) => (
                <li key={entry.id} className="grouped-row">
                  <div className="row-main">
                    <span className="row-title">{entry.message}</span>
                    <span className="row-sub">
                      <span className="mono">{entry.source}</span> ·{" "}
                      {formatRelativeTime(entry.createdAt)}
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
        )
      ) : auditRes.state.status === "loading" ? (
        <div className="grouped-card">
          <LoadingState label="Loading audit trail…" />
        </div>
      ) : auditRes.state.status === "error" ? (
        <div className="grouped-card">
          <ErrorState message={auditRes.state.message} onRetry={auditRes.reload} />
        </div>
      ) : filteredAudit.length === 0 ? (
        <div className="grouped-card">
          <EmptyState
            title="No audit entries found"
            description="Administrative actions are appended here automatically."
          />
        </div>
      ) : (
        <div className="grouped-card">
          <ul className="grouped-list">
            {filteredAudit.map((entry) => (
              <li key={entry.id} className="grouped-row">
                <div className="row-main">
                  <span className="row-title mono">{entry.action}</span>
                  <span className="row-sub">
                    {entry.actor} → <span className="mono">{entry.target}</span> ·{" "}
                    {entry.ipAddress} · {formatRelativeTime(entry.createdAt)}
                  </span>
                </div>
                <StatusBadge
                  label={entry.outcome}
                  tone={
                    entry.outcome === "success"
                      ? "ok"
                      : entry.outcome === "denied"
                        ? "warning"
                        : "error"
                  }
                />
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
