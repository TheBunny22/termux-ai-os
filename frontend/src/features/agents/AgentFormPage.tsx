import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { FormField } from "../../components/ui/FormField";
import { ChevronLeftIcon } from "../../components/ui/Icons";
import { PreviewBanner } from "../../components/ui/PreviewBanner";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { mockApi } from "../../mocks/mockApi";
import type { AgentInput, RestartPolicy } from "../../types/domain";

interface AgentFormPageProps {
  agentId?: string;
  onNavigate: (path: string) => void;
}

const SLUG_REGEX = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

function toSlug(value: string): string {
  return value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export function AgentFormPage({ agentId, onNavigate }: AgentFormPageProps) {
  const isEdit = Boolean(agentId);
  const { notify } = useToast();

  const loadDeps = useCallback(async () => {
    const [providers, existing] = await Promise.all([
      mockApi.listProviders(),
      agentId ? mockApi.getAgent(agentId) : Promise.resolve(null),
    ]);
    return { providers, existing };
  }, [agentId]);

  const { state, reload } = useAsyncResource(loadDeps);

  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(isEdit);
  const [description, setDescription] = useState("");
  const [providerId, setProviderId] = useState<string>("");
  const [model, setModel] = useState("gpt-4o-mini");
  const [systemPrompt, setSystemPrompt] = useState(
    "You are a concise, helpful assistant operating inside your assigned workspace.",
  );
  const [restartPolicy, setRestartPolicy] = useState<RestartPolicy>("on_failure");
  const [maxRestarts, setMaxRestarts] = useState("5");
  const [heartbeatIntervalSec, setHeartbeatIntervalSec] = useState("10");
  const [maxConcurrentRuns, setMaxConcurrentRuns] = useState("1");
  const [temperature, setTemperature] = useState("0.2");
  const [maxTokens, setMaxTokens] = useState("1024");
  const [maxToolSteps, setMaxToolSteps] = useState("6");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [submitting, setSubmitting] = useState(false);
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    if (state.status !== "success" || hydrated) return;
    const { existing, providers } = state.data;
    if (existing) {
      setName(existing.name);
      setSlug(existing.slug);
      setDescription(existing.description);
      setProviderId(existing.providerId ?? "");
      setModel(existing.model);
      setSystemPrompt(existing.systemPrompt);
      setRestartPolicy(existing.restartPolicy);
      setMaxRestarts(String(existing.maxRestarts));
      setHeartbeatIntervalSec(String(existing.heartbeatIntervalSec));
      setMaxConcurrentRuns(String(existing.maxConcurrentRuns));
      setTemperature(String(existing.parameters.temperature));
      setMaxTokens(String(existing.parameters.maxTokens));
      setMaxToolSteps(String(existing.parameters.maxToolSteps));
    } else if (providers[0]) {
      setProviderId(providers[0].id);
      setModel(providers[0].defaultModel || "gpt-4o-mini");
    }
    setHydrated(true);
  }, [state, hydrated]);

  const validate = (): AgentInput | null => {
    const nextErrors: Record<string, string> = {};
    if (name.trim().length < 2) nextErrors.name = "Enter at least 2 characters.";
    if (!SLUG_REGEX.test(slug.trim())) {
      nextErrors.slug = "Use lowercase letters, numbers, and hyphens only.";
    }
    if (model.trim().length === 0) nextErrors.model = "Model identifier is required.";

    const parsedRestarts = Number(maxRestarts);
    if (!Number.isInteger(parsedRestarts) || parsedRestarts < 0 || parsedRestarts > 50) {
      nextErrors.maxRestarts = "Must be an integer between 0 and 50.";
    }

    const parsedHeartbeat = Number(heartbeatIntervalSec);
    if (!Number.isInteger(parsedHeartbeat) || parsedHeartbeat < 2 || parsedHeartbeat > 120) {
      nextErrors.heartbeatIntervalSec = "Must be between 2 and 120 seconds.";
    }

    const parsedConcurrent = Number(maxConcurrentRuns);
    if (!Number.isInteger(parsedConcurrent) || parsedConcurrent < 1 || parsedConcurrent > 10) {
      nextErrors.maxConcurrentRuns = "Must be between 1 and 10.";
    }

    const parsedTemp = Number(temperature);
    if (Number.isNaN(parsedTemp) || parsedTemp < 0 || parsedTemp > 2) {
      nextErrors.temperature = "Must be between 0.0 and 2.0.";
    }

    const parsedTokens = Number(maxTokens);
    if (!Number.isInteger(parsedTokens) || parsedTokens < 64 || parsedTokens > 128000) {
      nextErrors.maxTokens = "Must be between 64 and 128000.";
    }

    const parsedSteps = Number(maxToolSteps);
    if (!Number.isInteger(parsedSteps) || parsedSteps < 1 || parsedSteps > 25) {
      nextErrors.maxToolSteps = "Must be between 1 and 25.";
    }

    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return null;

    return {
      name: name.trim(),
      slug: slug.trim(),
      description: description.trim(),
      providerId: providerId || null,
      model: model.trim(),
      systemPrompt: systemPrompt.trim(),
      restartPolicy,
      maxRestarts: parsedRestarts,
      heartbeatIntervalSec: parsedHeartbeat,
      maxConcurrentRuns: parsedConcurrent,
      parameters: {
        temperature: parsedTemp,
        maxTokens: parsedTokens,
        maxToolSteps: parsedSteps,
      },
    };
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const payload = validate();
    if (!payload) return;

    setSubmitting(true);
    try {
      const saved = agentId
        ? await mockApi.updateAgent(agentId, payload)
        : await mockApi.createAgent(payload);
      notify(isEdit ? "Agent updated (preview)." : "Agent created (preview).");
      onNavigate(`/agents/${saved.id}`);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not save agent.";
      setErrors({ form: message });
      notify(message, "error");
    } finally {
      setSubmitting(false);
    }
  };

  if (state.status === "loading") {
    return (
      <div className="grouped-card">
        <LoadingState label={isEdit ? "Loading agent configuration…" : "Preparing form…"} />
      </div>
    );
  }

  if (state.status === "error" || state.status === "empty") {
    return (
      <div className="grouped-card">
        <ErrorState
          message={state.status === "error" ? state.message : "Unable to load form data."}
          onRetry={reload}
        />
      </div>
    );
  }

  const availableProviders = state.data.providers.filter((p) => !p.planned);

  return (
    <form className="page-stack" onSubmit={handleSubmit} noValidate>
      <PreviewBanner />

      <div className="toolbar-row">
        <button
          type="button"
          className="btn btn-secondary btn-compact"
          onClick={() => onNavigate(agentId ? `/agents/${agentId}` : "/agents")}
        >
          <ChevronLeftIcon />
          <span>Cancel</span>
        </button>
      </div>

      {errors.form ? (
        <div className="grouped-card">
          <div className="state-card state-error" role="alert">
            <h3>Could not save agent</h3>
            <p>{errors.form}</p>
          </div>
        </div>
      ) : null}

      <section className="section-block">
        <div className="section-header">
          <h2>Identity</h2>
        </div>
        <div className="grouped-card form-card">
          <FormField id="agent-name" label="Agent Name" error={errors.name}>
            <input
              id="agent-name"
              type="text"
              className="input"
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                if (!slugTouched) setSlug(toSlug(e.target.value));
              }}
              placeholder="e.g., Research Assistant"
            />
          </FormField>

          <FormField
            id="agent-slug"
            label="Slug"
            hint="Unique URL-safe identifier (lowercase, numbers, hyphens)."
            error={errors.slug}
          >
            <input
              id="agent-slug"
              type="text"
              className="input mono"
              value={slug}
              onChange={(e) => {
                setSlugTouched(true);
                setSlug(e.target.value);
              }}
              placeholder="research-assistant"
            />
          </FormField>

          <FormField id="agent-desc" label="Description">
            <input
              id="agent-desc"
              type="text"
              className="input"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="What does this agent handle?"
            />
          </FormField>
        </div>
      </section>

      <section className="section-block">
        <div className="section-header">
          <h2>Model & Instructions</h2>
        </div>
        <div className="grouped-card form-card">
          <div className="form-grid-2">
            <FormField id="agent-provider" label="Provider Adapter">
              <select
                id="agent-provider"
                className="input"
                value={providerId}
                onChange={(e) => {
                  const id = e.target.value;
                  setProviderId(id);
                  const found = availableProviders.find((p) => p.id === id);
                  if (found?.defaultModel) setModel(found.defaultModel);
                }}
              >
                {availableProviders.map((provider) => (
                  <option key={provider.id} value={provider.id}>
                    {provider.name} ({provider.providerType})
                  </option>
                ))}
              </select>
            </FormField>

            <FormField id="agent-model" label="Model" error={errors.model}>
              <input
                id="agent-model"
                type="text"
                className="input mono"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder="gpt-4o-mini"
              />
            </FormField>
          </div>

          <FormField id="agent-prompt" label="System Prompt">
            <textarea
              id="agent-prompt"
              className="input textarea"
              rows={4}
              value={systemPrompt}
              onChange={(e) => setSystemPrompt(e.target.value)}
            />
          </FormField>

          <div className="form-grid-3">
            <FormField id="agent-temp" label="Temperature" error={errors.temperature}>
              <input
                id="agent-temp"
                type="number"
                step="0.1"
                min="0"
                max="2"
                className="input"
                value={temperature}
                onChange={(e) => setTemperature(e.target.value)}
              />
            </FormField>
            <FormField id="agent-tokens" label="Max Tokens" error={errors.maxTokens}>
              <input
                id="agent-tokens"
                type="number"
                className="input"
                value={maxTokens}
                onChange={(e) => setMaxTokens(e.target.value)}
              />
            </FormField>
            <FormField id="agent-steps" label="Max Tool Steps" error={errors.maxToolSteps}>
              <input
                id="agent-steps"
                type="number"
                className="input"
                value={maxToolSteps}
                onChange={(e) => setMaxToolSteps(e.target.value)}
              />
            </FormField>
          </div>
        </div>
      </section>

      <section className="section-block">
        <div className="section-header">
          <h2>Supervision Policy</h2>
        </div>
        <div className="grouped-card form-card">
          <div className="form-grid-2">
            <FormField id="agent-policy" label="Restart Policy">
              <select
                id="agent-policy"
                className="input"
                value={restartPolicy}
                onChange={(e) => setRestartPolicy(e.target.value as RestartPolicy)}
              >
                <option value="on_failure">On Failure</option>
                <option value="always">Always</option>
                <option value="never">Never</option>
              </select>
            </FormField>
            <FormField id="agent-restarts" label="Max Restarts" error={errors.maxRestarts}>
              <input
                id="agent-restarts"
                type="number"
                className="input"
                value={maxRestarts}
                onChange={(e) => setMaxRestarts(e.target.value)}
              />
            </FormField>
            <FormField
              id="agent-heartbeat"
              label="Heartbeat Interval (sec)"
              error={errors.heartbeatIntervalSec}
            >
              <input
                id="agent-heartbeat"
                type="number"
                className="input"
                value={heartbeatIntervalSec}
                onChange={(e) => setHeartbeatIntervalSec(e.target.value)}
              />
            </FormField>
            <FormField
              id="agent-concurrent"
              label="Max Concurrent Runs"
              error={errors.maxConcurrentRuns}
            >
              <input
                id="agent-concurrent"
                type="number"
                className="input"
                value={maxConcurrentRuns}
                onChange={(e) => setMaxConcurrentRuns(e.target.value)}
              />
            </FormField>
          </div>
        </div>
      </section>

      <div className="form-submit-row">
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => onNavigate(agentId ? `/agents/${agentId}` : "/agents")}
        >
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" disabled={submitting}>
          {submitting ? "Saving…" : isEdit ? "Save Changes" : "Create Agent"}
        </button>
      </div>
    </form>
  );
}
