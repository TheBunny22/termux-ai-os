import { useCallback, useEffect, useState } from "react";
import { agentCoreApi, type ExecutionState } from "../../api/modules/agentCore";
import {
  agentsApi,
  extensionsApi,
  providersApi,
  type BackendTool,
} from "../../api/modules/controlPlane";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { useWebSocketEvents } from "../../hooks/useWebSocket";
import { withToolGrant } from "../../utils/permissions";
import { LiveWorkflowCanvas } from "./LiveWorkflowCanvas";

interface WorkflowsPageProps {
  onNavigate?: (path: string) => void;
}

export function WorkflowsPage({ onNavigate }: WorkflowsPageProps) {
  const loader = useCallback(async () => {
    const [stats, providers, mcpServers, tools] = await Promise.all([
      agentCoreApi.getWorkforceStats(),
      providersApi.list(),
      extensionsApi.listMcpServers(),
      extensionsApi.listTools(),
    ]);
    return { stats, providers, mcpServers, tools };
  }, []);

  const { notify } = useToast();
  const { state, reload } = useAsyncResource(loader);
  const [selectedAgentId, setSelectedAgentId] = useState<string>("");
  const [execState, setExecState] = useState<ExecutionState | null>(null);
  const [liveStage, setLiveStage] = useState<string | null>(null);
  const [savingConn, setSavingConn] = useState(false);
  const [testingProv, setTestingProv] = useState(false);

  const agents = state.status === "success" ? state.data.stats.agents : [];
  const selectedAgent =
    agents.find((a) => a.agent_id === selectedAgentId) ?? agents[0] ?? null;

  useEffect(() => {
    if (!selectedAgent?.agent_id || !selectedAgent.latest_run_id) {
      setExecState(null);
      return;
    }
    let alive = true;
    agentCoreApi
      .getExecutionState(selectedAgent.agent_id, selectedAgent.latest_run_id)
      .then((res) => {
        if (alive) setExecState(res);
      })
      .catch(() => {
        if (alive) setExecState(null);
      });
    return () => {
      alive = false;
    };
  }, [selectedAgent?.agent_id, selectedAgent?.latest_run_id]);

  useWebSocketEvents(["*"], (evt) => {
    if (!selectedAgent || evt.payload?.agent_id !== selectedAgent.agent_id) return;
    if (evt.type === "run.status" && typeof evt.payload.stage === "string") {
      setLiveStage(evt.payload.stage);
    } else if (evt.type === "run.completed") {
      setLiveStage("completed");
      reload();
    } else if (evt.type === "run.failed") {
      setLiveStage("failed");
      reload();
    }
  });

  if (state.status === "loading") {
    return (
      <div className="grouped-card">
        <LoadingState label="Loading live workflows & connectors…" />
      </div>
    );
  }
  if (state.status === "error") {
    return (
      <div className="grouped-card">
        <ErrorState message={state.message} onRetry={reload} />
      </div>
    );
  }
  if (state.status === "empty" || !selectedAgent) {
    return (
      <div className="grouped-card">
        <EmptyState
          title="No agent workflows yet"
          description="Create an agent to visualize its live execution pipeline and tool connections."
          actionLabel={onNavigate ? "Create Agent" : undefined}
          onAction={onNavigate ? () => onNavigate("/agents/new") : undefined}
        />
      </div>
    );
  }

  const { providers, mcpServers, tools } = state.data;
  const linkedProvider = providers.find((p) => p.id === selectedAgent.provider_id) ?? null;

  const handleProviderConnect = async (nextProviderId: string) => {
    setSavingConn(true);
    try {
      const current = await agentsApi.get(selectedAgent.agent_id);
      await agentsApi.update(selectedAgent.agent_id, {
        slug: current.slug,
        name: current.name,
        description: current.description,
        providerId: nextProviderId || null,
        model: current.model,
        systemPrompt: current.system_prompt,
        restartPolicy: current.restart_policy,
        maxRestarts: current.max_restarts,
        heartbeatIntervalSec: current.heartbeat_interval_sec,
        maxConcurrentRuns: current.max_concurrent_runs,
        parameters: {
          temperature: current.parameters.temperature,
          maxTokens: current.parameters.max_tokens,
        },
      });
      notify(nextProviderId ? "Provider connected to agent." : "Provider disconnected.");
      reload();
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not update provider.", "error");
    } finally {
      setSavingConn(false);
    }
  };

  const handleToolToggle = async (tool: BackendTool) => {
    setSavingConn(true);
    const adding = !selectedAgent.tools.includes(tool.name);
    try {
      // Saving replaces the whole list, so start from every grant the agent has.
      const current = await agentsApi.listPermissions(selectedAgent.agent_id);
      await agentsApi.replacePermissions(
        selectedAgent.agent_id,
        withToolGrant(current, tool, adding),
      );
      notify(adding ? `Connected tool "${tool.name}".` : `Disconnected tool "${tool.name}".`);
      reload();
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not update tool permissions.", "error");
    } finally {
      setSavingConn(false);
    }
  };

  const handleTestProvider = async () => {
    if (!linkedProvider) return;
    setTestingProv(true);
    try {
      const res = await providersApi.test(linkedProvider.id);
      notify(res.message, res.status === "ok" ? "success" : "error");
      reload();
    } catch (error) {
      notify(error instanceof Error ? error.message : "Provider test failed.", "error");
    } finally {
      setTestingProv(false);
    }
  };

  return (
    <div className="page-stack">
      <div className="toolbar-row">
        <div className="form-stack" style={{ flex: 1, minWidth: 0 }}>
          <label className="sr-only" htmlFor="wf-agent-select">
            Select agent workflow
          </label>
          <select
            id="wf-agent-select"
            className="input"
            aria-label="Select agent workflow"
            value={selectedAgent.agent_id}
            onChange={(e) => {
              setSelectedAgentId(e.target.value);
              setLiveStage(null);
            }}
          >
            {agents.map((a) => (
              <option key={a.agent_id} value={a.agent_id}>
                {a.name} ({a.model})
              </option>
            ))}
          </select>
        </div>
        {onNavigate ? (
          <button
            type="button"
            className="btn btn-primary btn-compact"
            onClick={() => onNavigate(`/agents/${selectedAgent.agent_id}/console`)}
          >
            Run in Console
          </button>
        ) : null}
      </div>

      <LiveWorkflowCanvas agent={selectedAgent} execState={execState} liveStage={liveStage} />

      <section className="section-block" aria-labelledby="connectors-heading">
        <div className="section-header">
          <h2 id="connectors-heading">Connected Infrastructure</h2>
        </div>
        <div className="kpi-grid">
          <div className="kpi-card">
            <span className="kpi-label">Model Provider</span>
            <span className="kpi-value">{linkedProvider?.name ?? "Unassigned"}</span>
            <span className="kpi-meta">
              {linkedProvider ? (
                <StatusBadge
                  label={
                    !linkedProvider.enabled
                      ? "Disabled"
                      : linkedProvider.lastTestStatus === "ok"
                        ? "Healthy"
                        : linkedProvider.lastTestStatus
                  }
                  tone={
                    !linkedProvider.enabled
                      ? "error"
                      : linkedProvider.lastTestStatus === "ok"
                        ? "ok"
                        : "warning"
                  }
                />
              ) : (
                "Assign in Agent settings"
              )}
            </span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Authorized Tools</span>
            <span className="kpi-value">{selectedAgent.tool_count}</span>
            <span className="kpi-meta mono">
              {selectedAgent.tools.length > 0 ? selectedAgent.tools.join(", ") : "None"}
            </span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">MCP Servers</span>
            <span className="kpi-value">{mcpServers.length}</span>
            <span className="kpi-meta">
              {mcpServers.filter((s) => s.enabled).length} enabled
            </span>
          </div>
        </div>

        <div className="grouped-card section-card" style={{ marginTop: "0.75rem" }}>
          <h3 className="card-heading">Connect / Disconnect Nodes</h3>
          <div className="form-stack">
            <label className="field-label" htmlFor="wf-provider-select">
              Provider Connection
            </label>
            <div className="action-group">
              <select
                id="wf-provider-select"
                className="input"
                style={{ flex: 1 }}
                disabled={savingConn}
                value={selectedAgent.provider_id ?? ""}
                onChange={(e) => void handleProviderConnect(e.target.value)}
              >
                <option value="">Disconnected (no provider)</option>
                {providers.map((p) => (
                  <option key={p.id} value={p.id} disabled={!p.enabled}>
                    {p.name} ({p.providerType}){!p.enabled ? " — disabled" : ""}
                  </option>
                ))}
              </select>
              {linkedProvider ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-compact"
                  disabled={testingProv}
                  onClick={() => void handleTestProvider()}
                >
                  {testingProv ? "Testing…" : "Test Provider"}
                </button>
              ) : null}
            </div>
            <span className="field-label">Tool Connections</span>
            <ul className="provider-manual-list">
              {tools
                .filter((t) => t.enabled)
                .map((tool) => {
                  const connected = selectedAgent.tools.includes(tool.name);
                  return (
                    <li key={tool.name} className="provider-manual-row">
                      <div>
                        <strong className="mono">{tool.name}</strong>{" "}
                        <StatusBadge label={tool.permission_scope} tone="muted" />
                        {tool.available === false ? (
                          <StatusBadge label="Not loaded" tone="error" />
                        ) : null}
                      </div>
                      <button
                        type="button"
                        disabled={savingConn}
                        className={`btn btn-compact ${connected ? "btn-primary" : "btn-secondary"}`}
                        onClick={() => void handleToolToggle(tool)}
                      >
                        {connected ? "Connected" : "Connect"}
                      </button>
                    </li>
                  );
                })}
            </ul>
          </div>
        </div>
      </section>
    </div>
  );
}
