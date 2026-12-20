import { useCallback, useState } from "react";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import {
  ChevronLeftIcon,
  PlayIcon,
  RefreshIcon,
  StopIcon,
  TrashIcon,
} from "../../components/ui/Icons";
import { PreviewBanner } from "../../components/ui/PreviewBanner";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Switch } from "../../components/ui/Switch";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { mockApi } from "../../mocks/mockApi";
import { getAgentStateBadge } from "../../utils/agentStateBadge";
import { formatBytes, formatRelativeTime } from "../../utils/format";

interface AgentDetailsPageProps {
  agentId: string;
  onNavigate: (path: string) => void;
}

export function AgentDetailsPage({ agentId, onNavigate }: AgentDetailsPageProps) {
  const loader = useCallback(() => mockApi.getAgent(agentId), [agentId]);
  const { state, reload, setData } = useAsyncResource(loader);
  const { notify } = useToast();
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const runAction = async (
    action: "start" | "stop" | "restart" | "disable" | "enable",
  ) => {
    setBusy(true);
    try {
      const updated = await mockApi.transitionAgent(agentId, action);
      setData(updated);
      notify(`Agent ${action} completed (preview).`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Action failed.", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleTogglePerm = async (permissionId: string) => {
    try {
      const updated = await mockApi.toggleAgentPermission(agentId, permissionId);
      setData(updated);
      notify("Permission grant updated (preview).");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Update failed.", "error");
    }
  };

  const handleDelete = async () => {
    setBusy(true);
    try {
      await mockApi.deleteAgent(agentId);
      notify("Agent deleted (preview).");
      onNavigate("/agents");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Delete failed.", "error");
    } finally {
      setBusy(false);
      setConfirmDelete(false);
    }
  };

  if (state.status === "loading") {
    return (
      <div className="grouped-card">
        <LoadingState label="Loading agent details…" />
      </div>
    );
  }

  if (state.status === "error" || state.status === "empty") {
    return (
      <div className="page-stack">
        <button type="button" className="btn btn-secondary btn-compact" onClick={() => onNavigate("/agents")}>
          <ChevronLeftIcon />
          <span>Back to Agents</span>
        </button>
        <div className="grouped-card">
          <ErrorState
            title="Agent unavailable"
            message={state.status === "error" ? state.message : "No agent record found."}
            onRetry={reload}
          />
        </div>
      </div>
    );
  }

  const agent = state.data;
  const badge = getAgentStateBadge(agent.lifecycleState);
  const isRunning = agent.lifecycleState === "running";
  const isDisabled = agent.lifecycleState === "disabled";

  return (
    <div className="page-stack">
      <PreviewBanner />

      <div className="toolbar-row">
        <button type="button" className="btn btn-secondary btn-compact" onClick={() => onNavigate("/agents")}>
          <ChevronLeftIcon />
          <span>All Agents</span>
        </button>
        <div className="action-group">
          {isRunning ? (
            <>
              <button type="button" className="btn btn-secondary btn-compact" disabled={busy} onClick={() => runAction("restart")}>
                <RefreshIcon />
                <span>Restart</span>
              </button>
              <button type="button" className="btn btn-secondary btn-compact" disabled={busy} onClick={() => runAction("stop")}>
                <StopIcon />
                <span>Stop</span>
              </button>
            </>
          ) : isDisabled ? (
            <button type="button" className="btn btn-primary btn-compact" disabled={busy} onClick={() => runAction("enable")}>
              Enable
            </button>
          ) : (
            <button type="button" className="btn btn-primary btn-compact" disabled={busy} onClick={() => runAction("start")}>
              <PlayIcon />
              <span>Start</span>
            </button>
          )}
          <button type="button" className="btn btn-secondary btn-compact" onClick={() => onNavigate(`/agents/${agent.id}/edit`)}>
            Edit
          </button>
          <button type="button" className="btn btn-secondary btn-compact" onClick={() => onNavigate(`/agents/${agent.id}/console`)}>
            Console
          </button>
        </div>
      </div>

      <section className="section-block">
        <div className="section-header">
          <h2>{agent.name}</h2>
          <StatusBadge label={badge.label} tone={badge.tone} />
        </div>
        <div className="grouped-card">
          <dl className="grouped-list">
            <div className="grouped-row">
              <dt className="row-label">Slug</dt>
              <dd className="row-value row-value-mono">{agent.slug}</dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Model</dt>
              <dd className="row-value">{agent.model}</dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Desired State</dt>
              <dd className="row-value">{agent.desiredState}</dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Restart Policy</dt>
              <dd className="row-value">
                {agent.restartPolicy} (max {agent.maxRestarts})
              </dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Workspace</dt>
              <dd className="row-value row-value-mono">{agent.workspaceDir}</dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Last Updated</dt>
              <dd className="row-value">{formatRelativeTime(agent.updatedAt)}</dd>
            </div>
            {agent.lastError ? (
              <div className="grouped-row">
                <dt className="row-label">Last Error</dt>
                <dd className="row-value text-error">{agent.lastError}</dd>
              </div>
            ) : null}
          </dl>
        </div>
      </section>

      <section className="section-block">
        <div className="section-header">
          <h2>Runtime Process</h2>
        </div>
        <div className="grouped-card">
          {agent.activeProcess ? (
            <dl className="grouped-list">
              <div className="grouped-row">
                <dt className="row-label">OS PID</dt>
                <dd className="row-value row-value-mono">{agent.activeProcess.pid}</dd>
              </div>
              <div className="grouped-row">
                <dt className="row-label">Memory (RSS)</dt>
                <dd className="row-value">{formatBytes(agent.activeProcess.rssBytes)}</dd>
              </div>
              <div className="grouped-row">
                <dt className="row-label">CPU</dt>
                <dd className="row-value">{agent.activeProcess.cpuPercent}%</dd>
              </div>
              <div className="grouped-row">
                <dt className="row-label">Last Heartbeat</dt>
                <dd className="row-value">{formatRelativeTime(agent.activeProcess.lastHeartbeatAt)}</dd>
              </div>
              <div className="grouped-row">
                <dt className="row-label">Restart Attempt</dt>
                <dd className="row-value">{agent.activeProcess.restartAttempt}</dd>
              </div>
            </dl>
          ) : (
            <div className="state-card">
              <h3>No active process</h3>
              <p>Start this agent to launch an isolated supervised worker process.</p>
            </div>
          )}
        </div>
      </section>

      <section className="section-block">
        <div className="section-header">
          <h2>Tool & Integration Permissions</h2>
        </div>
        <div className="grouped-card">
          {agent.permissions.length === 0 ? (
            <div className="state-card">
              <h3>Default-deny active</h3>
              <p>No tools, plugins, or MCP servers are granted to this agent.</p>
            </div>
          ) : (
            <div className="grouped-list">
              {agent.permissions.map((perm) => (
                <div key={perm.id} className="grouped-row grouped-row-inline">
                  <Switch
                    checked={perm.allowed}
                    label={perm.label}
                    description={`${perm.scopeType} · ${perm.action}`}
                    onChange={() => handleTogglePerm(perm.id)}
                  />
                </div>
              ))}
            </div>
          )}
        </div>
      </section>

      <section className="section-block">
        <div className="section-header">
          <h2>Danger Zone</h2>
        </div>
        <div className="grouped-card">
          <div className="grouped-row grouped-row-inline">
            <div className="row-main">
              <span className="row-title">Disable or Delete Agent</span>
              <span className="row-sub">
                Disabled agents stay stopped during supervisor reconciliation.
              </span>
            </div>
            <div className="action-group">
              {!isDisabled ? (
                <button type="button" className="btn btn-secondary btn-compact" disabled={busy} onClick={() => runAction("disable")}>
                  Disable
                </button>
              ) : null}
              <button
                type="button"
                className="btn btn-danger btn-compact"
                disabled={busy || isRunning}
                onClick={() => setConfirmDelete(true)}
              >
                <TrashIcon />
                <span>Delete</span>
              </button>
            </div>
          </div>
        </div>
      </section>

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete ${agent.name}?`}
        description="This removes the agent configuration from preview mode."
        confirmLabel="Delete Agent"
        destructive
        busy={busy}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={handleDelete}
      />
    </div>
  );
}
