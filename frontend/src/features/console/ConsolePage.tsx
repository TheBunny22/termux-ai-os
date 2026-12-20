import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { SendIcon, StopIcon, TrashIcon } from "../../components/ui/Icons";
import { PreviewBanner } from "../../components/ui/PreviewBanner";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { mockApi } from "../../mocks/mockApi";
import type { AgentRecord, ConsoleMessage } from "../../types/domain";
import { getAgentStateBadge } from "../../utils/agentStateBadge";

interface ConsolePageProps {
  initialAgentId?: string;
  onSelectAgent?: (agentId: string) => void;
}

export function ConsolePage({ initialAgentId, onSelectAgent }: ConsolePageProps) {
  const agentsLoader = useCallback(() => mockApi.listAgents(), []);
  const agentsState = useAsyncResource(agentsLoader, (list: AgentRecord[]) => list.length === 0);
  const { notify } = useToast();

  const [selectedAgentId, setSelectedAgentId] = useState<string>(initialAgentId ?? "");
  const [messages, setMessages] = useState<ConsoleMessage[]>([]);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [promptError, setPromptError] = useState("");
  const [streaming, setStreaming] = useState(false);
  const timerRef = useRef<number | null>(null);
  const streamMsgIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (initialAgentId) {
      setSelectedAgentId(initialAgentId);
      return;
    }
    if (!selectedAgentId && agentsState.state.status === "success" && agentsState.state.data[0]) {
      setSelectedAgentId(agentsState.state.data[0].id);
    }
  }, [initialAgentId, selectedAgentId, agentsState.state]);

  useEffect(() => {
    if (!selectedAgentId) return;
    let active = true;
    setLoadingMessages(true);
    mockApi
      .listMessages(selectedAgentId)
      .then((list) => {
        if (active) setMessages(list);
      })
      .finally(() => {
        if (active) setLoadingMessages(false);
      });
    return () => {
      active = false;
    };
  }, [selectedAgentId]);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearInterval(timerRef.current);
    };
  }, []);

  const stopStream = (cancelled: boolean) => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    setStreaming(false);
    const activeId = streamMsgIdRef.current;
    streamMsgIdRef.current = null;
    if (activeId) {
      setMessages((current) =>
        current.map((msg) =>
          msg.id === activeId
            ? {
                ...msg,
                status: cancelled ? "cancelled" : "complete",
                content: cancelled ? `${msg.content} [cancelled]` : msg.content,
              }
            : msg,
        ),
      );
    }
  };

  const handleSend = (event: FormEvent) => {
    event.preventDefault();
    if (!selectedAgentId || streaming) return;
    const trimmed = prompt.trim();
    if (trimmed.length === 0) {
      setPromptError("Enter a prompt message before sending.");
      return;
    }
    setPromptError("");
    setPrompt("");

    const userMessage: ConsoleMessage = {
      id: `msg-${Date.now()}-u`,
      agentId: selectedAgentId,
      role: "user",
      content: trimmed,
      createdAt: new Date().toISOString(),
      status: "complete",
    };
    mockApi.appendMessage(userMessage);

    const assistantId = `msg-${Date.now()}-a`;
    streamMsgIdRef.current = assistantId;
    const replyWords = [
      "[Preview",
      "Simulation]",
      "Received",
      `prompt`,
      `(${trimmed.length}`,
      "chars).",
      "Live",
      "token",
      "streaming",
      "connects",
      "over",
      "/api/v1/ws",
      "in",
      "Milestone",
      "M6.",
    ];

    const assistantMessage: ConsoleMessage = {
      id: assistantId,
      agentId: selectedAgentId,
      role: "assistant",
      content: "",
      createdAt: new Date().toISOString(),
      status: "streaming",
    };

    setMessages((prev) => [...prev, userMessage, assistantMessage]);
    setStreaming(true);

    let index = 0;
    timerRef.current = window.setInterval(() => {
      const nextWord = replyWords[index];
      if (!nextWord) {
        const finalText = replyWords.join(" ");
        mockApi.appendMessage({
          ...assistantMessage,
          content: finalText,
          status: "complete",
        });
        stopStream(false);
        return;
      }
      index += 1;
      setMessages((current) =>
        current.map((msg) =>
          msg.id === assistantId
            ? { ...msg, content: msg.content ? `${msg.content} ${nextWord}` : nextWord }
            : msg,
        ),
      );
    }, 85);
  };

  const handleClear = async () => {
    if (!selectedAgentId) return;
    stopStream(true);
    await mockApi.clearMessages(selectedAgentId);
    setMessages([]);
    notify("Cleared preview transcript.");
  };

  if (agentsState.state.status === "loading") {
    return (
      <div className="grouped-card">
        <LoadingState label="Loading agents for console…" />
      </div>
    );
  }

  if (agentsState.state.status === "error") {
    return (
      <div className="grouped-card">
        <ErrorState message={agentsState.state.message} onRetry={agentsState.reload} />
      </div>
    );
  }

  if (agentsState.state.status === "empty") {
    return (
      <div className="grouped-card">
        <EmptyState
          title="No agents available"
          description="Create an agent first to open an interactive console session."
        />
      </div>
    );
  }

  const activeAgent = agentsState.state.data.find((a) => a.id === selectedAgentId);
  const badge = activeAgent ? getAgentStateBadge(activeAgent.lifecycleState) : null;

  return (
    <div className="page-stack">
      <PreviewBanner text="Preview Mode — Console replies are simulated locally to demonstrate streaming UX and cancellation. Live WebSocket agent streaming lands in Milestone M6." />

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
              stopStream(true);
              const nextId = e.target.value;
              setSelectedAgentId(nextId);
              onSelectAgent?.(nextId);
            }}
          >
            {agentsState.state.data.map((agent) => (
              <option key={agent.id} value={agent.id}>
                {agent.name} ({agent.model})
              </option>
            ))}
          </select>
        </div>

        <div className="action-group">
          {badge ? <StatusBadge label={badge.label} tone={badge.tone} /> : null}
          <button type="button" className="btn btn-secondary btn-compact" onClick={handleClear}>
            <TrashIcon />
            <span>Clear</span>
          </button>
        </div>
      </div>

      <div className="grouped-card console-card">
        <div className="console-messages" role="log" aria-live="polite">
          {loadingMessages ? (
            <LoadingState label="Loading conversation…" />
          ) : messages.length === 0 ? (
            <EmptyState
              title="No messages yet"
              description="Send a prompt below to test the simulated streaming console flow."
            />
          ) : (
            messages.map((msg) => (
              <div key={msg.id} className={`console-msg console-msg-${msg.role}`}>
                <div className="console-msg-header">
                  <span className="console-role">{msg.role}</span>
                  {msg.status === "streaming" ? (
                    <StatusBadge label="Streaming" tone="warning" />
                  ) : msg.status === "cancelled" ? (
                    <StatusBadge label="Cancelled" tone="muted" />
                  ) : null}
                </div>
                <p className="console-msg-body">{msg.content || "…"}</p>
              </div>
            ))
          )}
        </div>

        <form className="console-composer" onSubmit={handleSend} noValidate>
          <div className="console-input-wrap">
            <input
              type="text"
              className="input"
              aria-label="Prompt message"
              placeholder="Send a message to the selected agent…"
              value={prompt}
              onChange={(e) => {
                setPrompt(e.target.value);
                if (promptError) setPromptError("");
              }}
              disabled={streaming}
            />
            {promptError ? (
              <p className="field-error" role="alert">
                {promptError}
              </p>
            ) : null}
          </div>
          {streaming ? (
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => stopStream(true)}
            >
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
