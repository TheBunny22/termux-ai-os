import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { agentCoreApi, type ExecutionState } from "../../api/modules/agentCore";
import {
  agentsApi,
  runsApi,
  type BackendAgent,
  type BackendConversation,
  type BackendMessage,
  type BackendRun,
  type BackendRunLog,
} from "../../api/modules/controlPlane";
import type { WsEnvelope } from "../../api/ws";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import {
  AgentsIcon,
  AlertCircleIcon,
  ArrowDownIcon,
  SearchIcon,
} from "../../components/ui/Icons";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import {
  useWebSocketEvents,
  useWebSocketReconnect,
  useWebSocketStatus,
} from "../../hooks/useWebSocket";
import { ActivityTimeline, type ActivityEntry } from "./ActivityTimeline";
import { ChatComposer } from "./ChatComposer";
import { ChatMarkdown } from "./ChatMarkdown";
import { ChatMessage } from "./ChatMessage";
import { ChatSwitcher } from "./ChatSwitcher";
import { ConsoleToolbar } from "./ConsoleToolbar";
import { FailurePanel } from "./FailurePanel";
import { RunDetails } from "./RunDetails";
import { RunsPanel } from "./RunsPanel";
import { ToolActivityGroup, type ToolActivityItem } from "./ToolActivityCard";
import { isTtsSupported, speakText, stopSpeaking } from "./tts";

const AUTO_READ_STORAGE_KEY = "termux-ai-os:tts-autoread";

interface ConsolePageProps {
  initialAgentId?: string;
  onSelectAgent?: (agentId: string) => void;
  /** Chat with only this agent, without a list to choose from. */
  fixedAgent?: BackendAgent;
  toolbarTitle?: ReactNode;
  notice?: ReactNode;
  starters?: readonly string[];
  welcome?: string;
}

const TERMINAL_STATUSES = new Set(["completed", "failed", "cancelled", "timed_out"]);
const PROMPT_STARTERS = [
  "Summarize recent arXiv papers on agentic AI.",
  "Find active open-source AI agent repos on GitHub.",
  "Draft a concise checklist for validating a FastAPI endpoint.",
];

function mapRunLogToActivity(log: BackendRunLog): ActivityEntry {
  const stage =
    typeof log.payload.stage === "string" ? log.payload.stage : log.source.replace(/^run\./, "");
  const durationMs =
    typeof log.payload.duration_ms === "number" ? log.payload.duration_ms : null;
  const errorCode =
    typeof log.payload.error_code === "string" ? log.payload.error_code : null;
  const toolName =
    typeof log.payload.tool_name === "string" ? log.payload.tool_name : null;
  const level: ActivityEntry["level"] =
    log.level === "error" || log.level === "critical"
      ? "error"
      : log.level === "warning"
        ? "warning"
        : "info";
  return {
    id: `log-${log.id}`,
    stage,
    message: log.message,
    level,
    timestamp: log.created_at,
    toolName,
    durationMs,
    errorCode,
  };
}

export function ConsolePage({
  initialAgentId,
  onSelectAgent,
  fixedAgent,
  toolbarTitle,
  notice,
  starters = PROMPT_STARTERS,
  welcome = "Ask a question, request live research, or draft code. Responses stream in real time.",
}: ConsolePageProps) {
  const agentsLoader = useCallback(
    () => (fixedAgent ? Promise.resolve([fixedAgent]) : agentsApi.list()),
    [fixedAgent],
  );
  const isEmpty = useCallback((list: BackendAgent[]) => list.length === 0, []);
  const agentsRes = useAsyncResource(agentsLoader, isEmpty);
  const wsStatus = useWebSocketStatus();
  const { notify } = useToast();

  const [selectedAgentId, setSelectedAgentId] = useState<string>(
    initialAgentId ?? fixedAgent?.id ?? "",
  );
  const [chats, setChats] = useState<BackendConversation[]>([]);
  const [selectedChatId, setSelectedChatId] = useState<string | null>(null);
  const [creatingChat, setCreatingChat] = useState(false);
  const [messages, setMessages] = useState<BackendMessage[]>([]);
  const [runs, setRuns] = useState<BackendRun[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("");
  const [promptError, setPromptError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [activeRun, setActiveRun] = useState<BackendRun | null>(null);
  const [streamText, setStreamText] = useState("");
  const [runError, setRunError] = useState<string | null>(null);
  const [runErrorCode, setRunErrorCode] = useState<string | null>(null);
  const [runDurationMs, setRunDurationMs] = useState<number | null>(null);
  const [runTokens, setRunTokens] = useState<number | null>(null);
  const [currentStage, setCurrentStage] = useState<string | null>(null);
  const [currentStageMessage, setCurrentStageMessage] = useState<string | null>(null);
  const [activityEntries, setActivityEntries] = useState<ActivityEntry[]>([]);
  const [toolEvents, setToolEvents] = useState<ToolActivityItem[]>([]);
  const [replayGap, setReplayGap] = useState(false);
  const [showRunsPanel, setShowRunsPanel] = useState(false);
  const [showDetails, setShowDetails] = useState(false);
  const [executionState, setExecutionState] = useState<ExecutionState | null>(null);
  const [starting, setStarting] = useState(false);
  const [showSearch, setShowSearch] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [showJumpToLatest, setShowJumpToLatest] = useState(false);
  const [keyboardOffset, setKeyboardOffset] = useState(0);
  const [execMode, setExecMode] = useState<"auto" | "approval">("approval");
  const [modeBusy, setModeBusy] = useState(false);

  useEffect(() => {
    if (!selectedAgentId) return;
    let active = true;
    agentCoreApi
      .getIntelligence(selectedAgentId)
      .then((res) => {
        if (active) {
          setExecMode(res.config.loop.ask_before === "never" ? "auto" : "approval");
        }
      })
      .catch(() => {
        // Keep current toggle state if intelligence endpoint is unreachable.
      });
    return () => {
      active = false;
    };
  }, [selectedAgentId]);

  const handleExecModeChange = async (next: "auto" | "approval") => {
    const targetAsk = next === "auto" ? "never" : "medium";
    const allAgents =
      agentsRes.state.status === "success" ? agentsRes.state.data : [];
    const targetIds = allAgents.length
      ? allAgents.map((a) => a.id)
      : selectedAgentId
        ? [selectedAgentId]
        : [];
    if (!targetIds.length) return;
    setModeBusy(true);
    try {
      const results = await Promise.allSettled(
        targetIds.map(async (aid) => {
          const current = await agentCoreApi.getIntelligence(aid);
          return agentCoreApi.updateIntelligence(aid, {
            config: {
              ...current.config,
              loop: { ...current.config.loop, ask_before: targetAsk },
            },
          });
        }),
      );
      const ok = results.filter((r) => r.status === "fulfilled").length;
      if (ok === 0) throw new Error("Failed to switch execution mode.");
      setExecMode(next);
      notify(
        next === "auto"
          ? `Auto mode enabled for ${ok}/${targetIds.length} agents.`
          : `Approval mode enabled for ${ok}/${targetIds.length} agents.`,
      );
    } catch (error) {
      notify(error instanceof Error ? error.message : "Failed to switch mode.", "error");
    } finally {
      setModeBusy(false);
    }
  };
  const ttsSupported = useMemo(() => isTtsSupported(), []);
  const [autoRead, setAutoRead] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(AUTO_READ_STORAGE_KEY) === "1";
    } catch {
      return false;
    }
  });
  const [speakingMessageId, setSpeakingMessageId] = useState<string | null>(null);

  const messagesRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const autoScrollRef = useRef(true);
  const lastSeqByRunRef = useRef<Map<string, number>>(new Map());
  const terminalRunsRef = useRef<Set<string>>(new Set());
  const autoReadRef = useRef(autoRead);
  const pendingAutoReadRunIdRef = useRef<string | null>(null);
  const spokenRunIdsRef = useRef<Set<string>>(new Set());
  autoReadRef.current = autoRead;

  useEffect(() => () => stopSpeaking(), []);

  const handleToggleAutoRead = useCallback(() => {
    setAutoRead((prev) => {
      const next = !prev;
      if (!next) {
        pendingAutoReadRunIdRef.current = null;
        stopSpeaking();
        setSpeakingMessageId(null);
      }
      try {
        window.localStorage.setItem(AUTO_READ_STORAGE_KEY, next ? "1" : "0");
      } catch {
        // Storage may be unavailable in private/restricted WebViews.
      }
      return next;
    });
  }, []);

  const handleToggleSpeak = useCallback(
    (msg: BackendMessage) => {
      if (speakingMessageId === msg.id) {
        stopSpeaking();
        setSpeakingMessageId(null);
        return;
      }
      const started = speakText(msg.content, () =>
        setSpeakingMessageId((cur) => (cur === msg.id ? null : cur)),
      );
      setSpeakingMessageId(started ? msg.id : null);
    },
    [speakingMessageId],
  );
  const activeRunIdRef = useRef<string | null>(null);
  const retryInFlightRef = useRef(false);
  const activeAgentIdRef = useRef(selectedAgentId);
  activeAgentIdRef.current = selectedAgentId;
  activeRunIdRef.current = activeRun?.id ?? null;
  // Written only by selectChat, so async loads can tell whether the user has moved on.
  const activeChatIdRef = useRef<string | null>(null);
  const selectChat = useCallback((chatId: string | null) => {
    activeChatIdRef.current = chatId;
    setSelectedChatId(chatId);
  }, []);

  // Keep composer cleanly above the Android virtual keyboard via visualViewport.
  useEffect(() => {
    const vv = typeof window !== "undefined" ? window.visualViewport : null;
    if (!vv) return;
    const updateOffset = () => {
      const hidden = Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop));
      setKeyboardOffset(hidden > 40 ? hidden : 0);
    };
    vv.addEventListener("resize", updateOffset);
    vv.addEventListener("scroll", updateOffset);
    return () => {
      vv.removeEventListener("resize", updateOffset);
      vv.removeEventListener("scroll", updateOffset);
    };
  }, []);

  useEffect(() => {
    if (initialAgentId) {
      setSelectedAgentId(initialAgentId);
      return;
    }
    if (!selectedAgentId && agentsRes.state.status === "success" && agentsRes.state.data[0]) {
      setSelectedAgentId(agentsRes.state.data[0].id);
    }
  }, [initialAgentId, selectedAgentId, agentsRes.state]);

  const scrollToBottom = useCallback((behavior: ScrollBehavior = "smooth") => {
    const el = messagesRef.current;
    if (!el) return;
    if (typeof el.scrollTo === "function") {
      el.scrollTo({ top: el.scrollHeight, behavior });
    } else {
      el.scrollTop = el.scrollHeight;
    }
    autoScrollRef.current = true;
    setShowJumpToLatest(false);
  }, []);

  const handleScroll = useCallback(() => {
    const el = messagesRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distanceFromBottom < 120;
    autoScrollRef.current = nearBottom;
    setShowJumpToLatest(!nearBottom);
  }, []);

  const loadHistory = useCallback(async (agentId: string, clearPrevious = false) => {
    const requestedChatId = activeChatIdRef.current;
    let chatId = requestedChatId;
    const isStale = () =>
      activeAgentIdRef.current !== agentId ||
      (activeChatIdRef.current !== requestedChatId && activeChatIdRef.current !== chatId);
    setLoadingHistory(true);
    setHistoryError(null);
    try {
      const chatList = await runsApi.listChats(agentId);
      if (isStale()) return;
      setChats(chatList);
      chatId = requestedChatId ?? chatList.find((chat) => chat.source === "user")?.id ?? null;
      selectChat(chatId);
      // With only delegated chats left, the next message starts a new one: show it empty.
      const [msgs, runList] =
        chatId === null && chatList.length > 0
          ? [[], []]
          : await Promise.all([runsApi.messages(agentId, chatId), runsApi.list(agentId, chatId)]);
      if (isStale()) return;

      setMessages(msgs);
      // The saved messages include the tool steps that were shown live.
      setToolEvents([]);
      setRuns(runList);

      const pendingRunId = pendingAutoReadRunIdRef.current;
      if (pendingRunId && autoReadRef.current && !spokenRunIdsRef.current.has(pendingRunId)) {
        const reply = [...msgs]
          .reverse()
          .find((m) => m.role === "assistant" && m.run_id === pendingRunId && m.content.trim());
        if (reply) {
          pendingAutoReadRunIdRef.current = null;
          spokenRunIdsRef.current.add(pendingRunId);
          const started = speakText(reply.content, () =>
            setSpeakingMessageId((cur) => (cur === reply.id ? null : cur)),
          );
          if (started) setSpeakingMessageId(reply.id);
        }
      }

      const latest = runList[0] ?? null;
      if (latest) {
        setActiveRun(latest);
        setRunDurationMs(latest.latency_ms);
        setRunTokens(latest.total_tokens);
        setRunError(latest.error_message);
        setRunErrorCode(latest.error_code);
        if (TERMINAL_STATUSES.has(latest.status)) {
          terminalRunsRef.current.add(latest.id);
        }
        setCurrentStage(
          latest.cancel_requested && !TERMINAL_STATUSES.has(latest.status)
            ? "cancel_requested"
            : latest.status,
        );
        setCurrentStageMessage(latest.error_message ?? null);

        try {
          const logs = await runsApi.activityLogs(agentId, latest.id, 50);
          if (!isStale()) {
            setActivityEntries([...logs].reverse().map(mapRunLogToActivity));
          }
        } catch {
          // Activity logs are supplemental; keep main history usable if logs query fails.
        }
      } else if (clearPrevious) {
        setActiveRun(null);
        setRunDurationMs(null);
        setRunTokens(null);
        setRunError(null);
        setRunErrorCode(null);
        setCurrentStage(null);
        setCurrentStageMessage(null);
        setActivityEntries([]);
      }
    } catch (error) {
      if (isStale()) return;
      setHistoryError(
        error instanceof Error ? error.message : "Could not load conversation history.",
      );
    } finally {
      if (!isStale()) {
        setLoadingHistory(false);
      }
    }
  }, [selectChat]);

  const resetView = useCallback(() => {
    lastSeqByRunRef.current.clear();
    terminalRunsRef.current.clear();
    pendingAutoReadRunIdRef.current = null;
    spokenRunIdsRef.current.clear();
    stopSpeaking();
    setSpeakingMessageId(null);
    setStreamText("");
    setToolEvents([]);
    setActivityEntries([]);
    setActiveRun(null);
    setRuns([]);
    setMessages([]);
    setRunError(null);
    setRunErrorCode(null);
    setRunDurationMs(null);
    setRunTokens(null);
    setCurrentStage(null);
    setCurrentStageMessage(null);
    setReplayGap(false);
    setSearchQuery("");
    setShowDetails(false);
  }, []);

  useEffect(() => {
    if (!selectedAgentId) return;
    resetView();
    setChats([]);
    selectChat(null);
    void loadHistory(selectedAgentId, true);
  }, [selectedAgentId, loadHistory, resetView, selectChat]);

  const openChat = (chatId: string) => {
    if (chatId === activeChatIdRef.current) return;
    resetView();
    selectChat(chatId);
    void loadHistory(selectedAgentId, true);
  };

  const handleNewChat = async () => {
    if (!selectedAgentId || creatingChat) return;
    const agentId = selectedAgentId;
    setCreatingChat(true);
    try {
      const chat = await runsApi.createChat(agentId);
      if (activeAgentIdRef.current !== agentId) return;
      openChat(chat.id);
      composerRef.current?.focus();
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not start a new chat.", "error");
    } finally {
      setCreatingChat(false);
    }
  };

  const handleRenameChat = async (chatId: string, title: string) => {
    try {
      const updated = await runsApi.renameChat(selectedAgentId, chatId, title);
      setChats((prev) => prev.map((chat) => (chat.id === chatId ? updated : chat)));
      return true;
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not rename the chat.", "error");
      return false;
    }
  };

  const handleDeleteChat = async (chatId: string) => {
    const agentId = selectedAgentId;
    try {
      await runsApi.deleteChat(agentId, chatId);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not delete the chat.", "error");
      return false;
    }
    if (activeAgentIdRef.current === agentId && activeChatIdRef.current === chatId) {
      resetView();
      selectChat(null);
      void loadHistory(agentId, true);
    }
    notify("Chat deleted.", "success");
    return true;
  };

  useEffect(() => {
    if (!showDetails || !selectedAgentId || !activeRun) {
      setExecutionState(null);
      return;
    }
    let alive = true;
    agentCoreApi
      .getExecutionState(selectedAgentId, activeRun.id)
      .then((res) => {
        if (alive) setExecutionState(res);
      })
      .catch(() => {
        if (alive) setExecutionState(null);
      });
    return () => {
      alive = false;
    };
  }, [showDetails, selectedAgentId, activeRun]);

  const handleReconnect = useCallback(() => {
    if (!selectedAgentId) return;
    setReplayGap(true);
    void loadHistory(selectedAgentId, false);
  }, [selectedAgentId, loadHistory]);

  useWebSocketReconnect(handleReconnect);

  useEffect(() => {
    if (autoScrollRef.current) {
      scrollToBottom("auto");
    }
  }, [messages.length, streamText, toolEvents.length, scrollToBottom]);

  const appendActivity = useCallback((entry: ActivityEntry) => {
    setActivityEntries((prev) => {
      if (prev.some((existing) => existing.id === entry.id)) return prev;
      return [...prev, entry].slice(-100);
    });
  }, []);

  const handleWsEvent = useCallback(
    (evt: WsEnvelope) => {
      const p = evt.payload;
      if (String(p.agent_id ?? "") !== selectedAgentId) return;

      const runId = typeof p.run_id === "string" ? p.run_id : null;
      const openChatId = activeChatIdRef.current;
      if (openChatId && typeof p.conversation_id === "string" && p.conversation_id !== openChatId) {
        // Another chat of this agent; tool events carry no chat ID, so remember the run.
        if (runId) terminalRunsRef.current.add(runId);
        return;
      }
      const seq =
        typeof evt.sequence === "number"
          ? evt.sequence
          : typeof p.sequence === "number"
            ? p.sequence
            : null;

      if (runId && terminalRunsRef.current.has(runId)) return;
      if (
        runId &&
        evt.type !== "run.queued" &&
        activeRunIdRef.current &&
        runId !== activeRunIdRef.current
      ) {
        return;
      }
      if (runId && seq !== null) {
        const prevSeq = lastSeqByRunRef.current.get(runId) ?? 0;
        if (seq <= prevSeq) return;
        lastSeqByRunRef.current.set(runId, seq);
      }

      if (evt.type === "run.queued") {
        setStreamText("");
        setRunError(null);
        setRunErrorCode(null);
        setToolEvents([]);
        setCurrentStage("queued");
        setCurrentStageMessage(String(p.message ?? "Queued for execution."));
        appendActivity({
          id: evt.id,
          stage: "queued",
          message: String(p.message ?? "Run queued."),
          level: "info",
          timestamp: evt.timestamp,
        });
        setActiveRun((cur) =>
          cur && (!runId || cur.id === runId) ? { ...cur, status: "queued" } : cur,
        );
      } else if (evt.type === "run.started") {
        setStreamText("");
        setRunError(null);
        setRunErrorCode(null);
        setCurrentStage(String(p.stage ?? "initializing"));
        setCurrentStageMessage(String(p.message ?? "Initializing run…"));
        appendActivity({
          id: evt.id,
          stage: String(p.stage ?? "initializing"),
          message: String(p.message ?? "Run started."),
          level: "info",
          timestamp: evt.timestamp,
        });
        setActiveRun((cur) =>
          cur && (!runId || cur.id === runId) ? { ...cur, status: "running" } : cur,
        );
      } else if (evt.type === "run.status") {
        const stage = String(p.stage ?? "running");
        const message = String(p.message ?? stage);
        const toolName = typeof p.tool_name === "string" ? p.tool_name : null;
        setCurrentStage(stage);
        setCurrentStageMessage(message);
        appendActivity({
          id: evt.id,
          stage,
          message,
          level: "info",
          toolName,
          timestamp: evt.timestamp,
        });
      } else if (evt.type === "run.token") {
        const delta = typeof p.delta === "string" ? p.delta : "";
        if (delta) setStreamText((prev) => prev + delta);
      } else if (evt.type === "run.tool_call") {
        const toolName = String(p.tool_name ?? "tool");
        setCurrentStage("tool_call");
        setCurrentStageMessage(`Running ${toolName}…`);
        setToolEvents((prev) => [
          ...prev,
          {
            id: evt.id,
            type: "call",
            name: toolName,
            summary: JSON.stringify(p.arguments ?? {}),
          },
        ]);
        appendActivity({
          id: evt.id,
          stage: "tool_call",
          message: `Called ${toolName}.`,
          level: "info",
          toolName,
          timestamp: evt.timestamp,
        });
      } else if (evt.type === "run.tool_result") {
        const toolName = String(p.tool_name ?? "tool");
        const durationMs = typeof p.duration_ms === "number" ? p.duration_ms : null;
        setCurrentStage("tool_result");
        setCurrentStageMessage(`${toolName} finished.`);
        setToolEvents((prev) => [
          ...prev,
          {
            id: evt.id,
            type: "result",
            name: toolName,
            summary: String(p.result ?? ""),
            durationMs,
          },
        ]);
        appendActivity({
          id: evt.id,
          stage: "tool_result",
          message: `${toolName} completed.`,
          level: "info",
          toolName,
          durationMs,
          timestamp: evt.timestamp,
        });
      } else if (evt.type === "subagent.started") {
        const slug = String(p.subagent_slug ?? "sub-agent");
        const subRunId = String(p.subagent_run_id ?? evt.id);
        const task = typeof p.task === "string" ? p.task : "";
        setCurrentStage("delegating");
        setCurrentStageMessage(`Running sub-agent ${slug}…`);
        setToolEvents((prev) => {
          const itemId = `subagent:${subRunId}`;
          if (prev.some((i) => i.id === itemId)) return prev;
          return [
            ...prev,
            {
              id: itemId,
              type: "call",
              name: "agent_delegate",
              summary: JSON.stringify({ agent: slug, task }),
              status: "running",
            },
          ];
        });
        appendActivity({
          id: evt.id,
          stage: "delegating",
          message: `Started sub-agent ${slug}.`,
          level: "info",
          toolName: "agent_delegate",
          timestamp: evt.timestamp,
        });
      } else if (
        evt.type === "subagent.completed" ||
        evt.type === "subagent.failed" ||
        evt.type === "subagent.cancelled"
      ) {
        const slug = String(p.subagent_slug ?? "sub-agent");
        const subRunId = String(p.subagent_run_id ?? evt.id);
        const durationMs = typeof p.duration_ms === "number" ? p.duration_ms : null;
        const nextStatus =
          evt.type === "subagent.completed"
            ? "completed"
            : evt.type === "subagent.failed"
              ? "failed"
              : "cancelled";
        const itemId = `subagent:${subRunId}`;
        setToolEvents((prev) =>
          prev.map((i) =>
            i.id === itemId
              ? {
                  ...i,
                  type: "result",
                  status: nextStatus,
                  durationMs,
                  summary:
                    nextStatus === "failed" && typeof p.reason === "string"
                      ? JSON.stringify({ agent: slug, status: nextStatus, reason: p.reason })
                      : i.summary,
                }
              : i,
          ),
        );
        appendActivity({
          id: evt.id,
          stage: evt.type,
          message: `Sub-agent ${slug} ${nextStatus}.`,
          level: nextStatus === "failed" ? "error" : nextStatus === "cancelled" ? "warning" : "info",
          toolName: "agent_delegate",
          durationMs,
          timestamp: evt.timestamp,
        });
      } else if (evt.type === "run.usage") {
        setRunTokens(typeof p.total_tokens === "number" ? p.total_tokens : null);
      } else if (evt.type === "run.cancel_requested") {
        setCurrentStage("cancel_requested");
        setCurrentStageMessage("Cancellation requested…");
        appendActivity({
          id: evt.id,
          stage: "cancel_requested",
          message: "Cancellation requested.",
          level: "warning",
          timestamp: evt.timestamp,
        });
      } else if (evt.type === "run.completed") {
        if (runId) {
          terminalRunsRef.current.add(runId);
          if (autoReadRef.current && !spokenRunIdsRef.current.has(runId)) {
            pendingAutoReadRunIdRef.current = runId;
          }
        }
        const latency = typeof p.latency_ms === "number" ? p.latency_ms : null;
        const tokens = typeof p.total_tokens === "number" ? p.total_tokens : null;
        setRunDurationMs(latency);
        setRunTokens(tokens);
        setCurrentStage("completed");
        setCurrentStageMessage(String(p.message ?? "Completed."));
        setActiveRun((cur) =>
          cur ? { ...cur, status: "completed", latency_ms: latency, total_tokens: tokens } : cur,
        );
        appendActivity({
          id: evt.id,
          stage: "completed",
          message: String(p.message ?? "Completed."),
          level: "info",
          durationMs: latency,
          timestamp: evt.timestamp,
        });
        void loadHistory(selectedAgentId, false).finally(() => setStreamText(""));
      } else if (evt.type === "run.failed") {
        if (runId) terminalRunsRef.current.add(runId);
        const statusVal = p.status === "timed_out" ? "timed_out" : "failed";
        const latency = typeof p.latency_ms === "number" ? p.latency_ms : null;
        const errMsg = String(p.error_message ?? p.message ?? "Execution failed.");
        const errCode = typeof p.error_code === "string" ? p.error_code : null;
        setRunDurationMs(latency);
        setRunError(errMsg);
        setRunErrorCode(errCode);
        setCurrentStage(statusVal);
        setCurrentStageMessage(errMsg);
        setActiveRun((cur) =>
          cur
            ? {
                ...cur,
                status: statusVal,
                error_message: errMsg,
                error_code: errCode,
                latency_ms: latency,
              }
            : cur,
        );
        appendActivity({
          id: evt.id,
          stage: statusVal,
          message: errMsg,
          level: "error",
          durationMs: latency,
          errorCode: errCode,
          timestamp: evt.timestamp,
        });
        void loadHistory(selectedAgentId, false).finally(() => setStreamText(""));
      } else if (evt.type === "run.cancelled") {
        if (runId) terminalRunsRef.current.add(runId);
        const latency = typeof p.latency_ms === "number" ? p.latency_ms : null;
        setRunDurationMs(latency);
        setCurrentStage("cancelled");
        setCurrentStageMessage("Run cancelled.");
        setActiveRun((cur) =>
          cur ? { ...cur, status: "cancelled", latency_ms: latency } : cur,
        );
        appendActivity({
          id: evt.id,
          stage: "cancelled",
          message: "Run cancelled.",
          level: "warning",
          durationMs: latency,
          timestamp: evt.timestamp,
        });
        void loadHistory(selectedAgentId, false).finally(() => setStreamText(""));
      }
    },
    [selectedAgentId, loadHistory, appendActivity],
  );

  useWebSocketEvents(selectedAgentId ? [`agent:${selectedAgentId}`] : [], handleWsEvent);

  const isRunning = activeRun?.status === "queued" || activeRun?.status === "running";

  /**
   * Sends or repeats a task. Live updates of the new run can arrive before the reply to the
   * request does, so the old run is cleared first and nothing is reset afterwards.
   */
  const startRun = async (request: () => Promise<BackendRun>, failure: string) => {
    const previous = activeRun;
    activeRunIdRef.current = null;
    setActiveRun(null);
    setStreamText("");
    setToolEvents([]);
    setActivityEntries([]);
    setReplayGap(false);
    setCurrentStage("queued");
    setCurrentStageMessage("Queued for execution…");
    setRunError(null);
    setRunErrorCode(null);
    setSubmitting(true);
    try {
      const created = await request();
      activeRunIdRef.current = created.id;
      selectChat(created.conversation_id);
      setActiveRun(created);
      setRuns((prev) => [created, ...prev.filter((r) => r.id !== created.id)]);
      setMessages((prev) => [
        ...prev,
        {
          id: `local-${created.id}`,
          agent_id: created.agent_id,
          run_id: created.id,
          role: "user",
          content: created.input_text,
          tool_name: null,
          tool_call_id: null,
          created_at: created.created_at,
        },
      ]);
      autoScrollRef.current = true;
      // Already finished: its last update came too early to change this run.
      if (terminalRunsRef.current.has(created.id)) void loadHistory(selectedAgentId, false);
      return created;
    } catch (error) {
      const message = error instanceof Error ? error.message : failure;
      activeRunIdRef.current = previous?.id ?? null;
      setActiveRun(previous);
      setCurrentStage(null);
      setCurrentStageMessage(null);
      setRunError(message);
      notify(message, "error");
      return null;
    } finally {
      setSubmitting(false);
    }
  };

  const submitPrompt = async () => {
    if (!selectedAgentId || isRunning || submitting) return;
    const trimmed = prompt.trim();
    if (!trimmed) {
      setPromptError("Enter a prompt message before sending.");
      return;
    }
    setPromptError("");
    const created = await startRun(
      () => runsApi.create(selectedAgentId, trimmed, activeChatIdRef.current),
      "Could not start run.",
    );
    if (created) setPrompt("");
  };

  const handleSend = (event: FormEvent) => {
    event.preventDefault();
    void submitPrompt();
  };

  const handleCancel = async () => {
    if (!selectedAgentId || !activeRun) return;
    try {
      const updated = await runsApi.cancel(selectedAgentId, activeRun.id);
      setActiveRun(updated);
      setCurrentStage("cancel_requested");
      setCurrentStageMessage("Cancellation requested…");
      notify("Cancellation requested.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Cancel failed.", "error");
    }
  };

  const handleRetry = async (targetRun?: BackendRun | null) => {
    const run = targetRun ?? activeRun;
    if (!selectedAgentId || !run || isRunning || submitting || retryInFlightRef.current) return;
    if (!TERMINAL_STATUSES.has(run.status)) return;
    retryInFlightRef.current = true;
    await startRun(() => runsApi.retry(selectedAgentId, run.id), "Retry failed.");
    retryInFlightRef.current = false;
  };

  const handleSelectRunFromPanel = async (run: BackendRun) => {
    setActiveRun(run);
    setRunDurationMs(run.latency_ms);
    setRunTokens(run.total_tokens);
    setRunError(run.error_message);
    setRunErrorCode(run.error_code);
    setCurrentStage(run.status);
    setCurrentStageMessage(run.error_message ?? null);
    try {
      const logs = await runsApi.activityLogs(selectedAgentId, run.id, 50);
      setActivityEntries([...logs].reverse().map(mapRunLogToActivity));
    } catch {
      setActivityEntries([]);
    }
  };

  const filteredMessages = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return messages;
    return messages.filter(
      (msg) =>
        msg.content.toLowerCase().includes(q) ||
        msg.role.toLowerCase().includes(q) ||
        (msg.tool_name?.toLowerCase().includes(q) ?? false),
    );
  }, [messages, searchQuery]);

  const threadEntries = useMemo(() => {
    type Entry =
      | { kind: "message"; msg: BackendMessage }
      | { kind: "tools"; id: string; items: ToolActivityItem[] };
    const entries: Entry[] = [];
    for (const msg of filteredMessages) {
      if (msg.role === "tool") {
        const item: ToolActivityItem = {
          id: msg.id,
          type: "result",
          name: msg.tool_name ?? "tool",
          summary: msg.content,
          durationMs:
            typeof msg.metadata?.duration_ms === "number" ? msg.metadata.duration_ms : null,
        };
        const prev = entries[entries.length - 1];
        if (prev && prev.kind === "tools") {
          prev.items.push(item);
        } else {
          entries.push({ kind: "tools", id: `tool-group-${msg.id}`, items: [item] });
        }
      } else {
        entries.push({ kind: "message", msg });
      }
    }
    return entries;
  }, [filteredMessages]);

  const toolCount = useMemo(
    () => messages.filter((m) => m.role === "tool" && (!activeRun || m.run_id === activeRun.id)).length,
    [messages, activeRun],
  );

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
  const missingProvider = activeAgent ? !activeAgent.provider_id : false;
  const isDisabled = activeAgent?.lifecycle_state === "disabled";
  const notStarted = activeAgent ? isDisabled || activeAgent.desired_state !== "running" : false;

  const handleStartAgent = async () => {
    if (!activeAgent) return;
    setStarting(true);
    try {
      if (isDisabled) await agentsApi.enable(activeAgent.id);
      const updated = await agentsApi.start(activeAgent.id);
      agentsRes.setData((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not start the agent.", "error");
    } finally {
      setStarting(false);
    }
  };
  const canRetryActive =
    activeRun !== null && TERMINAL_STATUSES.has(activeRun.status) && !isRunning && !submitting;
  const lastAssistantId = [...filteredMessages].reverse().find((m) => m.role === "assistant")?.id;

  return (
    <div
      className="chat-app"
      style={keyboardOffset > 0 ? { paddingBottom: `${keyboardOffset}px` } : undefined}
    >
      <ConsoleToolbar
        title={toolbarTitle}
        agents={agentsRes.state.data}
        selectedAgentId={selectedAgentId}
        onSelectAgent={(nextId) => {
          setSelectedAgentId(nextId);
          onSelectAgent?.(nextId);
        }}
        activeRun={activeRun}
        currentStage={currentStage}
        showSearch={showSearch}
        onToggleSearch={() => {
          setShowSearch((v) => !v);
          if (showSearch) setSearchQuery("");
        }}
        showRunsPanel={showRunsPanel}
        onToggleRunsPanel={() => setShowRunsPanel((v) => !v)}
        showDetails={showDetails}
        onToggleDetails={() => setShowDetails((v) => !v)}
        ttsSupported={ttsSupported}
        autoRead={autoRead}
        onToggleAutoRead={handleToggleAutoRead}
        onRefresh={() => selectedAgentId && void loadHistory(selectedAgentId, false)}
        loadingHistory={loadingHistory}
      />

      <ChatSwitcher
        chats={chats}
        selectedChatId={selectedChatId}
        onSelect={openChat}
        onNewChat={() => void handleNewChat()}
        creating={creatingChat}
        onRename={handleRenameChat}
        onDelete={handleDeleteChat}
      />

      {showSearch ? (
        <div className="chat-subbar">
          <div className="search-box chat-search-bar">
            <SearchIcon />
            <input
              type="search"
              className="input-plain"
              aria-label="Search messages"
              placeholder="Filter messages…"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>
        </div>
      ) : null}

      {showDetails ? (
        <RunDetails
          agent={activeAgent}
          run={activeRun}
          executionState={executionState}
          durationMs={runDurationMs}
          totalTokens={runTokens}
          toolCount={toolCount}
          errorCode={runErrorCode}
          errorMessage={runError}
        />
      ) : null}

      {notice}

      {missingProvider ? (
        <div className="chat-banner chat-banner-warn" role="status">
          <AlertCircleIcon />
          <span>No model provider is assigned to this agent. Edit configuration before sending.</span>
        </div>
      ) : null}

      {notStarted ? (
        <div className="chat-banner chat-banner-warn" role="status">
          <AlertCircleIcon />
          <span>
            This agent is {isDisabled ? "disabled" : "stopped"}. It answers after you start it.
          </span>
          <button
            type="button"
            className="btn btn-primary btn-compact"
            disabled={starting}
            onClick={() => void handleStartAgent()}
          >
            {starting ? "Starting…" : isDisabled ? "Enable & Start" : "Start Agent"}
          </button>
        </div>
      ) : null}

      {wsStatus === "reconnecting" || wsStatus === "disconnected" ? (
        <div className="chat-banner chat-banner-muted" role="status">
          <AlertCircleIcon />
          <span>
            {wsStatus === "reconnecting"
              ? "Reconnecting to live updates…"
              : "Live updates paused — refresh to sync state."}
          </span>
        </div>
      ) : null}

      {/* Separate screen-reader status announcement (avoids announcing every token delta) */}
      <div className="sr-only" aria-live="polite" role="status">
        {currentStage ? `Status: ${currentStage}. ${currentStageMessage ?? ""}` : ""}
      </div>

      <div className={`chat-stage ${showRunsPanel ? "chat-stage-split" : ""}`}>
        <div className="chat-thread-col">
          <div
            ref={messagesRef}
            className="chat-scroll"
            role="log"
            aria-label="Conversation history"
            onScroll={handleScroll}
          >
            <div className="chat-thread-inner">
              {loadingHistory && messages.length === 0 ? (
                <LoadingState label="Loading conversation…" />
              ) : historyError ? (
                <ErrorState
                  message={historyError}
                  onRetry={() => selectedAgentId && void loadHistory(selectedAgentId, false)}
                />
              ) : filteredMessages.length === 0 && !streamText && toolEvents.length === 0 ? (
                <div className="chat-welcome">
                  <div className="chat-welcome-icon" aria-hidden="true">
                    <AgentsIcon width="22" height="22" />
                  </div>
                  <h2>{searchQuery ? "No matching messages" : activeAgent?.name ?? "Ready to chat"}</h2>
                  <p>
                    {searchQuery
                      ? "Try another keyword or clear your search filter."
                      : welcome}
                  </p>
                  {!searchQuery && !missingProvider && !notStarted ? (
                    <div className="chat-starters">
                      {starters.map((starter) => (
                        <button
                          key={starter}
                          type="button"
                          className="chat-starter-chip"
                          onClick={() => {
                            setPrompt(starter);
                            composerRef.current?.focus();
                          }}
                        >
                          {starter}
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>
              ) : (
                <>
                  {threadEntries.map((entry) =>
                    entry.kind === "tools" ? (
                      <div key={entry.id} className="chat-turn chat-turn-tool">
                        <ToolActivityGroup items={entry.items} />
                      </div>
                    ) : (
                      <ChatMessage
                        key={entry.msg.id}
                        message={entry.msg}
                        agentName={activeAgent?.name ?? "Assistant"}
                        isSpeaking={speakingMessageId === entry.msg.id}
                        onToggleSpeak={
                          ttsSupported && entry.msg.role === "assistant" && entry.msg.content.trim()
                            ? () => handleToggleSpeak(entry.msg)
                            : undefined
                        }
                        onRetry={
                          entry.msg.role === "assistant" &&
                          entry.msg.id === lastAssistantId &&
                          canRetryActive
                            ? () => void handleRetry(activeRun)
                            : undefined
                        }
                      />
                    ),
                  )}

                  {toolEvents.length > 0 ? (
                    <div className="chat-turn chat-turn-tool">
                      <ToolActivityGroup items={toolEvents} />
                    </div>
                  ) : null}

                  {isRunning || currentStage ? (
                    <ActivityTimeline
                      currentStage={currentStage}
                      currentMessage={currentStageMessage}
                      isActive={Boolean(isRunning)}
                      entries={activityEntries}
                      replayGap={replayGap}
                    />
                  ) : null}

                  {streamText ? (
                    <article className="chat-turn chat-turn-assistant">
                      <div className="chat-assistant-head">
                        <span className="chat-assistant-avatar" aria-hidden="true">
                          <AgentsIcon width="14" height="14" />
                        </span>
                        <span className="chat-assistant-name">{activeAgent?.name ?? "Assistant"}</span>
                      </div>
                      <div className="chat-assistant-body">
                        <ChatMarkdown content={streamText} />
                        <span className="chat-stream-cursor" aria-hidden="true" />
                      </div>
                    </article>
                  ) : null}

                  {runError ? (
                    <FailurePanel
                      errorCode={runErrorCode}
                      errorMessage={runError}
                      runId={activeRun?.id ?? null}
                      canRetry={canRetryActive}
                      retrying={submitting}
                      onRetry={() => void handleRetry(activeRun)}
                    />
                  ) : null}
                </>
              )}
            </div>
          </div>

          {showJumpToLatest ? (
            <button
              type="button"
              className="chat-jump-btn"
              onClick={() => scrollToBottom("smooth")}
              aria-label="Jump to latest message"
            >
              <ArrowDownIcon width="14" height="14" />
              <span>Latest</span>
            </button>
          ) : null}

          <ChatComposer
            value={prompt}
            onChange={(next) => {
              setPrompt(next);
              if (promptError) setPromptError("");
            }}
            onSubmit={handleSend}
            onCancel={() => void handleCancel()}
            isRunning={Boolean(isRunning)}
            submitting={submitting}
            disabled={missingProvider || notStarted}
            placeholder={
              missingProvider
                ? "Assign a provider to this agent first…"
                : notStarted
                  ? "Start this agent first…"
                  : `Message ${activeAgent?.name ?? "agent"}…`
            }
            error={promptError}
            focusRef={composerRef}
            modeToggle={
              activeAgent
                ? {
                    mode: execMode,
                    busy: modeBusy,
                    onChange: (next) => void handleExecModeChange(next),
                  }
                : undefined
            }
          />
        </div>

        {showRunsPanel ? (
          <RunsPanel
            runs={runs}
            activeRunId={activeRun?.id ?? null}
            onSelectRun={handleSelectRunFromPanel}
            onRetryRun={(run) => void handleRetry(run)}
            disableRetry={Boolean(isRunning || submitting)}
          />
        ) : null}
      </div>
    </div>
  );
}
