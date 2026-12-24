import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import { agentCoreApi, type AgentIntelligenceConfig } from "../../api/modules/agentCore";
import {
  agentSetupApi,
  type AgentBlueprint,
  type AgentTemplate,
} from "../../api/modules/agentSetup";
import {
  agentsApi,
  extensionsApi,
  providersApi,
  type BackendModelInfo,
} from "../../api/modules/controlPlane";
import { skillsApi } from "../../api/modules/skills";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { FormField } from "../../components/ui/FormField";
import { ChevronLeftIcon } from "../../components/ui/Icons";
import { ModelPicker } from "../../components/ui/ModelPicker";
import { Stepper } from "../../components/ui/Stepper";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import type { RestartPolicy } from "../../types/domain";
import { parseAgentFile, toSlug } from "./agentFile";
import {
  applyMemoryPreset,
  applyProfile,
  memoryPresetOf,
  settingsProblem,
  type MemoryPreset,
} from "./agentSettings";
import { AgentSettingsFields } from "./AgentSettingsFields";

interface AgentWizardPageProps {
  /** Start from a copy of this agent. */
  copyFrom?: string;
  onNavigate: (path: string) => void;
}

const STEPS = ["Identity", "Provider", "Tools", "Memory", "Context", "Behavior", "Review"].map(
  (label) => ({ label }),
);

const FIRST_TEMPLATE = "builtin-assistant";

const MEMORY_PRESETS: readonly [MemoryPreset, string, string][] = [
  ["none", "No Memory", "Every message is answered on its own. Earlier chat messages are not sent."],
  ["conversation", "Conversation Memory", "Remembers the active chat and short-term notes."],
  ["persistent", "Persistent Memory", "Also keeps long-term facts and results of earlier runs."],
  ["advanced", "Advanced Memory", "All five kinds of memory, including general knowledge notes."],
];

const RESTART_LABELS: Record<RestartPolicy, string> = {
  on_failure: "On failure",
  always: "Always",
  never: "Never",
};

const sameLoop = (a: AgentIntelligenceConfig, b: AgentIntelligenceConfig) =>
  JSON.stringify([a.loop, a.planning]) === JSON.stringify([b.loop, b.planning]);

export function AgentWizardPage({ copyFrom, onNavigate }: AgentWizardPageProps) {
  const { notify } = useToast();
  const depsLoader = useCallback(async () => {
    const [providers, tools, profiles, templates, skills, copied] = await Promise.all([
      providersApi.list(),
      extensionsApi.listTools(),
      agentCoreApi.listProfiles(),
      agentSetupApi.listTemplates(),
      skillsApi.list(),
      copyFrom ? agentSetupApi.exportAgent(copyFrom) : null,
    ]);
    return { providers, tools, profiles, templates, skills, copied };
  }, [copyFrom]);
  const deps = useAsyncResource(depsLoader);

  const [step, setStep] = useState(1);
  const [draft, setDraft] = useState<AgentBlueprint | null>(null);
  /** The template's id, or "copy" / "file". */
  const [source, setSource] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [providerId, setProviderId] = useState("");
  const [sourceNote, setSourceNote] = useState<string | null>(null);
  const [models, setModels] = useState<BackendModelInfo[]>([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [modelsVersion, setModelsVersion] = useState(0);
  const [testingConn, setTestingConn] = useState(false);
  const [connStatus, setConnStatus] = useState<string | null>(null);
  const [advanced, setAdvanced] = useState(false);
  const [nameError, setNameError] = useState<string>();
  const [formError, setFormError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [deleteTemplate, setDeleteTemplate] = useState<AgentTemplate | null>(null);
  const [deleting, setDeleting] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const data = deps.state.status === "success" ? deps.state.data : null;

  const load = useCallback(
    (blueprint: AgentBlueprint, from: string) => {
      if (!data) return;
      const next = structuredClone(blueprint);
      const enabled = data.providers.filter((p) => p.enabled && !p.planned);
      const wanted = enabled.find((p) => p.name === next.provider);
      const provider =
        wanted ?? enabled.find((p) => p.providerType === "gemini") ?? enabled[0] ?? null;
      setSourceNote(
        next.provider && !wanted
          ? `Provider "${next.provider}" is not available here. Check the provider and model in step 2.`
          : null,
      );
      if (!wanted || !next.model) next.model = provider?.defaultModel ?? "";
      if (from === "copy") next.name = `${next.name} (copy)`.slice(0, 100);
      setProviderId(provider?.id ?? "");
      setConnStatus(null);
      setDraft(next);
      setSource(from);
      setSlug(toSlug(next.name) || "agent");
      setSlugTouched(false);
      setNameError(undefined);
      setFormError("");
    },
    [data],
  );

  // Fill the form once when the data arrives.
  useEffect(() => {
    if (!data || draft) return;
    if (data.copied) {
      load(data.copied, "copy");
      return;
    }
    const first = data.templates.find((t) => t.id === FIRST_TEMPLATE) ?? data.templates[0];
    if (first) load(first.blueprint, first.id);
  }, [data, draft, load]);

  useEffect(() => {
    if (!providerId) {
      setModels([]);
      return;
    }
    let alive = true;
    setModelsLoading(true);
    setModelsError(null);
    providersApi
      .listModels(providerId)
      .then((list) => {
        if (!alive) return;
        setModels(list);
        setDraft((prev) => {
          if (!prev || prev.model) return prev;
          return { ...prev, model: list[0]?.id ?? "" };
        });
      })
      .catch((error: unknown) => {
        if (!alive) return;
        setModels([]);
        setModelsError(error instanceof Error ? error.message : "Could not load models.");
      })
      .finally(() => {
        if (alive) setModelsLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [providerId, modelsVersion]);

  if (deps.state.status === "loading") {
    return (
      <div className="grouped-card">
        <LoadingState label="Preparing Agent Setup Wizard…" />
      </div>
    );
  }
  if (!data || !draft) {
    return (
      <div className="grouped-card">
        <ErrorState
          message={deps.state.status === "error" ? deps.state.message : "No agent template found."}
          onRetry={deps.reload}
        />
      </div>
    );
  }

  const patch = (change: Partial<AgentBlueprint>) => setDraft({ ...draft, ...change });
  const setConfig = (intelligence: AgentIntelligenceConfig) => patch({ intelligence });
  const config = draft.intelligence;
  const contextLimit = models.find((m) => m.id === draft.model)?.context_window ?? null;

  const chooseModel = (model: string) => {
    const known = models.find((m) => m.id === model)?.context_window;
    patch({
      model,
      intelligence: known
        ? { ...config, context: { ...config.context, context_window: known } }
        : config,
    });
  };

  const handleFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    const base = data.templates.find((t) => t.is_builtin)?.blueprint;
    if (!file || !base) return;
    try {
      if (file.size > 1024 * 1024) throw new Error("This file is too large for an agent file.");
      load(parseAgentFile(await file.text(), base), "file");
      notify(`Loaded ${file.name}. Review it and create the agent.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not read the file.", "error");
    }
  };

  const handleDeleteTemplate = async () => {
    if (!deleteTemplate) return;
    setDeleting(true);
    try {
      await agentSetupApi.deleteTemplate(deleteTemplate.id);
      deps.setData((prev) => ({
        ...prev,
        templates: prev.templates.filter((t) => t.id !== deleteTemplate.id),
      }));
      if (source === deleteTemplate.id) setSource("");
      notify("Template deleted.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not delete the template.", "error");
    } finally {
      setDeleting(false);
      setDeleteTemplate(null);
    }
  };

  const handleTestProvider = async () => {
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

  const toggle = (key: "tools" | "skills", id: string) =>
    patch({
      [key]: draft[key].includes(id) ? draft[key].filter((x) => x !== id) : [...draft[key], id],
    });

  /** Wrong values in the form with the step where they are fixed. */
  const problem = (): [number, string] | null => {
    if (draft.name.trim().length < 2) return [1, "Name: Enter at least 2 characters."];
    if (!/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug) || slug.length < 2) {
      return [1, "Slug: Use at least 2 lowercase letters or numbers, with hyphens between them."];
    }
    if (!providerId || !draft.model.trim()) return [2, "Select a provider and model first."];
    const { temperature, max_tokens } = draft.parameters;
    if (!(temperature >= 0 && temperature <= 2)) return [2, "Temperature: Enter 0 to 2."];
    if (!Number.isInteger(max_tokens) || max_tokens < 64 || max_tokens > 128_000) {
      return [2, "Max Answer Tokens: Enter a whole number from 64 to 128,000."];
    }
    const setting = settingsProblem(config);
    if (!setting) return null;
    return [{ memory: 4, context: 5, behavior: 6 }[setting.group], setting.message];
  };

  const handleFinish = async (activate: boolean) => {
    const found = problem();
    if (found) {
      setStep(found[0]);
      setAdvanced(true);
      setFormError(found[1]);
      if (found[1].startsWith("Name:")) setNameError("Enter at least 2 characters.");
      return;
    }
    setFormError("");
    setSubmitting(true);
    try {
      const { agent, warnings } = await agentSetupApi.importAgent(slug, providerId, {
        ...draft,
        name: draft.name.trim(),
        description: draft.description.trim(),
        model: draft.model.trim(),
        system_prompt: draft.system_prompt.trim(),
      });
      if (warnings.length > 0) notify(warnings.join(" "), "error");
      if (!activate) {
        notify(`Saved "${agent.name}". Start it when you want to use it.`);
        onNavigate(`/agents/${agent.id}`);
        return;
      }
      try {
        await agentsApi.start(agent.id);
        notify(`Created and started "${agent.name}".`);
        onNavigate(`/agents/${agent.id}/console`);
      } catch (error) {
        // The agent exists now, so leave the form: a second try would create a duplicate.
        const reason = error instanceof Error ? error.message : "Unknown error.";
        notify(`Created "${agent.name}", but it could not start: ${reason}`, "error");
        onNavigate(`/agents/${agent.id}`);
      }
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "Could not create agent.");
    } finally {
      setSubmitting(false);
    }
  };

  const goTo = (next: number) => {
    if (step === 1 && next > 1 && draft.name.trim().length < 2) {
      setNameError("Enter at least 2 characters.");
      return;
    }
    setFormError("");
    setStep(Math.min(STEPS.length, Math.max(1, next)));
  };

  const knownTools = new Set(data.tools.filter((t) => t.enabled).map((t) => t.name));
  const missingTools = draft.tools.filter((name) => !knownTools.has(name));
  const approvedSkills = data.skills.filter((s) => s.enabled);
  const missingSkills = draft.skills.filter((id) => !approvedSkills.some((s) => s.id === id));
  const preset = memoryPresetOf(config);
  const profile = data.profiles.find((p) => sameLoop(applyProfile(config, p), config));

  return (
    <div className="page-stack">
      <div className="toolbar-row">
        <button type="button" className="btn btn-secondary btn-compact" onClick={() => onNavigate("/agents")}>
          <ChevronLeftIcon />
          <span>Back to Agents</span>
        </button>
        <span className="mono muted-copy">
          Step {step} of {STEPS.length}
        </span>
      </div>

      <Stepper steps={STEPS} currentStep={step} onStepClick={goTo} />

      <div className="grouped-card section-card">
        {formError ? (
          <p className="field-error" role="alert">
            {formError}
          </p>
        ) : null}
        {sourceNote ? (
          <p className="field-hint" role="status">
            {sourceNote}
          </p>
        ) : null}

        {step === 1 ? (
          <div className="form-stack">
            <h2 className="card-heading">1. Agent Identity & Purpose</h2>
            <div className="action-group" role="group" aria-label="Agent templates">
              {data.templates.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  aria-pressed={source === t.id}
                  className={`provider-tab ${source === t.id ? "provider-tab-active" : ""}`}
                  onClick={() => load(t.blueprint, t.id)}
                >
                  {t.is_builtin ? t.blueprint.name : `${t.blueprint.name} (yours)`}
                </button>
              ))}
            </div>
            <div className="action-group">
              <button
                type="button"
                className="btn btn-secondary btn-compact"
                onClick={() => fileRef.current?.click()}
              >
                Import from File
              </button>
              <input
                ref={fileRef}
                type="file"
                accept=".json,application/json"
                hidden
                aria-label="Agent file"
                onChange={(e) => void handleFile(e)}
              />
              {data.templates
                .filter((t) => t.id === source && !t.is_builtin)
                .map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    className="btn btn-secondary btn-compact"
                    onClick={() => setDeleteTemplate(t)}
                  >
                    Delete This Template
                  </button>
                ))}
            </div>
            <FormField id="wiz-name" label="Agent Name" error={nameError}>
              <input
                id="wiz-name"
                className="input"
                maxLength={100}
                aria-invalid={Boolean(nameError)}
                value={draft.name}
                onChange={(e) => {
                  patch({ name: e.target.value });
                  if (!slugTouched) setSlug(toSlug(e.target.value) || "agent");
                  if (e.target.value.trim().length >= 2) setNameError(undefined);
                }}
              />
            </FormField>
            <FormField id="wiz-slug" label="Slug" hint="Short unique name, e.g. research-assistant.">
              <input
                id="wiz-slug"
                className="input mono"
                maxLength={64}
                value={slug}
                onChange={(e) => {
                  setSlugTouched(true);
                  setSlug(e.target.value.trim());
                }}
              />
            </FormField>
            <FormField id="wiz-desc" label="Purpose / Description">
              <input
                id="wiz-desc"
                className="input"
                maxLength={500}
                value={draft.description}
                onChange={(e) => patch({ description: e.target.value })}
              />
            </FormField>
            <FormField id="wiz-prompt" label="Instructions">
              <textarea
                id="wiz-prompt"
                rows={5}
                maxLength={16000}
                className="input textarea"
                value={draft.system_prompt}
                onChange={(e) => patch({ system_prompt: e.target.value })}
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
                  setConnStatus(null);
                  const found = data.providers.find((p) => p.id === e.target.value);
                  patch({ model: found?.defaultModel ?? "" });
                }}
              >
                <option value="">Select provider…</option>
                {data.providers.map((p) => (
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
                onClick={() => void handleTestProvider()}
              >
                {testingConn ? "Testing…" : "Test Connection"}
              </button>
              {connStatus ? <span className="muted-copy mono">{connStatus}</span> : null}
            </div>
            <FormField id="wiz-model" label="Model">
              <ModelPicker
                id="wiz-model"
                value={draft.model}
                models={models}
                loading={modelsLoading}
                error={modelsError}
                providerSelected={Boolean(providerId)}
                onRefresh={() => setModelsVersion((v) => v + 1)}
                onChange={chooseModel}
              />
            </FormField>
            <div className="form-grid-2">
              <FormField id="wiz-temp" label="Temperature" hint="0 is exact, 2 is most varied.">
                <input
                  id="wiz-temp"
                  type="number"
                  inputMode="decimal"
                  min={0}
                  max={2}
                  step={0.1}
                  className="input mono"
                  value={Number.isNaN(draft.parameters.temperature) ? "" : draft.parameters.temperature}
                  onChange={(e) =>
                    patch({
                      parameters: { ...draft.parameters, temperature: e.target.valueAsNumber },
                    })
                  }
                />
              </FormField>
              <FormField id="wiz-max-tokens" label="Max Answer Tokens" hint="Longest single answer.">
                <input
                  id="wiz-max-tokens"
                  type="number"
                  inputMode="numeric"
                  min={64}
                  max={128000}
                  className="input mono"
                  value={Number.isNaN(draft.parameters.max_tokens) ? "" : draft.parameters.max_tokens}
                  onChange={(e) =>
                    patch({
                      parameters: { ...draft.parameters, max_tokens: e.target.valueAsNumber },
                    })
                  }
                />
              </FormField>
            </div>
          </div>
        ) : null}

        {step === 3 ? (
          <div className="form-stack">
            <h2 className="card-heading">3. Tools & Skills</h2>
            <p className="muted-copy">
              {draft.tools.length} of {knownTools.size} tools added. The agent can use only the tools you
              add. For teamwork, add agent_delegate to every agent that takes part.
            </p>
            {missingTools.length > 0 ? (
              <div role="status">
                <p className="field-hint">
                  Not available here and left out when you create the agent: {missingTools.join(", ")}
                </p>
              </div>
            ) : null}
            <ul className="provider-manual-list" aria-label="Tools">
              {data.tools
                .filter((t) => t.enabled)
                .map((tool) => {
                  const added = draft.tools.includes(tool.name);
                  return (
                    <li key={tool.name} className="provider-manual-row">
                      <div style={{ minWidth: 0 }}>
                        <div className="action-group">
                          <strong className="mono" style={{ overflowWrap: "anywhere" }}>
                            {tool.name}
                          </strong>
                          <StatusBadge label={tool.permission_scope} tone="muted" />
                          {tool.source_type !== "builtin" ? (
                            <StatusBadge label={tool.source_type} tone="muted" />
                          ) : null}
                          {tool.risk_level !== "low" ? (
                            <StatusBadge label={`${tool.risk_level} risk`} tone="warning" />
                          ) : null}
                          {tool.available === false ? (
                            <StatusBadge label="Not loaded" tone="error" />
                          ) : null}
                        </div>
                        <p className="muted-copy" style={{ margin: "0.2rem 0 0" }}>
                          {tool.description}
                        </p>
                      </div>
                      <button
                        type="button"
                        aria-pressed={added}
                        aria-label={`${added ? "Remove" : "Add"} ${tool.name}`}
                        className={`btn btn-compact ${added ? "btn-primary" : "btn-secondary"}`}
                        onClick={() => toggle("tools", tool.name)}
                      >
                        {added ? "Added" : "Add"}
                      </button>
                    </li>
                  );
                })}
            </ul>
            <h3 className="card-heading">Skills</h3>
            {missingSkills.length > 0 ? (
              <p className="field-hint" role="status">
                Not approved here and left out: {missingSkills.join(", ")}
              </p>
            ) : null}
            {approvedSkills.length === 0 ? (
              <p className="muted-copy">No approved skills. Approve them on the Skills page.</p>
            ) : (
              <ul className="provider-manual-list" aria-label="Skills">
                {approvedSkills.map((skill) => {
                  const added = draft.skills.includes(skill.id);
                  return (
                    <li key={skill.id} className="provider-manual-row">
                      <div style={{ minWidth: 0 }}>
                        <strong className="mono">{skill.id}</strong>
                        <p className="muted-copy" style={{ margin: "0.2rem 0 0" }}>
                          {skill.description}
                        </p>
                      </div>
                      <button
                        type="button"
                        aria-pressed={added}
                        aria-label={`${added ? "Remove" : "Add"} skill ${skill.id}`}
                        className={`btn btn-compact ${added ? "btn-primary" : "btn-secondary"}`}
                        onClick={() => toggle("skills", skill.id)}
                      >
                        {added ? "Added" : "Add"}
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        ) : null}

        {step === 4 ? (
          <div className="form-stack">
            <h2 className="card-heading">4. Memory Configuration</h2>
            {MEMORY_PRESETS.map(([id, title, desc]) => (
              <button
                key={id}
                type="button"
                aria-pressed={preset === id}
                className={`office-desk-card ${preset === id ? "office-desk-card-selected" : ""}`}
                onClick={() => setConfig(applyMemoryPreset(config, id))}
              >
                <span className="row-title">{title}</span>
                <span className="muted-copy">{desc}</span>
              </button>
            ))}
            <AgentSettingsFields group="memory" config={config} advanced={advanced} onChange={setConfig} />
          </div>
        ) : null}

        {step === 5 ? (
          <div className="form-stack">
            <h2 className="card-heading">5. Context Window Budget</h2>
            {contextLimit ? (
              <p className="muted-copy">
                {draft.model} supports {contextLimit.toLocaleString()} tokens.
              </p>
            ) : null}
            <AgentSettingsFields group="context" config={config} advanced={advanced} onChange={setConfig} />
          </div>
        ) : null}

        {step === 6 ? (
          <div className="form-stack">
            <h2 className="card-heading">6. Behavior & Limits</h2>
            {data.profiles.map((p) => (
              <button
                key={p.id}
                type="button"
                aria-pressed={profile?.id === p.id}
                className={`office-desk-card ${profile?.id === p.id ? "office-desk-card-selected" : ""}`}
                onClick={() => {
                  const { loop, planning } = applyProfile(config, p);
                  setConfig({ ...config, loop, planning });
                }}
              >
                <span className="row-title">{p.name}</span>
                <span className="muted-copy">
                  {p.config.loop.max_iterations} iterations, {p.config.loop.max_tool_calls} tool calls,{" "}
                  {p.config.loop.timeout_sec} seconds
                </span>
              </button>
            ))}
            <AgentSettingsFields group="behavior" config={config} advanced={advanced} onChange={setConfig} />
            <FormField
              id="wiz-restart"
              label="Restart Policy"
              hint="What happens when the agent's process stops by itself."
            >
              <select
                id="wiz-restart"
                className="input"
                value={draft.restart_policy ?? ""}
                onChange={(e) =>
                  patch({ restart_policy: (e.target.value || null) as RestartPolicy | null })
                }
              >
                <option value="">Default from Settings</option>
                {Object.entries(RESTART_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </FormField>
          </div>
        ) : null}

        {step >= 4 && step <= 6 ? (
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            aria-expanded={advanced}
            onClick={() => setAdvanced((v) => !v)}
          >
            {advanced ? "Show Fewer Settings" : "Show All Settings"}
          </button>
        ) : null}

        {step === 7 ? (
          <div className="form-stack">
            <h2 className="card-heading">7. Review & Create</h2>
            <dl className="chat-details-grid">
              <div><dt>Name</dt><dd>{draft.name}</dd></div>
              <div><dt>Model</dt><dd className="mono">{draft.model || "Not selected"}</dd></div>
              <div><dt>Tools</dt><dd className="mono">{draft.tools.filter((t) => knownTools.has(t)).join(", ") || "None"}</dd></div>
              <div><dt>Skills</dt><dd className="mono">{draft.skills.filter((s) => !missingSkills.includes(s)).join(", ") || "None"}</dd></div>
              <div><dt>Memory</dt><dd>{MEMORY_PRESETS.find(([id]) => id === preset)?.[1] ?? "Custom"}</dd></div>
              <div><dt>Context</dt><dd className="mono">{config.context.context_window.toLocaleString()} tokens</dd></div>
              <div><dt>Limits</dt><dd>{config.loop.max_iterations} iterations, {config.loop.max_tool_calls} tool calls, {config.loop.timeout_sec} seconds</dd></div>
              <div><dt>Tokens per run / day</dt><dd>{config.loop.max_tokens_per_run || "No limit"} / {config.loop.max_tokens_per_day || "No limit"}</dd></div>
              <div><dt>Asks before tools</dt><dd>{config.loop.ask_before}</dd></div>
              <div><dt>Restart</dt><dd>{draft.restart_policy ? RESTART_LABELS[draft.restart_policy] : "Default from Settings"}</dd></div>
            </dl>
            <div className="action-group">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={submitting}
                onClick={() => void handleFinish(false)}
              >
                Save Without Starting
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={submitting}
                onClick={() => void handleFinish(true)}
              >
                {submitting ? "Creating…" : "Create & Start"}
              </button>
            </div>
          </div>
        ) : null}

        <div className="toolbar-row" style={{ marginTop: "1rem" }}>
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            disabled={step <= 1}
            onClick={() => goTo(step - 1)}
          >
            Previous
          </button>
          {step < STEPS.length ? (
            <button type="button" className="btn btn-primary btn-compact" onClick={() => goTo(step + 1)}>
              Next Step
            </button>
          ) : null}
        </div>
      </div>

      <ConfirmDialog
        open={Boolean(deleteTemplate)}
        title={`Delete template ${deleteTemplate?.blueprint.name ?? ""}?`}
        description="Agents made from it stay as they are."
        confirmLabel="Delete Template"
        destructive
        busy={deleting}
        onCancel={() => setDeleteTemplate(null)}
        onConfirm={() => void handleDeleteTemplate()}
      />
    </div>
  );
}
