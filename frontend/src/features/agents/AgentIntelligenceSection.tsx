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
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { FormField } from "../../components/ui/FormField";
import { TrashIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { AgentSettingsFields } from "./AgentSettingsFields";
import { ALL_MEMORY_TYPES, applyProfile, settingsProblem } from "./agentSettings";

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
  const [confirmClear, setConfirmClear] = useState(false);
  const [clearing, setClearing] = useState(false);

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

  const chooseProfile = (profile: ExecutionProfile) => {
    setSelectedProfileId(profile.id);
    setDraft(applyProfile(config, profile));
  };

  const handleSave = async (event: FormEvent) => {
    event.preventDefault();
    const problem = settingsProblem(config);
    if (problem) {
      setAdvanced(true);
      notify(problem.message, "error");
      return;
    }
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
    if (basic) chooseProfile(basic);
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
    setClearing(true);
    try {
      await agentCoreApi.clearMemories(agentId);
      setData((prev) => ({ ...prev, memories: [] }));
      notify("All agent memories cleared.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not clear memories.", "error");
    } finally {
      setClearing(false);
      setConfirmClear(false);
    }
  };

  const changeConfig = (next: AgentIntelligenceConfig) => {
    if (!draft) setSelectedProfileId(activeProfileId);
    setDraft(next);
  };

  return (
    <section className="grouped-card section-card" aria-label="Agent Intelligence Configuration">
      <div className="toolbar-row">
        <div>
          <h3 className="card-heading">Agent Intelligence (Core Engine)</h3>
          <p className="muted-copy">
            Limits, approval, memory, and context. A profile fills in these settings; it never changes tool
            permissions, approval, or token limits.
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

      <form className="form-stack" onSubmit={handleSave} noValidate>
        <FormField id="intel-profile" label="Execution Profile">
          <select
            id="intel-profile"
            className="input"
            value={activeProfileId}
            onChange={(e) => {
              const found = profiles.find((p) => p.id === e.target.value);
              if (found) chooseProfile(found);
              else {
                setSelectedProfileId("");
                setDraft(config);
              }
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

        {(["behavior", "memory", "context"] as const).map((group) => (
          <fieldset key={group} className="settings-group">
            <legend className="field-label">
              {group === "behavior" ? "Behavior & Limits" : group === "memory" ? "Memory" : "Context"}
            </legend>
            <AgentSettingsFields
              group={group}
              config={config}
              advanced={advanced}
              onChange={changeConfig}
            />
          </fieldset>
        ))}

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
              onClick={() => setConfirmClear(true)}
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
      <ConfirmDialog
        open={confirmClear}
        title={`Delete all ${memories.length} memories?`}
        description="The agent forgets everything stored here. This cannot be undone."
        confirmLabel="Delete All"
        destructive
        busy={clearing}
        onCancel={() => setConfirmClear(false)}
        onConfirm={handleClearMemories}
      />
    </section>
  );
}
