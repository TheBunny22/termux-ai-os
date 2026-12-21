import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  agentsApi,
  runsApi,
  type BackendAgent,
  type BackendMessage,
  type BackendRun,
} from "../../api/modules/controlPlane";
import type { WsEnvelope } from "../../api/ws";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { SendIcon, StopIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { useWebSocketEvents, useWebSocketStatus } from "../../hooks/useWebSocket";
import { getAgentStateBadge } from "../../utils/agentStateBadge";

interface ConsolePageProps {
  initialAgentId?: string;
  onSelectAgent?: (agentId: string) => void;
}

interface ToolActivityItem {
  id: string;
  type: "call" | "result";
  name: string;
  summary: string;
}

export function ConsolePage({ initialAgentId, onSelectAgent }: ConsolePageProps) {
  const agentsLoader = useCallback(() => agentsApi.list(), []);
  const isEmpty = useCallback((list: BackendAgent[]) => list.length === 0, []);
  const agentsRes = useAsyncResource(agentsLoader, isEmpty);
  const wsStatus = useWebSocketStatus();
  const { notify } = useToast();

  const [selectedAgentId, setSelectedAgentId] = useState<string>(initialAgentId ?? "");
  const [messages, setMessages] = useState<BackendMessage[]>([]);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [promptError, setPromptError] = useState("");
  const [activeRun, setActiveRun] = useState<BackendRun | null>(null);
  const [streamText, setStreamText] = useState("");
  const [runError, setRunError] = useState<string | null>(null);
  const [runDurationMs, setRunDurationMs] = useState<number | null>(null);
  const [runTokens, setRunTokens] = useState<number | null>(null);
  const [toolEvents, setToolEvents] = useState<ToolActivityItem[]>([]);

  useEffect(() => {
    if (initialAgentId) {
      setSelectedAgentId(initialAgentId);
      return;
    }
    if (!selectedAgentId && agentsRes.state.status === "success" && agentsRes.state.data[0]) {
      setSelectedAgentId(agentsRes.state.data[0].id);
    }
  }, [initialAgentId, selectedAgentId, agentsRes.state]);

  const loadHistory = useCallback(async (agentId: string) => {
    setLoadingMessages(true);
    try {
      const [msgs, runs] = await Promise.all([runsApi.messages(agentId), runsApi.list(agentId)]);
      setMessages(msgs);
      if (runs[0]) {
        setActiveRun(runs[0]);
        setRunDurationMs(runs[0].latency_ms);
        setRunTokens(runs[0].total_tokens);
        setRunError(runs[0].error_message);
      }
    } finally {
      setLoadingMessages(false);
    }
  }, []);

  useEffect(() => {
    if (!selectedAgentId) return;
    setStreamText("");
    setToolEvents([]);
    setRunError(null);
    void loadHistory(selectedAgentId);
  }, [selectedAgentId, loadHistory]);

  const handleWsEvent = useCallback(
    (evt: WsEnvelope) => {
      const p = evt.payload;
      if (String(p.agent_id ?? "") !== selectedAgentId) return;

      if (evt.type === "run.started") {
        setStreamText("");
        setRunError(null);
        setToolEvents([]);
        setActiveRun((cur) => (cur ? { ...cur, status: "running" } : cur));
      } else if (evt.type === "run.token") {
        const delta = typeof p.delta === "string" ? p.delta : "";
        setStreamText((prev) => prev + delta);
      } else if (evt.type === "run.tool_call") {
        setToolEvents((prev) => [
          ...prev,
          {
            id: evt.id,
            type: "call",
            name: String(p.tool_name ?? "tool"),
            summary: JSON.stringify(p.arguments ?? {}),
          },
        ]);
      } else if (evt.type === "run.tool_result") {
        setToolEvents((prev) => [
          ...prev,
          {
            id: evt.id,
            type: "result",
            name: String(p.tool_name ?? "tool"),
            summary: String(p.result ?? ""),
          },
        ]);
      } else if (evt.type === "run.usage") {
        setRunTokens(typeof p.total_tokens === "number" ? p.total_tokens : null);
      } else if (evt.type === "run.completed") {
        setRunDurationMs(typeof p.latency_ms === "number" ? p.latency_ms : null);
        setRunTokens(typeof p.total_tokens === "number" ? p.total_tokens : null);
        setActiveRun((cur) => (cur ? { ...cur, status: "completed" } : cur));
        setStreamText("");
        void loadHistory(selectedAgentId);
      } else if (evt.type === "run.failed") {
        setRunDurationMs(typeof p.latency_ms === "number" ? p.latency_ms : null);
        setRunError(String(p.error_message ?? "Execution failed."));
        setActiveRun((cur) => (cur ? { ...cur, status: "failed" } : cur));
        setStreamText("");
        void loadHistory(selectedAgentId);
      } else if (evt.type === "run.cancelled") {
        setRunDurationMs(typeof p.latency_ms === "number" ? p.latency_ms : null);
        setActiveRun((cur) => (cur ? { ...cur, status: "cancelled" } : cur));
        setStreamText("");
        void loadHistory(selectedAgentId);
      }
    },
    [selectedAgentId, loadHistory],
  );

  useWebSocketEvents(selectedAgentId ? [`agent:${selectedAgentId}`] : [], handleWsEvent);

  const isRunning = activeRun?.status === "queued" || activeRun?.status === "running";

  const handleSend = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedAgentId || isRunning) return;
    const trimmed = prompt.trim();
    if (!trimmed) {
      setPromptError("Enter a prompt message before sending.");
      return;
    }
    setPromptError("");
    setRunError(null);
    setStreamText("");
    setToolEvents([]);
    setPrompt("");
    try {
      const created = await runsApi.create(selectedAgentId, trimmed);
      setActiveRun(created);
      setMessages((prev) => [
        ...prev,
        {
          id: `local-${created.id}`,
          agent_id: selectedAgentId,
          run_id: created.id,
          role: "user",
          content: trimmed,
          tool_name: null,
          tool_call_id: null,
          created_at: created.created_at,
        },
      ]);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not start run.";
      setRunError(message);
      notify(message, "error");
    }
  };

  const handleCancel = async () => {
    if (!selectedAgentId || !activeRun) return;
    try {
      const updated = await runsApi.cancel(selectedAgentId, activeRun.id);
      setActiveRun(updated);
      notify("Cancellation requested.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Cancel failed.", "error");
    }
  };

  if (agentsRes.state.status === "loading") {
    return (
      <div className="grouped-card">
        <LoadingState label="Loading agents for live console…" />
      </div>
    );
  }

  if (agentsRes.state.status === "error") {
    return (
      <div className="grouped-card">
        <ErrorState message={agentsRes.state.message} onRetry={agentsRes.reload} />
      </div>
    );
  }

  if (agentsRes.state.status === "empty") {
    return (
      <div className="grouped-card">
        <EmptyState
          title="No agents available"
          description="Create an agent with a configured provider to run live console sessions."
        />
      </div>
    );
  }

  const activeAgent = agentsRes.state.data.find((a) => a.id === selectedAgentId);
  const agentBadge = activeAgent ? getAgentStateBadge(activeAgent.lifecycle_state) : null;

  return (
    <div className="page-stack">
      <div className="toolbar-row">
        <div className="console-picker">
          <label htmlFor="console-agent-select" className="field-label">
            Agent
          </label>
          <select
            id="console-agent-select"
            className="input"
            value={selectedAgentId}
            onChange={(e) => {
              const nextId = e.target.value;
              setSelectedAgentId(nextId);
              onSelectAgent?.(nextId);
            }}
          >
            {agentsRes.state.data.map((agent) => (
              <option key={agent.id} value={agent.id}>
                {agent.name} ({agent.model})
              </option>
            ))}
          </select>
        </div>

        <div className="action-group">
          {agentBadge ? <StatusBadge label={agentBadge.label} tone={agentBadge.tone} /> : null}
          {activeRun ? (
            <StatusBadge
              label={`Run: ${activeRun.status}`}
              tone={
                activeRun.status === "completed"
                  ? "ok"
                  : activeRun.status === "failed" || activeRun.status === "timed_out"
                    ? "error"
                    : activeRun.status === "running" || activeRun.status === "queued"
                      ? "warning"
                      : "muted"
              }
            />
          ) : null}
          <StatusBadge
            label={`WS: ${wsStatus}`}
            tone={wsStatus === "connected" ? "ok" : wsStatus === "reconnecting" ? "warning" : "muted"}
          />
        </div>
      </div>

      {runDurationMs !== null || runTokens !== null ? (
        <div className="agent-row-meta">
          {runDurationMs !== null ? <span className="mono">Duration: {runDurationMs} ms</span> : null}
          {runTokens !== null ? <span className="mono">· Tokens: {runTokens}</span> : null}
        </div>
      ) : null}

      {runError ? (
        <div className="grouped-card">
          <div className="state-card state-error" role="alert">
            <h3>Execution Error</h3>
            <p>{runError}</p>
          </div>
        </div>
      ) : null}

      <div className="grouped-card console-card">
        <div className="console-messages" role="log" aria-live="polite">
          {loadingMessages ? (
            <LoadingState label="Loading conversation history…" />
          ) : messages.length === 0 && !streamText ? (
            <EmptyState
              title="No messages yet"
              description="Send a prompt to stream live output from this agent's configured model provider."
            />
          ) : (
            <>
              {messages.map((msg) => (
                <div key={msg.id} className={`console-msg console-msg-${msg.role}`}>
                  <div className="console-msg-header">
                    <span className="console-role">
                      {msg.role}
                      {msg.tool_name ? ` · ${msg.tool_name}` : ""}
                    </span>
                  </div>
                  <p className="console-msg-body">{msg.content}</p>
                </div>
              ))}
              {toolEvents.map((item) => (
                <div key={item.id} className="console-msg console-msg-system">
                  <div className="console-msg-header">
                    <span className="console-role">
                      {item.type === "call" ? `Tool Call: ${item.name}` : `Tool Result: ${item.name}`}
                    </span>
                  </div>
                  <p className="console-msg-body mono">{item.summary}</p>
                </div>
              ))}
              {streamText ? (
                <div className="console-msg console-msg-assistant">
                  <div className="console-msg-header">
                    <span className="console-role">assistant</span>
                    <StatusBadge label="Streaming" tone="warning" />
                  </div>
                  <p className="console-msg-body">{streamText}</p>
                </div>
              ) : null}
            </>
          )}
        </div>

        <form className="console-composer" onSubmit={handleSend} noValidate>
          <div className="console-input-wrap">
            <input
              type="text"
              className="input"
              aria-label="Prompt message"
              placeholder="Send a prompt to this agent…"
              value={prompt}
              onChange={(e) => {
                setPrompt(e.target.value);
                if (promptError) setPromptError("");
              }}
              disabled={isRunning}
            />
            {promptError ? (
              <p className="field-error" role="alert">
                {promptError}
              </p>
            ) : null}
          </div>
          {isRunning ? (
            <button type="button" className="btn btn-danger" onClick={handleCancel}>
              <StopIcon />
              <span>Cancel</span>
            </button>
          ) : (
            <button type="submit" className="btn btn-primary">
              <SendIcon />
              <span>Send</span>
            </button>
          )}
        </form>
      </div>
    </div>
  );
}
