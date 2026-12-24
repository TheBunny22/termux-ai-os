import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  agentCoreApi,
  type AgentIntelligenceConfig,
  type MemoryEntry,
  type MemorySummary,
  type MemoryTypeName,
} from "../../api/modules/agentCore";
import { agentsApi, type BackendAgent } from "../../api/modules/controlPlane";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { SearchIcon, TrashIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Switch } from "../../components/ui/Switch";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";

const MEMORY_TYPES: MemoryTypeName[] = [
  "working",
  "short_term",
  "long_term",
  "episodic",
  "semantic",
];

export function MemoryContextPage() {
  const { notify } = useToast();
  const agentsLoader = useCallback(() => agentsApi.list(), []);
  const agentsRes = useAsyncResource<BackendAgent[]>(agentsLoader, (l) => l.length === 0);

  const [selectedAgentId, setSelectedAgentId] = useState<string>("");
  const [config, setConfig] = useState<AgentIntelligenceConfig | null>(null);
  const [profileId, setProfileId] = useState<string | null>(null);
  const [memories, setMemories] = useState<MemoryEntry[]>([]);
  const [summary, setSummary] = useState<MemorySummary | null>(null);
  const [loadingAgentData, setLoadingAgentData] = useState(false);

  const [typeFilter, setTypeFilter] = useState<"all" | MemoryTypeName>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [newType, setNewType] = useState<MemoryTypeName>("long_term");
  const [newContent, setNewContent] = useState("");

  const activeAgentId =
    selectedAgentId || (agentsRes.state.status === "success" ? agentsRes.state.data[0]?.id ?? "" : "");

  const loadAgentDetails = useCallback(async (agentId: string) => {
    if (!agentId) return;
    setLoadingAgentData(true);
    try {
      const [intel, memList, memSummary] = await Promise.all([
        agentCoreApi.getIntelligence(agentId),
        agentCoreApi.listMemories(agentId),
        agentCoreApi.summarizeMemories(agentId),
      ]);
      setConfig(intel.config);
      setProfileId(intel.profile_id);
      setMemories(memList);
      setSummary(memSummary);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Failed to load memory & context.", "error");
    } finally {
      setLoadingAgentData(false);
    }
  }, [notify]);

  useEffect(() => {
    if (activeAgentId) void loadAgentDetails(activeAgentId);
  }, [activeAgentId, loadAgentDetails]);

  const handleSearch = async (e: FormEvent) => {
    e.preventDefault();
    if (!activeAgentId) return;
    if (!searchQuery.trim()) {
      await loadAgentDetails(activeAgentId);
      return;
    }
    try {
      const hits = await agentCoreApi.searchMemories(activeAgentId, searchQuery.trim());
      setMemories(hits);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Search failed.", "error");
    }
  };

  const handleAddMemory = async (e: FormEvent) => {
    e.preventDefault();
    if (!activeAgentId || !newContent.trim()) return;
    try {
      const created = await agentCoreApi.storeMemory(activeAgentId, {
        memory_type: newType,
        content: newContent.trim(),
        importance: 0.75,
      });
      setMemories((prev) => [created, ...prev.filter((m) => m.id !== created.id)]);
      setNewContent("");
      notify("Memory saved.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not store memory.", "error");
    }
  };

  const handlePin = async (entry: MemoryEntry) => {
    if (!activeAgentId) return;
    try {
      const updated = await agentCoreApi.updateMemory(activeAgentId, entry.id, {
        importance: entry.importance >= 0.99 ? 0.6 : 1.0,
      });
      setMemories((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
      notify(updated.importance >= 0.99 ? "Memory pinned." : "Memory unpinned.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not update memory.", "error");
    }
  };

  const handleDelete = async (entry: MemoryEntry) => {
    if (!activeAgentId) return;
    try {
      await agentCoreApi.deleteMemory(activeAgentId, entry.id);
      setMemories((prev) => prev.filter((m) => m.id !== entry.id));
      notify("Memory deleted.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not delete memory.", "error");
    }
  };

  const handleSaveContextConfig = async (nextConfig: AgentIntelligenceConfig) => {
    if (!activeAgentId) return;
    const before = config;
    setConfig(nextConfig);
    try {
      await agentCoreApi.updateIntelligence(activeAgentId, {
        profile_id: profileId,
        config: nextConfig,
      });
      notify("Context budget updated.");
    } catch (error) {
      setConfig(before);
      notify(error instanceof Error ? error.message : "Could not save context config.", "error");
    }
  };

  if (agentsRes.state.status === "loading") {
    return (
      <div className="grouped-card">
        <LoadingState label="Loading Memory & Context Center…" />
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
          title="No agents configured"
          description="Create an agent first to inspect its context budget and persistent memory."
        />
      </div>
    );
  }

  const visibleMemories =
    typeFilter === "all" ? memories : memories.filter((m) => m.memory_type === typeFilter);

  const ctx = config?.context;
  const totalCap = ctx?.context_window ?? 32000;
  const memTok = ctx?.memory_reserve ?? 2500;
  const histTok = ctx?.history_budget ?? 8000;
  const toolTok = ctx?.tool_reserve ?? 2000;
  const outTok = ctx?.max_output_tokens ?? 2048;
  const marginTok = ctx?.safety_margin ?? 1500;
  const allocated = memTok + histTok + toolTok + outTok + marginTok;
  const remaining = Math.max(0, totalCap - allocated);
  const tightBudget = allocated > totalCap * 0.9;

  const segments = [
    { label: "Memory", tokens: memTok, color: "#32ade6" },
    { label: "History", tokens: histTok, color: "#30d158" },
    { label: "Tools", tokens: toolTok, color: "#ff9f0a" },
    { label: "Output Reserve", tokens: outTok, color: "#bf5af2" },
    { label: "Safety Margin", tokens: marginTok, color: "#5e5ce6" },
    { label: "Instructions & Free", tokens: remaining, color: "var(--bg-elevated)" },
  ];

  return (
    <div className="page-stack">
      <div className="toolbar-row">
        <select
          className="input"
          aria-label="Select agent for memory & context"
          value={activeAgentId}
          onChange={(e) => setSelectedAgentId(e.target.value)}
        >
          {agentsRes.state.data.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name} ({a.model})
            </option>
          ))}
        </select>
      </div>

      {loadingAgentData && !ctx ? (
        <div className="grouped-card">
          <LoadingState label="Loading context & memories…" />
        </div>
      ) : null}

      {ctx && config ? (
        <section className="grouped-card section-card" aria-labelledby="ctx-manager-heading">
          <div className="toolbar-row">
            <div>
              <h2 id="ctx-manager-heading" className="card-heading">
                Context Window Budget (Estimated)
              </h2>
              <p className="muted-copy">
                {totalCap.toLocaleString()} token capacity · {allocated.toLocaleString()} reserved ·{" "}
                {remaining.toLocaleString()} available
              </p>
            </div>
            {tightBudget ? <StatusBadge label="Near Limit" tone="warning" /> : <StatusBadge label="Healthy" tone="ok" />}
          </div>

          <div className="ctx-bar" role="img" aria-label="Context window allocation bar">
            {segments.map((seg) => {
              const pct = totalCap > 0 ? Math.max(2, (seg.tokens / totalCap) * 100) : 0;
              return (
                <div
                  key={seg.label}
                  className="ctx-bar-seg"
                  style={{ width: `${pct}%`, background: seg.color }}
                  title={`${seg.label}: ${seg.tokens.toLocaleString()} tokens (${Math.round((seg.tokens / totalCap) * 100)}%)`}
                />
              );
            })}
          </div>

          <div className="ctx-legend">
            {segments.map((seg) => {
              const pct = totalCap > 0 ? Math.round((seg.tokens / totalCap) * 100) : 0;
              return (
                <span key={seg.label} className="ctx-legend-item">
                  <span className="ctx-dot" style={{ background: seg.color }} />
                  <span>
                    {seg.label}: <strong className="mono">{seg.tokens.toLocaleString()}</strong>{" "}
                    <span className="muted-copy">({pct}%)</span>
                  </span>
                </span>
              );
            })}
          </div>

          <Switch
            checked={ctx.auto_compact}
            label="Automatic context compaction"
            description="Summarizes older conversation history & trims oversized tool outputs before overflow."
            onChange={(auto_compact) =>
              void handleSaveContextConfig({ ...config, context: { ...ctx, auto_compact } })
            }
          />
        </section>
      ) : null}

      <section className="grouped-card section-card" aria-labelledby="mem-center-heading">
        <div className="toolbar-row">
          <div>
            <h2 id="mem-center-heading" className="card-heading">
              Memory Center ({memories.length})
            </h2>
            {summary ? <p className="muted-copy">{summary.summary_text.split("\n")[0]}</p> : null}
          </div>
          <div className="provider-tabs" role="tablist" aria-label="Filter memory category">
            {(["all", ...MEMORY_TYPES] as const).map((t) => (
              <button
                key={t}
                type="button"
                role="tab"
                aria-selected={typeFilter === t}
                className={`provider-tab ${typeFilter === t ? "provider-tab-active" : ""}`}
                onClick={() => setTypeFilter(t)}
              >
                {t.replace("_", " ")}
              </button>
            ))}
          </div>
        </div>

        <form className="search-box" onSubmit={handleSearch}>
          <SearchIcon />
          <input
            type="search"
            className="input-plain"
            aria-label="Search agent memories"
            placeholder="Search memories by keyword…"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          <button type="submit" className="btn btn-secondary btn-compact">
            Search
          </button>
        </form>

        <form className="provider-manual-add" onSubmit={handleAddMemory}>
          <select
            className="input"
            aria-label="Memory category"
            value={newType}
            onChange={(e) => setNewType(e.target.value as MemoryTypeName)}
          >
            {MEMORY_TYPES.map((t) => (
              <option key={t} value={t}>
                {t.replace("_", " ")}
              </option>
            ))}
          </select>
          <input
            type="text"
            className="input"
            aria-label="Add memory fact"
            placeholder="Store a persistent fact, source, or rule…"
            value={newContent}
            onChange={(e) => setNewContent(e.target.value)}
          />
          <button type="submit" className="btn btn-primary btn-compact">
            Store
          </button>
        </form>

        {visibleMemories.length === 0 ? (
          <p className="muted-copy">No memories match the current filter.</p>
        ) : (
          <ul className="provider-manual-list">
            {visibleMemories.map((entry) => (
              <li key={entry.id} className="provider-manual-row">
                <div style={{ minWidth: 0 }}>
                  <div className="action-group" style={{ marginBottom: "0.2rem" }}>
                    <StatusBadge label={entry.memory_type.replace("_", " ")} tone="muted" />
                    <span className="mono muted-copy">
                      imp {entry.importance.toFixed(2)} · v{entry.version}
                    </span>
                    {entry.source_ref ? (
                      <span className="mono muted-copy">· {entry.source_ref}</span>
                    ) : null}
                  </div>
                  <p style={{ margin: 0, wordBreak: "break-word" }}>{entry.content}</p>
                </div>
                <div className="action-group">
                  <button
                    type="button"
                    className="btn btn-secondary btn-compact"
                    aria-pressed={entry.importance >= 0.99}
                    onClick={() => void handlePin(entry)}
                  >
                    {entry.importance >= 0.99 ? "Unpin" : "Pin"}
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    aria-label="Delete memory"
                    onClick={() => void handleDelete(entry)}
                  >
                    <TrashIcon />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
