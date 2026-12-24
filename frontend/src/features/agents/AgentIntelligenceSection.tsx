import { useCallback, useState, type FormEvent } from "react";
import {
  agentCoreApi,
  type AgentIntelligenceConfig,
  type ExecutionProfile,
  type MemoryEntry,
  type MemoryTypeName,
} from "../../api/modules/agentCore";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { FormField } from "../../components/ui/FormField";
import { TrashIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Switch } from "../../components/ui/Switch";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";

const ALL_MEMORY_TYPES: MemoryTypeName[] = [
  "working",
  "short_term",
  "long_term",
  "episodic",
  "semantic",
];

interface AgentIntelligenceSectionProps {
  agentId: string;
}

export function AgentIntelligenceSection({ agentId }: AgentIntelligenceSectionProps) {
  const { notify } = useToast();
  const loader = useCallback(async () => {
    const [profiles, intel, memories] = await Promise.all([
      agentCoreApi.listProfiles(),
      agentCoreApi.getIntelligence(agentId),
      agentCoreApi.listMemories(agentId),
    ]);
    return { profiles, intel, memories };
  }, [agentId]);

  const { state, reload, setData } = useAsyncResource(loader);
  const [draft, setDraft] = useState<AgentIntelligenceConfig | null>(null);
  const [selectedProfileId, setSelectedProfileId] = useState<string>("");
  const [advanced, setAdvanced] = useState(false);
  const [saving, setSaving] = useState(false);
  const [newMemType, setNewMemType] = useState<MemoryTypeName>("long_term");
  const [newMemContent, setNewMemContent] = useState("");
  const [addingMem, setAddingMem] = useState(false);

  if (state.status === "loading") {
    return (
      <section className="grouped-card section-card">
        <LoadingState label="Loading Agent Core intelligence config…" />
      </section>
    );
  }
  if (state.status === "error") {
    return (
      <section className="grouped-card section-card">
        <ErrorState message={state.message} onRetry={reload} />
      </section>
    );
  }
  if (state.status === "empty") return null;

  const { profiles, intel, memories } = state.data;
  const config = draft ?? intel.config;
  const activeProfileId = draft ? selectedProfileId : (intel.profile_id ?? "");

  const applyProfile = (profile: ExecutionProfile) => {
    setSelectedProfileId(profile.id);
    setDraft(structuredClone(profile.config));
  };

  const handleSave = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    try {
      const saved = await agentCoreApi.updateIntelligence(agentId, {
        profile_id: activeProfileId || null,
        config,
      });
      setData((prev) => ({ ...prev, intel: saved }));
      setDraft(null);
      notify("Agent intelligence settings saved.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Failed to save settings.", "error");
    } finally {
      setSaving(false);
    }
  };

  const handleReset = () => {
    const basic = profiles.find((p) => p.id === "basic-assistant");
    if (basic) applyProfile(basic);
    else setDraft(null);
  };

  const handleAddMemory = async (event: FormEvent) => {
    event.preventDefault();
    if (!newMemContent.trim()) return;
    setAddingMem(true);
    try {
      const created = await agentCoreApi.storeMemory(agentId, {
        memory_type: newMemType,
        content: newMemContent.trim(),
        importance: 0.7,
      });
      setData((prev) => ({
        ...prev,
        memories: [created, ...prev.memories.filter((m) => m.id !== created.id)],
      }));
      setNewMemContent("");
      notify("Memory saved.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not save memory.", "error");
    } finally {
      setAddingMem(false);
    }
  };

  const handleDeleteMemory = async (entry: MemoryEntry) => {
    try {
      await agentCoreApi.deleteMemory(agentId, entry.id);
      setData((prev) => ({
        ...prev,
        memories: prev.memories.filter((m) => m.id !== entry.id),
      }));
      notify("Memory removed.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not delete memory.", "error");
    }
  };

  const handleClearMemories = async () => {
    try {
      await agentCoreApi.clearMemories(agentId);
      setData((prev) => ({ ...prev, memories: [] }));
      notify("All agent memories cleared.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not clear memories.", "error");
    }
  };

  const toggleMemType = (typeName: MemoryTypeName) => {
    const exists = config.memory.types.includes(typeName);
    const nextTypes = exists
      ? config.memory.types.filter((t) => t !== typeName)
      : [...config.memory.types, typeName];
    setDraft({ ...config, memory: { ...config.memory, types: nextTypes } });
  };

  return (
    <section className="grouped-card section-card" aria-label="Agent Intelligence Configuration">
      <div className="toolbar-row">
        <div>
          <h3 className="card-heading">Agent Intelligence (Core Engine)</h3>
          <p className="muted-copy">
            Memory, context-window budget, planning, and loop safeguards (profiles never grant tool permissions).
          </p>
        </div>
        <button
          type="button"
          aria-expanded={advanced}
          className="btn btn-secondary btn-compact"
          onClick={() => setAdvanced((v) => !v)}
        >
          {advanced ? "Basic View" : "Advanced View"}
        </button>
      </div>

      <form className="form-stack" onSubmit={handleSave}>
        <FormField id="intel-profile" label="Execution Profile">
          <select
            id="intel-profile"
            className="input"
            value={activeProfileId}
            onChange={(e) => {
              const found = profiles.find((p) => p.id === e.target.value);
              if (found) applyProfile(found);
              else setSelectedProfileId("");
            }}
          >
            <option value="">Custom / Default</option>
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} — {p.description}
              </option>
            ))}
          </select>
        </FormField>

        <Switch
          checked={config.memory.enabled}
          label="Enable persistent memory"
          description="Retrieve relevant memories before runs (wrapped as untrusted context)."
          onChange={(enabled) =>
            setDraft({ ...config, memory: { ...config.memory, enabled } })
          }
        />

        <Switch
          checked={config.planning.enabled}
          label="Enable task planning"
          description="Generate concise user-visible steps for multi-step requests."
          onChange={(enabled) =>
            setDraft({ ...config, planning: { ...config.planning, enabled } })
          }
        />

        <div className="form-grid-2">
          <FormField id="intel-ctx-win" label="Context Window (tokens)">
            <input
              id="intel-ctx-win"
              type="number"
              inputMode="numeric"
              className="input mono"
              min={2048}
              max={2000000}
              value={config.context.context_window}
              onChange={(e) =>
                setDraft({
                  ...config,
                  context: {
                    ...config.context,
                    context_window: Number(e.target.value) || 32000,
                  },
                })
              }
            />
          </FormField>
          <FormField id="intel-max-tools" label="Max Tool Calls / Run">
            <input
              id="intel-max-tools"
              type="number"
              inputMode="numeric"
              className="input mono"
              min={0}
              max={30}
              value={config.loop.max_tool_calls}
              onChange={(e) =>
                setDraft({
                  ...config,
                  loop: {
                    ...config.loop,
                    max_tool_calls: Math.max(0, Number(e.target.value) || 0),
                  },
                })
              }
            />
          </FormField>
        </div>

        {advanced ? (
          <div className="form-stack">
            <div className="form-grid-2">
              <FormField id="intel-max-iters" label="Max Iterations">
                <input
                  id="intel-max-iters"
                  type="number"
                  inputMode="numeric"
                  className="input mono"
                  min={1}
                  max={25}
                  value={config.loop.max_iterations}
                  onChange={(e) =>
                    setDraft({
                      ...config,
                      loop: {
                        ...config.loop,
                        max_iterations: Math.max(1, Number(e.target.value) || 6),
                      },
                    })
                  }
                />
              </FormField>
              <FormField id="intel-noprogress" label="No-Progress Threshold">
                <input
                  id="intel-noprogress"
                  type="number"
                  inputMode="numeric"
                  className="input mono"
                  min={1}
                  max={10}
                  value={config.loop.no_progress_threshold}
                  onChange={(e) =>
                    setDraft({
                      ...config,
                      loop: {
                        ...config.loop,
                        no_progress_threshold: Math.max(1, Number(e.target.value) || 2),
                      },
                    })
                  }
                />
              </FormField>
              <FormField id="intel-mem-limit" label="Memory Retrieval Limit">
                <input
                  id="intel-mem-limit"
                  type="number"
                  inputMode="numeric"
                  className="input mono"
                  min={0}
                  max={25}
                  value={config.memory.retrieval_limit}
                  onChange={(e) =>
                    setDraft({
                      ...config,
                      memory: {
                        ...config.memory,
                        retrieval_limit: Math.max(0, Number(e.target.value) || 0),
                      },
                    })
                  }
                />
              </FormField>
              <FormField
                id="intel-embed-model"
                label="Memory Embedding Model"
                hint="Finds memories by meaning, e.g. text-embedding-3-small. Sends this agent's memories and your messages to its provider. Blank matches words only."
              >
                <input
                  id="intel-embed-model"
                  className="input mono"
                  maxLength={160}
                  value={config.memory.embedding_model}
                  onChange={(e) =>
                    setDraft({
                      ...config,
                      memory: { ...config.memory, embedding_model: e.target.value.trim() },
                    })
                  }
                />
              </FormField>
              <FormField
                id="intel-embed-min"
                label="Minimum Similarity"
                hint="0 to 1. Raise it if unrelated memories appear, lower it if related ones are missed."
              >
                <input
                  id="intel-embed-min"
                  type="number"
                  inputMode="decimal"
                  className="input mono"
                  min={0}
                  max={1}
                  step={0.05}
                  disabled={!config.memory.embedding_model}
                  value={config.memory.embedding_min_similarity}
                  onChange={(e) =>
                    setDraft({
                      ...config,
                      memory: {
                        ...config.memory,
                        embedding_min_similarity: Math.min(
                          1,
                          Math.max(0, Number(e.target.value) || 0),
                        ),
                      },
                    })
                  }
                />
              </FormField>
              <FormField
                id="intel-summary-model"
                label="Chat Summary Model"
                hint="A cheaper model from the same provider for summarizing long chats. Blank uses the agent's model."
              >
                <input
                  id="intel-summary-model"
                  className="input mono"
                  maxLength={160}
                  value={config.context.summary_model}
                  onChange={(e) =>
                    setDraft({
                      ...config,
                      context: { ...config.context, summary_model: e.target.value.trim() },
                    })
                  }
                />
              </FormField>
              <FormField id="intel-hist-budget" label="History Budget (tokens)">
                <input
                  id="intel-hist-budget"
                  type="number"
                  inputMode="numeric"
                  className="input mono"
                  min={0}
                  max={256000}
                  value={config.context.history_budget}
                  onChange={(e) =>
                    setDraft({
                      ...config,
                      context: {
                        ...config.context,
                        history_budget: Math.max(0, Number(e.target.value) || 0),
                      },
                    })
                  }
                />
              </FormField>
            </div>
            <div className="form-stack">
              <span className="field-label">Enabled Memory Types</span>
              <div className="action-group">
                {ALL_MEMORY_TYPES.map((mt) => (
                  <button
                    key={mt}
                    type="button"
                    aria-pressed={config.memory.types.includes(mt)}
                    className={`provider-tab ${config.memory.types.includes(mt) ? "provider-tab-active" : ""}`}
                    onClick={() => toggleMemType(mt)}
                  >
                    {mt.replace("_", " ")}
                  </button>
                ))}
              </div>
            </div>
            <Switch
              checked={config.context.auto_compact}
              label="Auto-compact older context"
              description="Summarize dropped history & trim oversized tool results when near budget."
              onChange={(auto_compact) =>
                setDraft({ ...config, context: { ...config.context, auto_compact } })
              }
            />
            <Switch
              checked={config.memory.auto_extract}
              label="Auto-save episodic run summaries"
              description="Stores sanitized task outcomes after completed runs (skips secrets)."
              onChange={(auto_extract) =>
                setDraft({ ...config, memory: { ...config.memory, auto_extract } })
              }
            />
          </div>
        ) : null}

        <div className="action-group">
          <button type="submit" className="btn btn-primary btn-compact" disabled={saving}>
            {saving ? "Saving…" : "Save Intelligence"}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={handleReset}
          >
            Reset to Default
          </button>
        </div>
      </form>

      <div className="form-stack" style={{ marginTop: "1rem" }}>
        <div className="toolbar-row">
          <span className="field-label">Stored Memories ({memories.length})</span>
          {memories.length > 0 ? (
            <button
              type="button"
              className="chat-micro-btn"
              onClick={handleClearMemories}
            >
              Clear all
            </button>
          ) : null}
        </div>
        <form className="provider-manual-add" onSubmit={handleAddMemory}>
          <select
            className="input"
            aria-label="Memory type"
            value={newMemType}
            onChange={(e) => setNewMemType(e.target.value as MemoryTypeName)}
          >
            {ALL_MEMORY_TYPES.map((mt) => (
              <option key={mt} value={mt}>
                {mt.replace("_", " ")}
              </option>
            ))}
          </select>
          <input
            type="text"
            className="input"
            aria-label="New memory content"
            placeholder="Add a project fact or constraint…"
            value={newMemContent}
            onChange={(e) => setNewMemContent(e.target.value)}
          />
          <button type="submit" className="btn btn-secondary btn-compact" disabled={addingMem}>
            Add
          </button>
        </form>
        {memories.length === 0 ? (
          <p className="muted-copy">No memories stored for this agent yet.</p>
        ) : (
          <ul className="provider-manual-list">
            {memories.slice(0, 12).map((entry) => (
              <li key={entry.id} className="provider-manual-row">
                <div>
                  <StatusBadge label={entry.memory_type.replace("_", " ")} tone="muted" />{" "}
                  <span>{entry.summary ?? entry.content}</span>
                </div>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label="Delete memory"
                  onClick={() => handleDeleteMemory(entry)}
                >
                  <TrashIcon />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
