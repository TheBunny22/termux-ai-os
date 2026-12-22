import { useCallback, useEffect, useMemo, useState } from "react";
import { agentCoreApi, type MemoryTypeName } from "../../api/modules/agentCore";
import {
  agentsApi,
  extensionsApi,
  providersApi,
  type BackendModelInfo,
  type BackendTool,
} from "../../api/modules/controlPlane";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { FormField } from "../../components/ui/FormField";
import { ChevronLeftIcon } from "../../components/ui/Icons";
import { ModelPicker } from "../../components/ui/ModelPicker";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Switch } from "../../components/ui/Switch";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";

interface AgentWizardPageProps {
  onNavigate: (path: string) => void;
}

type TemplateId = "assistant" | "research" | "coding" | "analyst" | "automation" | "custom";
type MemoryPreset = "none" | "conversation" | "persistent" | "advanced";
type BehaviorPreset = "fast" | "balanced" | "deep" | "custom";

const TEMPLATES: Record<
  TemplateId,
  {
    label: string;
    description: string;
    prompt: string;
    recommendedTools: string[];
    defaultMemory: MemoryPreset;
    defaultBehavior: BehaviorPreset;
  }
> = {
  assistant: {
    label: "General Assistant",
    description: "Everyday Q&A, concise summaries, and safe reminders.",
    prompt: "You are a concise, helpful AI assistant running on Termux AI OS.",
    recommendedTools: ["time.now", "memory_search"],
    defaultMemory: "conversation",
    defaultBehavior: "fast",
  },
  research: {
    label: "Research Agent",
    description: "Finds papers, GitHub repos, docs, and verifies dates & sources.",
    prompt:
      "You are a research-only agent. Verify dates and cite source URLs from real tool results. Never fabricate sources.",
    recommendedTools: [
      "web_search",
      "web_fetch",
      "research_search",
      "github_search",
      "memory_search",
      "memory_store",
    ],
    defaultMemory: "persistent",
    defaultBehavior: "deep",
  },
  coding: {
    label: "Coding Agent",
    description: "Inspects workspace files, searches code, and proposes clean fixes.",
    prompt: "You are a senior software engineer. Read files before editing and explain changes concisely.",
    recommendedTools: ["workspace.list_files", "workspace.read_file", "workspace.search_text", "memory_search"],
    defaultMemory: "persistent",
    defaultBehavior: "balanced",
  },
  analyst: {
    label: "Data Analyst",
    description: "Summarizes structured findings and compares metrics.",
    prompt: "You are an analytical assistant. Present findings clearly in tables and cite exact values.",
    recommendedTools: ["memory_search", "memory_store", "time.now"],
    defaultMemory: "persistent",
    defaultBehavior: "balanced",
  },
  automation: {
    label: "Automation Agent",
    description: "Plans multi-step operational checks within strict tool budgets.",
    prompt: "You execute multi-step checks safely within approved read-only boundaries.",
    recommendedTools: ["time.now", "workspace.list_files", "memory_search"],
    defaultMemory: "conversation",
    defaultBehavior: "balanced",
  },
  custom: {
    label: "Custom Agent",
    description: "Start from a blank template with manual control.",
    prompt: "",
    recommendedTools: [],
    defaultMemory: "conversation",
    defaultBehavior: "balanced",
  },
};

function toSlug(value: string): string {
  return value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export function AgentWizardPage({ onNavigate }: AgentWizardPageProps) {
  const { notify } = useToast();
  const depsLoader = useCallback(async () => {
    const [providers, tools, profiles] = await Promise.all([
      providersApi.list(),
      extensionsApi.listTools(),
      agentCoreApi.listProfiles(),
    ]);
    return { providers, tools, profiles };
  }, []);
  const deps = useAsyncResource(depsLoader);

  const [step, setStep] = useState(1);
  const [template, setTemplate] = useState<TemplateId>("research");
  const [name, setName] = useState("Research Assistant");
  const [slug, setSlug] = useState("research-assistant");
  const [description, setDescription] = useState(TEMPLATES.research.description);
  const [systemPrompt, setSystemPrompt] = useState(TEMPLATES.research.prompt);

  const [providerId, setProviderId] = useState("");
  const [model, setModel] = useState("");
  const [models, setModels] = useState<BackendModelInfo[]>([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [testingConn, setTestingConn] = useState(false);
  const [connStatus, setConnStatus] = useState<string | null>(null);

  const [selectedTools, setSelectedTools] = useState<string[]>(TEMPLATES.research.recommendedTools);
  const [memoryPreset, setMemoryPreset] = useState<MemoryPreset>("persistent");
  const [contextWindow, setContextWindow] = useState(32000);
  const [autoCompact, setAutoCompact] = useState(true);
  const [behaviorPreset, setBehaviorPreset] = useState<BehaviorPreset>("deep");
  const [nameError, setNameError] = useState<string | undefined>(undefined);
  const [submitting, setSubmitting] = useState(false);

  // Prioritize Gemini or first enabled provider automatically.
  useEffect(() => {
    if (deps.state.status !== "success" || providerId) return;
    const enabled = deps.state.data.providers.filter((p) => p.enabled);
    const preferred = enabled.find((p) => p.providerType === "gemini") ?? enabled[0];
    if (preferred) {
      setProviderId(preferred.id);
      if (preferred.defaultModel) setModel(preferred.defaultModel);
    }
  }, [deps.state, providerId]);

  useEffect(() => {
    if (!providerId) return;
    setModelsLoading(true);
    providersApi
      .listModels(providerId)
      .then((list) => {
        setModels(list);
        if (!model && list[0]) setModel(list[0].id);
        const match = list.find((m) => m.id === model);
        if (match?.context_window) setContextWindow(match.context_window);
      })
      .catch(() => setModels([]))
      .finally(() => setModelsLoading(false));
  }, [providerId, model]);

  const availableTools = useMemo(() => {
    if (deps.state.status !== "success") return [];
    return deps.state.data.tools.filter((t) => t.enabled);
  }, [deps.state]);

  const applyTemplate = (nextId: TemplateId) => {
    const tpl = TEMPLATES[nextId];
    setTemplate(nextId);
    setName(tpl.label);
    setSlug(toSlug(tpl.label) || "custom-agent");
    setDescription(tpl.description);
    setSystemPrompt(tpl.prompt);
    setMemoryPreset(tpl.defaultMemory);
    setBehaviorPreset(tpl.defaultBehavior);
    setNameError(undefined);
    const existingNames = new Set(availableTools.map((t) => t.name));
    setSelectedTools(tpl.recommendedTools.filter((t) => existingNames.has(t)));
  };

  const handleTestProvider = async () => {
    if (!providerId) return;
    setTestingConn(true);
    setConnStatus(null);
    try {
      const res = await providersApi.test(providerId);
      setConnStatus(`${res.status.toUpperCase()}: ${res.message}`);
    } catch (error) {
      setConnStatus(error instanceof Error ? error.message : "Test failed.");
    } finally {
      setTestingConn(false);
    }
  };

  const toggleTool = (tool: BackendTool) => {
    setSelectedTools((prev) =>
      prev.includes(tool.name) ? prev.filter((n) => n !== tool.name) : [...prev, tool.name],
    );
  };

  const memoryTypesForPreset = (preset: MemoryPreset): MemoryTypeName[] => {
    if (preset === "none") return [];
    if (preset === "conversation") return ["working", "short_term"];
    if (preset === "persistent") return ["working", "short_term", "long_term", "episodic"];
    return ["working", "short_term", "long_term", "episodic", "semantic"];
  };

  const handleFinish = async (activate: boolean) => {
    if (name.trim().length < 2) {
      setNameError("Enter at least 2 characters.");
      setStep(1);
      return;
    }
    if (!providerId || !model.trim()) {
      notify("Select a provider and model first.", "error");
      return;
    }
    setSubmitting(true);
    try {
      const maxSteps = behaviorPreset === "fast" ? 4 : behaviorPreset === "deep" ? 8 : 6;
      const created = await agentsApi.create({
        name: name.trim(),
        slug: slug.trim() || toSlug(name) || "agent",
        description: description.trim(),
        providerId,
        model: model.trim(),
        systemPrompt: systemPrompt.trim(),
        restartPolicy: "on_failure",
        maxRestarts: 5,
        heartbeatIntervalSec: 10,
        maxConcurrentRuns: 1,
        parameters: { temperature: 0.2, maxTokens: 2048, maxToolSteps: maxSteps },
      });

      const validToolNames = new Set(availableTools.map((t) => t.name));
      const perms = selectedTools
        .filter((t) => validToolNames.has(t))
        .map((t) => ({
          scope_type: "tool" as const,
          resource_id: t,
          action: "invoke" as const,
          allowed: true,
        }));
      if (perms.length > 0) {
        await agentsApi.replacePermissions(created.id, perms);
      }

      const profileId =
        behaviorPreset === "fast"
          ? "basic-assistant"
          : behaviorPreset === "deep"
            ? "research-agent"
            : "coding-agent";
      const baseProfile =
        deps.state.status === "success"
          ? deps.state.data.profiles.find((p) => p.id === profileId)
          : undefined;
      if (baseProfile) {
        const cfg = structuredClone(baseProfile.config);
        cfg.memory.enabled = memoryPreset !== "none";
        cfg.memory.types = memoryTypesForPreset(memoryPreset);
        cfg.context.context_window = contextWindow;
        cfg.context.auto_compact = autoCompact;
        await agentCoreApi.updateIntelligence(created.id, {
          profile_id: profileId,
          config: cfg,
        });
      }

      notify(activate ? `Created & activated "${created.name}".` : `Saved "${created.name}" as draft.`);
      onNavigate(activate ? `/agents/${created.id}/console` : `/agents/${created.id}`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not create agent.", "error");
    } finally {
      setSubmitting(false);
    }
  };

  if (deps.state.status === "loading") {
    return (
      <div className="grouped-card">
        <LoadingState label="Preparing Agent Setup Wizard…" />
      </div>
    );
  }
  if (deps.state.status === "error") {
    return (
      <div className="grouped-card">
        <ErrorState message={deps.state.message} onRetry={deps.reload} />
      </div>
    );
  }
  if (deps.state.status === "empty") return null;

  const { providers } = deps.state.data;
  const recommendedSet = new Set(TEMPLATES[template].recommendedTools);

  return (
    <div className="page-stack">
      <div className="toolbar-row">
        <button type="button" className="btn btn-secondary btn-compact" onClick={() => onNavigate("/agents")}>
          <ChevronLeftIcon />
          <span>Back to Agents</span>
        </button>
        <span className="mono muted-copy">Step {step} of 7</span>
      </div>

      <nav className="wizard-steps" aria-label="Wizard steps">
        {[
          [1, "Identity"],
          [2, "Provider"],
          [3, "Tools"],
          [4, "Memory"],
          [5, "Context"],
          [6, "Behavior"],
          [7, "Review"],
        ].map(([num, title]) => (
          <button
            key={num}
            type="button"
            className={`wizard-step-pill ${step === num ? "wizard-step-pill-active" : ""}`}
            aria-current={step === num ? "step" : undefined}
            onClick={() => setStep(Number(num))}
          >
            {num}. {title}
          </button>
        ))}
      </nav>

      <div className="grouped-card section-card">
        {step === 1 ? (
          <div className="form-stack">
            <h2 className="card-heading">1. Agent Identity & Purpose</h2>
            <div className="provider-tabs" role="tablist" aria-label="Agent templates">
              {(Object.keys(TEMPLATES) as TemplateId[]).map((id) => (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={template === id}
                  className={`provider-tab ${template === id ? "provider-tab-active" : ""}`}
                  onClick={() => applyTemplate(id)}
                >
                  {TEMPLATES[id].label}
                </button>
              ))}
            </div>
            <FormField id="wiz-name" label="Agent Name" error={nameError}>
              <input
                id="wiz-name"
                className="input"
                aria-invalid={Boolean(nameError)}
                value={name}
                onChange={(e) => {
                  const nextName = e.target.value;
                  setName(nextName);
                  setSlug(toSlug(nextName) || "agent");
                  if (nameError && nextName.trim().length >= 2) {
                    setNameError(undefined);
                  }
                }}
              />
            </FormField>
            <FormField id="wiz-desc" label="Purpose / Description">
              <input
                id="wiz-desc"
                className="input"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </FormField>
            <FormField id="wiz-prompt" label="Instructions">
              <textarea
                id="wiz-prompt"
                rows={3}
                className="input"
                value={systemPrompt}
                onChange={(e) => setSystemPrompt(e.target.value)}
              />
            </FormField>
          </div>
        ) : null}

        {step === 2 ? (
          <div className="form-stack">
            <h2 className="card-heading">2. Choose AI Provider & Model</h2>
            <FormField id="wiz-prov" label="Configured Provider">
              <select
                id="wiz-prov"
                className="input"
                value={providerId}
                onChange={(e) => {
                  setProviderId(e.target.value);
                  const found = providers.find((p) => p.id === e.target.value);
                  setModel(found?.defaultModel ?? "");
                }}
              >
                <option value="">Select provider…</option>
                {providers.map((p) => (
                  <option key={p.id} value={p.id} disabled={!p.enabled}>
                    {p.name} ({p.providerType}) {!p.enabled ? "— disabled" : `— ${p.lastTestStatus}`}
                  </option>
                ))}
              </select>
            </FormField>
            <div className="action-group">
              <button
                type="button"
                className="btn btn-secondary btn-compact"
                disabled={!providerId || testingConn}
                onClick={handleTestProvider}
              >
                {testingConn ? "Testing…" : "Test Connection"}
              </button>
              {connStatus ? <span className="muted-copy mono">{connStatus}</span> : null}
            </div>
            <FormField id="wiz-model" label="Model">
              <ModelPicker
                id="wiz-model"
                value={model}
                models={models}
                loading={modelsLoading}
                error={null}
                providerSelected={Boolean(providerId)}
                onRefresh={() => {}}
                onChange={setModel}
              />
            </FormField>
          </div>
        ) : null}

        {step === 3 ? (
          <div className="form-stack">
            <h2 className="card-heading">3. Assign Tools (Safe Least-Privilege)</h2>
            <p className="muted-copy">
              Recommended tools for {TEMPLATES[template].label} are highlighted. Dangerous write/shell tools are never auto-enabled.
            </p>
            <ul className="provider-manual-list">
              {availableTools.map((tool) => {
                const checked = selectedTools.includes(tool.name);
                const recommended = recommendedSet.has(tool.name);
                return (
                  <li key={tool.name} className="provider-manual-row">
                    <div>
                      <div className="action-group">
                        <strong className="mono">{tool.name}</strong>
                        {recommended ? <StatusBadge label="Recommended" tone="ok" /> : null}
                        <StatusBadge label={tool.permission_scope} tone="muted" />
                      </div>
                      <p className="muted-copy" style={{ margin: "0.2rem 0 0" }}>
                        {tool.description}
                      </p>
                    </div>
                    <button
                      type="button"
                      aria-pressed={checked}
                      className={`btn btn-compact ${checked ? "btn-primary" : "btn-secondary"}`}
                      onClick={() => toggleTool(tool)}
                    >
                      {checked ? "Added" : "Add"}
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}

        {step === 4 ? (
          <div className="form-stack">
            <h2 className="card-heading">4. Memory Configuration</h2>
            {(
              [
                ["none", "No Memory", "Stateless — responds only from the current prompt."],
                ["conversation", "Conversation Memory", "Working + short-term context for the active chat."],
                ["persistent", "Persistent Memory (Recommended)", "Retains long-term facts and episodic run summaries."],
                ["advanced", "Advanced Memory", "All 5 memory categories including semantic notes."],
              ] as const
            ).map(([id, title, desc]) => (
              <button
                key={id}
                type="button"
                aria-pressed={memoryPreset === id}
                className={`office-desk-card ${memoryPreset === id ? "office-desk-card-selected" : ""}`}
                onClick={() => setMemoryPreset(id)}
              >
                <span className="row-title">{title}</span>
                <span className="muted-copy">{desc}</span>
              </button>
            ))}
          </div>
        ) : null}

        {step === 5 ? (
          <div className="form-stack">
            <h2 className="card-heading">5. Context Window Budget</h2>
            <FormField id="wiz-ctx" label="Context Capacity (tokens)">
              <input
                id="wiz-ctx"
                type="number"
                inputMode="numeric"
                className="input mono"
                min={2048}
                max={2000000}
                value={contextWindow}
                onChange={(e) => setContextWindow(Number(e.target.value) || 32000)}
              />
            </FormField>
            <Switch
              checked={autoCompact}
              label="Automatic context management & compaction (Recommended)"
              description="Safely summarizes older history before reaching model limits."
              onChange={setAutoCompact}
            />
          </div>
        ) : null}

        {step === 6 ? (
          <div className="form-stack">
            <h2 className="card-heading">6. Agent Behavior Preset</h2>
            {(
              [
                ["fast", "Fast", "Low iteration budget (4), minimal planning, quick replies."],
                ["balanced", "Balanced", "Moderate planning (6 steps) and tool execution."],
                ["deep", "Deep Research", "Multi-step planning (8 steps) and persistent source tracking."],
              ] as const
            ).map(([id, title, desc]) => (
              <button
                key={id}
                type="button"
                aria-pressed={behaviorPreset === id}
                className={`office-desk-card ${behaviorPreset === id ? "office-desk-card-selected" : ""}`}
                onClick={() => setBehaviorPreset(id)}
              >
                <span className="row-title">{title}</span>
                <span className="muted-copy">{desc}</span>
              </button>
            ))}
          </div>
        ) : null}

        {step === 7 ? (
          <div className="form-stack">
            <h2 className="card-heading">7. Review & Activate</h2>
            <dl className="chat-details-grid">
              <div><dt>Name</dt><dd>{name}</dd></div>
              <div><dt>Model</dt><dd className="mono">{model || "Not selected"}</dd></div>
              <div><dt>Tools</dt><dd className="mono">{selectedTools.length ? selectedTools.join(", ") : "None"}</dd></div>
              <div><dt>Memory</dt><dd>{memoryPreset}</dd></div>
              <div><dt>Context</dt><dd className="mono">{contextWindow.toLocaleString()} tok</dd></div>
              <div><dt>Behavior</dt><dd>{behaviorPreset}</dd></div>
            </dl>
            <div className="action-group">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={submitting}
                onClick={() => void handleFinish(false)}
              >
                Save Draft
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={submitting}
                onClick={() => void handleFinish(true)}
              >
                {submitting ? "Creating…" : "Activate & Open Console"}
              </button>
            </div>
          </div>
        ) : null}

        <div className="toolbar-row" style={{ marginTop: "1rem" }}>
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            disabled={step <= 1}
            onClick={() => setStep((s) => Math.max(1, s - 1))}
          >
            Previous
          </button>
          {step < 7 ? (
            <button
              type="button"
              className="btn btn-primary btn-compact"
              onClick={() => {
                if (step === 1 && name.trim().length < 2) {
                  setNameError("Enter at least 2 characters.");
                  return;
                }
                setStep((s) => Math.min(7, s + 1));
              }}
            >
              Next Step
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
