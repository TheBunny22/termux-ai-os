import { useCallback, useState, type FormEvent } from "react";
import {
  agentsApi,
  extensionsApi,
  type BackendPermission,
  type BackendTool,
  type BackendToolInvocation,
} from "../../api/modules/controlPlane";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { FormField } from "../../components/ui/FormField";
import {
  ChevronLeftIcon,
  PlayIcon,
  RefreshIcon,
  StopIcon,
  TrashIcon,
} from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Switch } from "../../components/ui/Switch";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { getAgentStateBadge } from "../../utils/agentStateBadge";
import { formatBytes, formatRelativeTime } from "../../utils/format";
import { withToolGrant, type Grant } from "../../utils/permissions";
import { AgentFilesSection } from "./AgentFilesSection";
import { AgentIntelligenceSection } from "./AgentIntelligenceSection";
import { AgentReuseSection } from "./AgentReuseSection";
import { AgentSchedulesSection } from "./AgentSchedulesSection";
import { AgentSkillsSection } from "./AgentSkillsSection";

interface AgentDetailsPageProps {
  agentId: string;
  onNavigate: (path: string) => void;
}

export function AgentDetailsPage({ agentId, onNavigate }: AgentDetailsPageProps) {
  const loader = useCallback(async () => {
    const [agent, perms, processes, plugins, mcpServers, tools] = await Promise.all([
      agentsApi.get(agentId),
      agentsApi.listPermissions(agentId),
      agentsApi.listProcesses(agentId),
      extensionsApi.listPlugins(),
      extensionsApi.listMcpServers(),
      extensionsApi.listTools(),
    ]);
    return { agent, perms, processes, plugins, mcpServers, tools };
  }, [agentId]);

  const { state, reload, setData } = useAsyncResource(loader);
  const { notify } = useToast();
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [selectedTool, setSelectedTool] = useState("time.now");
  const [toolArgsJson, setToolArgsJson] = useState("{}");
  const [toolResult, setToolResult] = useState<BackendToolInvocation | null>(null);
  const [toolError, setToolError] = useState<string | null>(null);
  const [invokingTool, setInvokingTool] = useState(false);

  const runLifecycle = async (action: "start" | "stop" | "restart" | "disable" | "enable") => {
    setBusy(true);
    try {
      const updated =
        action === "start"
          ? await agentsApi.start(agentId)
          : action === "stop"
            ? await agentsApi.stop(agentId)
            : action === "restart"
              ? await agentsApi.restart(agentId)
              : action === "disable"
                ? await agentsApi.disable(agentId)
                : await agentsApi.enable(agentId);
      const processes = await agentsApi.listProcesses(agentId);
      setData((prev) => ({ ...prev, agent: updated, processes }));
      notify(`Agent ${action} completed.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Action failed.", "error");
    } finally {
      setBusy(false);
    }
  };

  const togglePermissionGrant = async (
    scopeType: "plugin" | "mcp_server",
    resourceId: string,
    currentAllowed: boolean,
  ) => {
    if (state.status !== "success") return;
    const key = `${scopeType}:${resourceId}:invoke`;
    const merged = new Map<
      string,
      {
        scope_type: BackendPermission["scope_type"];
        resource_id: string;
        action: BackendPermission["action"];
        allowed: boolean;
      }
    >();
    for (const p of state.data.perms) {
      merged.set(`${p.scope_type}:${p.resource_id}:${p.action}`, {
        scope_type: p.scope_type,
        resource_id: p.resource_id,
        action: p.action,
        allowed: p.allowed,
      });
    }
    merged.set(key, {
      scope_type: scopeType,
      resource_id: resourceId,
      action: "invoke",
      allowed: !currentAllowed,
    });
    await savePermissions(Array.from(merged.values()));
  };

  const toggleTool = async (tool: BackendTool, currentAllowed: boolean) => {
    if (state.status !== "success") return;
    await savePermissions(withToolGrant(state.data.perms, tool, !currentAllowed));
  };

  const savePermissions = async (next: Grant[]) => {
    try {
      const saved = await agentsApi.replacePermissions(agentId, next);
      setData((prev) => ({ ...prev, perms: saved }));
      notify("Permissions saved to SQLite.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Failed to save permissions.", "error");
    }
  };

  const refreshPermissions = async () => {
    try {
      const saved = await agentsApi.listPermissions(agentId);
      setData((prev) => ({ ...prev, perms: saved }));
    } catch {
      // Stale grants could overwrite the new ones on the next save, so reload everything.
      reload();
    }
  };

  const handleInvokeTool = async (event: FormEvent) => {
    event.preventDefault();
    setToolError(null);
    setToolResult(null);
    let parsedArgs: Record<string, unknown> = {};
    try {
      const raw: unknown = JSON.parse(toolArgsJson || "{}");
      if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
        setToolError("Arguments must be a valid JSON object.");
        return;
      }
      parsedArgs = raw as Record<string, unknown>;
    } catch {
      setToolError("Invalid JSON arguments.");
      return;
    }
    setInvokingTool(true);
    try {
      const res = await extensionsApi.invokeAgentTool(agentId, selectedTool, parsedArgs);
      setToolResult(res);
      notify(`Tool "${selectedTool}" finished (${res.status}).`);
    } catch (error) {
      setToolError(error instanceof Error ? error.message : "Tool execution failed.");
    } finally {
      setInvokingTool(false);
    }
  };

  const handleDelete = async () => {
    setBusy(true);
    try {
      await agentsApi.remove(agentId);
      notify("Agent deleted from SQLite.");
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
        <button
          type="button"
          className="btn btn-secondary btn-compact"
          onClick={() => onNavigate("/agents")}
        >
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

  const { agent, perms, processes, plugins, mcpServers, tools } = state.data;
  const availableToolNames = tools.map((t) => t.name);
  const badge = getAgentStateBadge(agent.lifecycle_state);
  // What the user asked for. A started agent stays started while its process restarts.
  const isStarted = agent.desired_state === "running";
  const isDisabled = agent.lifecycle_state === "disabled";

  return (
    <div className="page-stack">
      <div className="toolbar-row">
        <button
          type="button"
          className="btn btn-secondary btn-compact"
          onClick={() => onNavigate("/agents")}
        >
          <ChevronLeftIcon />
          <span>All Agents</span>
        </button>
        <div className="action-group">
          {isStarted && !isDisabled ? (
            <>
              <button
                type="button"
                className="btn btn-secondary btn-compact"
                disabled={busy}
                onClick={() => runLifecycle("restart")}
              >
                <RefreshIcon />
                <span>Restart</span>
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-compact"
                disabled={busy}
                onClick={() => runLifecycle("stop")}
              >
                <StopIcon />
                <span>Stop</span>
              </button>
            </>
          ) : isDisabled ? (
            <button
              type="button"
              className="btn btn-primary btn-compact"
              disabled={busy}
              onClick={() => runLifecycle("enable")}
            >
              Enable
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-primary btn-compact"
              disabled={busy}
              onClick={() => runLifecycle("start")}
            >
              <PlayIcon />
              <span>Start</span>
            </button>
          )}
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={() => onNavigate(`/agents/${agent.id}/edit`)}
          >
            Edit Config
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
              <dt className="row-label">Restart Policy</dt>
              <dd className="row-value">
                {agent.restart_policy} (max {agent.max_restarts})
              </dd>
            </div>
            <div className="grouped-row">
              <dt className="row-label">Workspace</dt>
              <dd className="row-value row-value-mono">{agent.workspace_dir}</dd>
            </div>
            {agent.last_error ? (
              <div className="grouped-row">
                <dt className="row-label">Last Error</dt>
                <dd className="row-value text-error">{agent.last_error}</dd>
              </div>
            ) : null}
          </dl>
        </div>
      </section>

      <section className="section-block">
        <div className="section-header">
          <h2>Active Worker Process</h2>
          <button type="button" className="link-btn" onClick={reload}>
            Refresh
          </button>
        </div>
        <div className="grouped-card">
          {agent.active_process ? (
            <dl className="grouped-list">
              <div className="grouped-row">
                <dt className="row-label">OS PID</dt>
                <dd className="row-value row-value-mono">{agent.active_process.pid ?? "—"}</dd>
              </div>
              <div className="grouped-row">
                <dt className="row-label">Memory (RSS)</dt>
                <dd className="row-value">
                  {agent.active_process.rss_bytes
                    ? formatBytes(agent.active_process.rss_bytes)
                    : "Unavailable on host"}
                </dd>
              </div>
              <div className="grouped-row">
                <dt className="row-label">Last Heartbeat</dt>
                <dd className="row-value">
                  {agent.active_process.last_heartbeat_at
                    ? formatRelativeTime(agent.active_process.last_heartbeat_at)
                    : "Waiting…"}
                </dd>
              </div>
              <div className="grouped-row">
                <dt className="row-label">Restart Attempt</dt>
                <dd className="row-value">{agent.active_process.restart_attempt}</dd>
              </div>
            </dl>
          ) : (
            <div className="state-card">
              <h3>No active worker process</h3>
              <p>{isStarted
                  ? "The process is starting or restarting."
                  : "The agent answers only after you click Start."}</p>
            </div>
          )}
        </div>
      </section>

      <section className="section-block">
        <div className="section-header">
          <h2>Process History</h2>
        </div>
        <div className="grouped-card">
          {processes.length === 0 ? (
            <div className="state-card">
              <h3>No process history yet</h3>
              <p>Process PIDs, exit codes, and stop reasons are recorded after launch.</p>
            </div>
          ) : (
            <ul className="grouped-list">
              {processes.slice(0, 10).map((proc) => (
                <li key={proc.id} className="grouped-row grouped-row-inline">
                  <div className="row-main">
                    <span className="row-title mono">PID {proc.pid ?? "—"}</span>
                    <span className="row-sub">
                      Started {formatRelativeTime(proc.started_at)}
                      {proc.stop_reason ? ` · ${proc.stop_reason}` : ""}
                      {proc.exit_code !== null ? ` · exit ${proc.exit_code}` : ""}
                    </span>
                  </div>
                  <StatusBadge
                    label={proc.status}
                    tone={
                      proc.status === "running"
                        ? "ok"
                        : proc.status === "crashed" || proc.status === "killed"
                          ? "error"
                          : "muted"
                    }
                  />
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <section className="section-block">
        <div className="section-header">
          <h2>Tool Permissions (Default-Deny)</h2>
        </div>
        <div className="grouped-card">
          <div className="grouped-list">
            {tools.map((tool) => {
              const grant = perms.find(
                (p) => p.scope_type === "tool" && p.resource_id === tool.name,
              );
              const allowed = Boolean(grant?.allowed);
              return (
                <div key={tool.id} className="grouped-row grouped-row-inline">
                  <Switch
                    checked={allowed}
                    label={tool.name}
                    description={`${tool.source_type} · ${tool.permission_scope} · ${tool.risk_level} risk${tool.enabled ? "" : " · disabled"}${tool.available === false ? " · not loaded" : ""}`}
                    onChange={() => void toggleTool(tool, allowed)}
                  />
                </div>
              );
            })}
          </div>
        </div>
      </section>

      <AgentSkillsSection agentId={agentId} onAssigned={refreshPermissions} />

      <section className="section-block">
        <div className="section-header">
          <h2>Assigned Plugins & MCP Servers</h2>
        </div>
        <div className="grouped-card">
          {plugins.length === 0 && mcpServers.length === 0 ? (
            <div className="state-card">
              <h3>No plugins or MCP servers installed</h3>
              <p>Register extensions on the Plugins or MCP Servers pages to assign them here.</p>
            </div>
          ) : (
            <div className="grouped-list">
              {plugins.map((plugin) => {
                const grant = perms.find(
                  (p) => p.scope_type === "plugin" && p.resource_id === plugin.id,
                );
                const allowed = Boolean(grant?.allowed);
                return (
                  <div key={`plugin-${plugin.id}`} className="grouped-row grouped-row-inline">
                    <Switch
                      checked={allowed}
                      label={plugin.name}
                      description={`plugin v${plugin.version} · ${plugin.status}`}
                      onChange={() => togglePermissionGrant("plugin", plugin.id, allowed)}
                    />
                  </div>
                );
              })}
              {mcpServers.map((server) => {
                const grant = perms.find(
                  (p) => p.scope_type === "mcp_server" && p.resource_id === server.id,
                );
                const allowed = Boolean(grant?.allowed);
                return (
                  <div key={`mcp-${server.id}`} className="grouped-row grouped-row-inline">
                    <Switch
                      checked={allowed}
                      label={server.name}
                      description={`mcp (${server.transport}) · ${server.status}`}
                      onChange={() => togglePermissionGrant("mcp_server", server.id, allowed)}
                    />
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </section>

      <section className="section-block">
        <div className="section-header">
          <h2>Run Approved Tool</h2>
        </div>
        <div className="grouped-card">
          <form className="form-stack tool-tester-form" onSubmit={handleInvokeTool}>
            <FormField id="invoke-tool-name" label="Registered Tool">
              <select
                id="invoke-tool-name"
                className="input mono"
                value={selectedTool}
                onChange={(e) => setSelectedTool(e.target.value)}
              >
                {availableToolNames.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </FormField>
            <FormField id="invoke-tool-args" label="Arguments (JSON object)">
              <textarea
                id="invoke-tool-args"
                className="input mono"
                rows={3}
                value={toolArgsJson}
                onChange={(e) => setToolArgsJson(e.target.value)}
              />
            </FormField>
            <div className="action-group">
              <button type="submit" className="btn btn-primary btn-compact" disabled={invokingTool}>
                {invokingTool ? "Executing…" : "Invoke Tool"}
              </button>
            </div>
            {toolError ? (
              <p className="field-error" role="alert">
                {toolError}
              </p>
            ) : null}
            {toolResult ? (
              <div className="console-tool-block">
                <div className="agent-row-meta">
                  <StatusBadge
                    label={toolResult.status}
                    tone={toolResult.status === "ok" ? "ok" : "error"}
                  />
                  <span>{toolResult.duration_ms} ms</span>
                  {toolResult.truncated ? <span>· truncated</span> : null}
                </div>
                <pre className="mono tool-tester-output">
                  {toolResult.status === "ok"
                    ? toolResult.output || "(empty output)"
                    : `${toolResult.error_code ?? "ERROR"}: ${toolResult.error_message ?? "Failed"}`}
                </pre>
              </div>
            ) : null}
          </form>
        </div>
      </section>

      <AgentIntelligenceSection agentId={agentId} />

      <AgentSchedulesSection agentId={agentId} />

      <AgentFilesSection agentId={agentId} />

      <AgentReuseSection agent={agent} onNavigate={onNavigate} />

      <section className="section-block">
        <div className="section-header">
          <h2>Danger Zone</h2>
        </div>
        <div className="grouped-card">
          <div className="grouped-row grouped-row-inline">
            <div className="row-main">
              <span className="row-title">Disable or Delete Agent</span>
              <span className="row-sub">Stops any running worker before disabling.</span>
            </div>
            <div className="action-group">
              {!isDisabled ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-compact"
                  disabled={busy}
                  onClick={() => runLifecycle("disable")}
                >
                  Disable
                </button>
              ) : null}
              <button
                type="button"
                className="btn btn-danger btn-compact"
                disabled={busy || isStarted || agent.lifecycle_state === "running"}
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
        description="This permanently deletes the agent record from SQLite."
        confirmLabel="Delete Agent"
        destructive
        busy={busy}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={handleDelete}
      />
    </div>
  );
}
