import { useCallback, useState, type FormEvent } from "react";
import { providersApi, type BackendModelInfo } from "../../api/modules/controlPlane";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { FormField } from "../../components/ui/FormField";
import { KeyIcon, PlusIcon, RefreshIcon, TrashIcon } from "../../components/ui/Icons";
import { Modal } from "../../components/ui/Modal";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Switch } from "../../components/ui/Switch";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import type { ProviderConfig, ProviderType } from "../../types/domain";

const DEFAULT_URLS: Record<ProviderType, string> = {
  openai: "https://api.openai.com/v1",
  gemini: "https://generativelanguage.googleapis.com",
  openrouter: "https://openrouter.ai/api/v1",
  deepseek: "https://api.deepseek.com/v1",
  llamacpp: "http://127.0.0.1:8081/v1",
};

function isValidProviderUrl(url: string, type: ProviderType): boolean {
  try {
    const parsed = new URL(url.trim());
    if (parsed.protocol === "https:") return true;
    return (
      type === "llamacpp" &&
      parsed.protocol === "http:" &&
      (parsed.hostname === "127.0.0.1" || parsed.hostname === "::1")
    );
  } catch {
    return false;
  }
}

export function ProvidersPage() {
  const loader = useCallback(() => providersApi.list(), []);
  const isEmpty = useCallback((list: ProviderConfig[]) => list.length === 0, []);
  const { state, reload, setData } = useAsyncResource(loader, isEmpty);
  const { notify } = useToast();

  const [testingId, setTestingId] = useState<string | null>(null);
  const [keyTarget, setKeyTarget] = useState<ProviderConfig | null>(null);
  const [secretInput, setSecretInput] = useState("");
  const [secretError, setSecretError] = useState("");

  const [modelsTarget, setModelsTarget] = useState<ProviderConfig | null>(null);
  const [modelsList, setModelsList] = useState<BackendModelInfo[]>([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [modelsError, setModelsError] = useState("");

  const [addOpen, setAddOpen] = useState(false);
  const [name, setName] = useState("");
  const [providerType, setProviderType] = useState<ProviderType>("openai");
  const [baseUrl, setBaseUrl] = useState(DEFAULT_URLS.openai);
  const [defaultModel, setDefaultModel] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [formErrors, setFormErrors] = useState<Record<string, string>>({});

  const handleTest = async (provider: ProviderConfig) => {
    setTestingId(provider.id);
    try {
      const result = await providersApi.test(provider.id);
      setData((prev) =>
        prev.map((p) =>
          p.id === provider.id
            ? {
                ...p,
                lastTestStatus: result.status,
                lastTestLatencyMs: result.latency_ms,
                lastTestError: result.status === "ok" ? null : result.message,
              }
            : p,
        ),
      );
      notify(
        result.status === "ok"
          ? `${provider.name}: ${result.message} (${result.latency_ms} ms)`
          : `${provider.name}: ${result.message}`,
        result.status === "ok" ? "success" : "error",
      );
    } catch (error) {
      notify(error instanceof Error ? error.message : "Probe failed.", "error");
    } finally {
      setTestingId(null);
    }
  };

  const handleOpenModels = async (provider: ProviderConfig) => {
    setModelsTarget(provider);
    setModelsList([]);
    setModelsError("");
    setModelsLoading(true);
    try {
      const list = await providersApi.listModels(provider.id);
      setModelsList(list);
    } catch (error) {
      setModelsError(error instanceof Error ? error.message : "Could not discover models.");
    } finally {
      setModelsLoading(false);
    }
  };

  const handleSaveKey = async (event: FormEvent) => {
    event.preventDefault();
    if (!keyTarget) return;
    if (secretInput.trim().length < 8) {
      setSecretError("Enter at least 8 characters for the key.");
      return;
    }
    try {
      const updated = await providersApi.setSecret(keyTarget.id, secretInput);
      setData((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      setSecretInput("");
      setSecretError("");
      setKeyTarget(null);
      notify(`Encrypted API key stored for ${updated.name} (AES-256-GCM).`);
    } catch (error) {
      setSecretError(error instanceof Error ? error.message : "Failed to save key.");
    }
  };

  const handleDeleteKey = async (provider: ProviderConfig) => {
    try {
      await providersApi.deleteSecret(provider.id);
      setData((prev) =>
        prev.map((p) =>
          p.id === provider.id
            ? { ...p, hasSecret: false, maskedHint: null, lastTestStatus: "untested" }
            : p,
        ),
      );
      notify(`Deleted encrypted secret for ${provider.name}.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Delete failed.", "error");
    }
  };

  const handleDeleteProvider = async (provider: ProviderConfig) => {
    try {
      await providersApi.remove(provider.id);
      setData((prev) => prev.filter((p) => p.id !== provider.id));
      notify(`Deleted provider ${provider.name}.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Delete failed.", "error");
    }
  };

  const handleAddProvider = async (event: FormEvent) => {
    event.preventDefault();
    const errs: Record<string, string> = {};
    if (name.trim().length < 2) errs.name = "Enter at least 2 characters.";
    if (!isValidProviderUrl(baseUrl, providerType)) {
      errs.baseUrl = "Use a valid https:// URL (loopback http:// allowed for llama.cpp only).";
    }
    setFormErrors(errs);
    if (Object.keys(errs).length > 0) return;

    try {
      const created = await providersApi.create({
        name: name.trim(),
        providerType,
        baseUrl: baseUrl.trim(),
        defaultModel: defaultModel.trim(),
        enabled,
      });
      setData((prev) => [...prev, created]);
      setAddOpen(false);
      setName("");
      setDefaultModel("");
      setBaseUrl(DEFAULT_URLS.openai);
      notify(`Added provider "${created.name}".`);
    } catch (error) {
      setFormErrors({ form: error instanceof Error ? error.message : "Could not save provider." });
    }
  };

  return (
    <div className="page-stack">
      <div className="toolbar-row">
        <p className="text-muted-sm">
          Secrets are encrypted with AES-256-GCM on the FastAPI backend and never returned by APIs.
        </p>
        <button type="button" className="btn btn-primary" onClick={() => setAddOpen(true)}>
          <PlusIcon />
          <span>Add Provider</span>
        </button>
      </div>

      {state.status === "loading" ? (
        <div className="grouped-card">
          <LoadingState label="Loading providers from SQLite…" />
        </div>
      ) : null}

      {state.status === "error" ? (
        <div className="grouped-card">
          <ErrorState message={state.message} onRetry={reload} />
        </div>
      ) : null}

      {state.status === "empty" ? (
        <div className="grouped-card">
          <EmptyState
            title="No providers configured"
            description="Add an OpenAI, Gemini, OpenRouter, or DeepSeek provider adapter."
            actionLabel="Add Provider"
            onAction={() => setAddOpen(true)}
          />
        </div>
      ) : null}

      {state.status === "success" ? (
        <div className="grouped-card">
          <ul className="grouped-list">
            {state.data.map((provider) => {
              const badgeTone = provider.planned
                ? "muted"
                : provider.lastTestStatus === "ok"
                  ? "ok"
                  : provider.lastTestStatus === "error"
                    ? "error"
                    : provider.hasSecret
                      ? "warning"
                      : "muted";
              const badgeLabel = provider.planned
                ? "Planned (M10)"
                : provider.lastTestStatus === "ok"
                  ? provider.lastTestLatencyMs !== null
                    ? `Healthy (${provider.lastTestLatencyMs} ms)`
                    : "Healthy"
                  : provider.lastTestStatus === "error"
                    ? "Probe Error"
                    : provider.hasSecret
                      ? "Key Stored"
                      : "No Key";

              return (
                <li key={provider.id} className="agent-row">
                  <div className="agent-row-info">
                    <div className="agent-row-title-line">
                      <span className="row-title">{provider.name}</span>
                      <StatusBadge label={badgeLabel} tone={badgeTone} />
                    </div>
                    <div className="agent-row-meta">
                      <span className="mono">{provider.providerType}</span>
                      <span>·</span>
                      <span className="mono">{provider.baseUrl}</span>
                    </div>
                    <div className="agent-row-meta">
                      <span>Default: {provider.defaultModel || "—"}</span>
                      <span>·</span>
                      <span>
                        Hint: {provider.hasSecret ? provider.maskedHint : "Not configured"}
                      </span>
                    </div>
                    {provider.lastTestError ? (
                      <p className="field-error">{provider.lastTestError}</p>
                    ) : null}
                  </div>

                  <div className="action-group">
                    {!provider.planned ? (
                      <>
                        <button
                          type="button"
                          className="btn btn-secondary btn-compact"
                          disabled={testingId === provider.id}
                          onClick={() => handleTest(provider)}
                        >
                          <RefreshIcon />
                          <span>{testingId === provider.id ? "Testing…" : "Test"}</span>
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary btn-compact"
                          disabled={!provider.hasSecret}
                          onClick={() => handleOpenModels(provider)}
                        >
                          Models
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary btn-compact"
                          onClick={() => {
                            setKeyTarget(provider);
                            setSecretInput("");
                            setSecretError("");
                          }}
                        >
                          <KeyIcon />
                          <span>{provider.hasSecret ? "Rotate Key" : "Set Key"}</span>
                        </button>
                        {provider.hasSecret ? (
                          <button
                            type="button"
                            className="btn btn-secondary btn-compact"
                            onClick={() => handleDeleteKey(provider)}
                          >
                            Remove Key
                          </button>
                        ) : null}
                      </>
                    ) : null}
                    <button
                      type="button"
                      className="icon-btn"
                      aria-label={`Delete provider ${provider.name}`}
                      onClick={() => handleDeleteProvider(provider)}
                    >
                      <TrashIcon />
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}

      <Modal
        open={Boolean(modelsTarget)}
        title={`Discovered Models — ${modelsTarget?.name ?? ""}`}
        description="Queried dynamically through the backend provider adapter."
        onClose={() => setModelsTarget(null)}
      >
        {modelsLoading ? (
          <LoadingState label="Fetching models…" />
        ) : modelsError ? (
          <ErrorState title="Model discovery failed" message={modelsError} />
        ) : modelsList.length === 0 ? (
          <p className="text-muted-sm">No models returned by this provider.</p>
        ) : (
          <div className="grouped-card">
            <ul className="grouped-list">
              {modelsList.slice(0, 50).map((m) => (
                <li key={m.id} className="grouped-row grouped-row-inline">
                  <div className="row-main">
                    <span className="row-title mono">{m.id}</span>
                    <span className="row-sub">{m.name}</span>
                  </div>
                  {m.context_window ? (
                    <span className="mono text-muted-sm">
                      {m.context_window.toLocaleString()} ctx
                    </span>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        )}
      </Modal>

      <Modal
        open={Boolean(keyTarget)}
        title={`Configure Key — ${keyTarget?.name ?? ""}`}
        description="Write-only input. Encrypted at rest with AES-256-GCM inside SQLite provider_secrets."
        onClose={() => setKeyTarget(null)}
        footer={
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setKeyTarget(null)}>
              Cancel
            </button>
            <button type="submit" form="provider-key-form" className="btn btn-primary">
              Save Key
            </button>
          </>
        }
      >
        <form id="provider-key-form" onSubmit={handleSaveKey} noValidate>
          <FormField id="provider-secret-input" label="API Key (write-only)" error={secretError}>
            <input
              id="provider-secret-input"
              type="password"
              autoComplete="new-password"
              className="input mono"
              value={secretInput}
              onChange={(e) => setSecretInput(e.target.value)}
              placeholder="Paste key…"
            />
          </FormField>
        </form>
      </Modal>

      <Modal
        open={addOpen}
        title="Add Provider Adapter"
        description="Base URLs are validated against SSRF policies by the backend."
        onClose={() => setAddOpen(false)}
        footer={
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setAddOpen(false)}>
              Cancel
            </button>
            <button type="submit" form="add-provider-form" className="btn btn-primary">
              Add Provider
            </button>
          </>
        }
      >
        <form id="add-provider-form" className="form-stack" onSubmit={handleAddProvider} noValidate>
          {formErrors.form ? <p className="field-error">{formErrors.form}</p> : null}
          <FormField id="prov-name" label="Display Name" error={formErrors.name}>
            <input
              id="prov-name"
              type="text"
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., Primary OpenAI"
            />
          </FormField>
          <FormField id="prov-type" label="Adapter Type">
            <select
              id="prov-type"
              className="input"
              value={providerType}
              onChange={(e) => {
                const next = e.target.value as ProviderType;
                setProviderType(next);
                setBaseUrl(DEFAULT_URLS[next]);
              }}
            >
              <option value="openai">OpenAI</option>
              <option value="gemini">Google Gemini</option>
              <option value="openrouter">OpenRouter</option>
              <option value="deepseek">DeepSeek</option>
              <option value="llamacpp">Local llama.cpp (Planned)</option>
            </select>
          </FormField>
          <FormField id="prov-url" label="Base URL" error={formErrors.baseUrl}>
            <input
              id="prov-url"
              type="url"
              className="input mono"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
            />
          </FormField>
          <FormField id="prov-model" label="Default Model">
            <input
              id="prov-model"
              type="text"
              className="input mono"
              value={defaultModel}
              onChange={(e) => setDefaultModel(e.target.value)}
              placeholder="Optional default model ID"
            />
          </FormField>
          <Switch checked={enabled} label="Enabled" onChange={setEnabled} />
        </form>
      </Modal>
    </div>
  );
}
