import { useCallback, useMemo, useState, type FormEvent } from "react";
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
import type {
  CustomModelEntry,
  ProviderConfig,
  ProviderOptions,
  ProviderType,
} from "../../types/domain";

type FilterTab = "all" | "opencode" | "custom" | "builtin";

const DEFAULT_URLS: Record<ProviderType, string> = {
  openai: "https://api.openai.com/v1",
  gemini: "https://generativelanguage.googleapis.com",
  openrouter: "https://openrouter.ai/api/v1",
  deepseek: "https://api.deepseek.com/v1",
  anthropic: "https://api.anthropic.com",
  nvidia: "https://integrate.api.nvidia.com/v1",
  opencode: "http://127.0.0.1:4096",
  custom: "https://api.example.com/v1",
  llamacpp: "http://127.0.0.1:8081/v1",
};

function isValidProviderUrl(
  url: string,
  type: ProviderType,
  allowLoopbackHttp: boolean,
): boolean {
  try {
    const parsed = new URL(url.trim());
    if (parsed.protocol === "https:") return true;
    const isLoopback =
      parsed.hostname === "127.0.0.1" ||
      parsed.hostname === "::1" ||
      parsed.hostname === "localhost";
    const permitsLoopback =
      type === "llamacpp" || ((type === "opencode" || type === "custom") && allowLoopbackHttp);
    return permitsLoopback && parsed.protocol === "http:" && isLoopback;
  } catch {
    return false;
  }
}

function keyOptionalFor(provider: ProviderConfig): boolean {
  if (provider.providerType === "llamacpp" || provider.providerType === "opencode") return true;
  if (provider.providerType === "custom") return provider.options?.auth_mode === "none";
  return false;
}

export function ProvidersPage() {
  const loader = useCallback(() => providersApi.list(), []);
  const isEmpty = useCallback((list: ProviderConfig[]) => list.length === 0, []);
  const { state, reload, setData } = useAsyncResource(loader, isEmpty);
  const { notify } = useToast();

  const [tab, setTab] = useState<FilterTab>("all");
  const [testingId, setTestingId] = useState<string | null>(null);
  const [keyTarget, setKeyTarget] = useState<ProviderConfig | null>(null);
  const [secretInput, setSecretInput] = useState("");
  const [secretError, setSecretError] = useState("");

  const [modelsTarget, setModelsTarget] = useState<ProviderConfig | null>(null);
  const [modelsList, setModelsList] = useState<BackendModelInfo[]>([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [modelsError, setModelsError] = useState("");

  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [providerType, setProviderType] = useState<ProviderType>("openai");
  const [baseUrl, setBaseUrl] = useState(DEFAULT_URLS.openai);
  const [defaultModel, setDefaultModel] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [protocol, setProtocol] = useState<"openai_compatible" | "anthropic_compatible">(
    "openai_compatible",
  );
  const [authMode, setAuthMode] = useState<"bearer" | "x_api_key" | "basic" | "none">("bearer");
  const [opencodeUser, setOpencodeUser] = useState("opencode");
  const [allowLoopbackHttp, setAllowLoopbackHttp] = useState(false);
  const [manualModels, setManualModels] = useState<CustomModelEntry[]>([]);
  const [newModelId, setNewModelId] = useState("");
  const [newModelName, setNewModelName] = useState("");
  const [customHeadersText, setCustomHeadersText] = useState("");
  const [formErrors, setFormErrors] = useState<Record<string, string>>({});

  const healthyCount = useMemo(() => {
    if (state.status !== "success") return 0;
    return state.data.filter((p) => p.enabled && p.lastTestStatus === "ok").length;
  }, [state]);

  const filteredProviders = useMemo(() => {
    if (state.status !== "success") return [];
    if (tab === "opencode") return state.data.filter((p) => p.providerType === "opencode");
    if (tab === "custom") return state.data.filter((p) => p.providerType === "custom");
    if (tab === "builtin") {
      return state.data.filter((p) => p.providerType !== "opencode" && p.providerType !== "custom");
    }
    return state.data;
  }, [state, tab]);

  const openAddModal = (presetType: ProviderType = "openai") => {
    setEditingId(null);
    setName(presetType === "opencode" ? "OpenCode Server" : "");
    setProviderType(presetType);
    setBaseUrl(DEFAULT_URLS[presetType]);
    setDefaultModel("");
    setEnabled(true);
    setProtocol("openai_compatible");
    setAuthMode(presetType === "opencode" ? "basic" : "bearer");
    setOpencodeUser("opencode");
    setAllowLoopbackHttp(presetType === "opencode");
    setManualModels([]);
    setNewModelId("");
    setNewModelName("");
    setCustomHeadersText("");
    setFormErrors({});
    setFormOpen(true);
  };

  const openEditModal = (p: ProviderConfig) => {
    setEditingId(p.id);
    setName(p.name);
    setProviderType(p.providerType);
    setBaseUrl(p.baseUrl);
    setDefaultModel(p.defaultModel);
    setEnabled(p.enabled);
    setProtocol(p.options?.protocol ?? "openai_compatible");
    setAuthMode(p.options?.auth_mode ?? (p.providerType === "opencode" ? "basic" : "bearer"));
    setOpencodeUser(p.options?.username ?? "opencode");
    setAllowLoopbackHttp(
      Boolean(p.options?.allow_loopback_http ?? p.providerType === "opencode"),
    );
    setManualModels(p.options?.manual_models ?? []);
    setNewModelId("");
    setNewModelName("");
    setCustomHeadersText(
      p.options?.custom_headers ? JSON.stringify(p.options.custom_headers, null, 2) : "",
    );
    setFormErrors({});
    setFormOpen(true);
  };

  const handleTest = async (provider: ProviderConfig, verifyInference = false) => {
    setTestingId(provider.id);
    try {
      const result = await providersApi.test(provider.id, {
        verifyInference,
        model: provider.defaultModel || undefined,
      });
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

  const handleToggleEnabled = async (provider: ProviderConfig) => {
    try {
      const updated = await providersApi.update(provider.id, { enabled: !provider.enabled });
      setData((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      notify(`${updated.name} ${updated.enabled ? "enabled" : "disabled"}.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Update failed.", "error");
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
    if (secretInput.trim().length < 4) {
      setSecretError("Enter at least 4 characters for the key/password.");
      return;
    }
    try {
      const updated = await providersApi.setSecret(keyTarget.id, secretInput);
      setData((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      setSecretInput("");
      setSecretError("");
      setKeyTarget(null);
      notify(`Encrypted credential stored for ${updated.name} (AES-256-GCM).`);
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

  const handleAddManualModel = () => {
    const id = newModelId.trim();
    if (!id) return;
    if (manualModels.some((m) => m.id === id)) return;
    setManualModels((prev) => [
      ...prev,
      { id, name: newModelName.trim() || id, supports_streaming: true, enabled: true },
    ]);
    if (!defaultModel.trim()) setDefaultModel(id);
    setNewModelId("");
    setNewModelName("");
  };

  const handleSaveProvider = async (event: FormEvent) => {
    event.preventDefault();
    const errs: Record<string, string> = {};
    if (name.trim().length < 2) errs.name = "Enter at least 2 characters.";
    if (!isValidProviderUrl(baseUrl, providerType, allowLoopbackHttp)) {
      errs.baseUrl =
        "Use a valid https:// URL (enable loopback http:// only for local OpenCode/custom/llama.cpp).";
    }
    let parsedHeaders: Record<string, string> | undefined;
    if (customHeadersText.trim()) {
      try {
        const raw: unknown = JSON.parse(customHeadersText);
        if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
          errs.customHeaders = "Must be a JSON object of string header pairs.";
        } else {
          parsedHeaders = Object.fromEntries(
            Object.entries(raw as Record<string, unknown>).filter(
              ([, v]) => typeof v === "string",
            ),
          ) as Record<string, string>;
        }
      } catch {
        errs.customHeaders = "Invalid JSON object.";
      }
    }
    setFormErrors(errs);
    if (Object.keys(errs).length > 0) return;

    const options: ProviderOptions = {};
    if (providerType === "custom") options.protocol = protocol;
    if (providerType === "custom" || providerType === "opencode") {
      options.auth_mode = authMode;
      options.allow_loopback_http = allowLoopbackHttp;
      if (providerType === "opencode") options.username = opencodeUser.trim() || "opencode";
      if (parsedHeaders) options.custom_headers = parsedHeaders;
      if (manualModels.length > 0) options.manual_models = manualModels;
    }

    try {
      if (editingId) {
        const updated = await providersApi.update(editingId, {
          name: name.trim(),
          baseUrl: baseUrl.trim(),
          defaultModel: defaultModel.trim(),
          enabled,
          options,
        });
        setData((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
        notify(`Updated provider "${updated.name}".`);
      } else {
        const created = await providersApi.create({
          name: name.trim(),
          providerType,
          baseUrl: baseUrl.trim(),
          defaultModel: defaultModel.trim(),
          enabled,
          options,
        });
        setData(state.status === "success" ? [...state.data, created] : [created]);
        notify(`Added provider "${created.name}".`);
      }
      setFormOpen(false);
    } catch (error) {
      setFormErrors({ form: error instanceof Error ? error.message : "Could not save provider." });
    }
  };

  return (
    <div className="page-stack">
      <div className="toolbar-row">
        <div className="action-group">
          <div className="provider-tabs" role="tablist" aria-label="Filter providers">
            {(
              [
                ["all", "All"],
                ["builtin", "Built-in"],
                ["opencode", "OpenCode"],
                ["custom", "Custom"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={tab === id}
                className={`provider-tab ${tab === id ? "provider-tab-active" : ""}`}
                onClick={() => setTab(id)}
              >
                {label}
              </button>
            ))}
          </div>
          {state.status === "success" && state.data.length > 0 ? (
            <span className="badge badge-muted" aria-live="polite">
              {healthyCount} healthy · {state.data.length} total
            </span>
          ) : null}
        </div>
        <div className="action-group">
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={() => openAddModal("opencode")}
          >
            OpenCode
          </button>
          <button type="button" className="btn btn-primary" onClick={() => openAddModal("openai")}>
            <PlusIcon />
            <span>Add Provider</span>
          </button>
        </div>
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
            description="Add Gemini, OpenAI, Anthropic, OpenCode, or a Custom OpenAI/Anthropic-compatible provider."
            actionLabel="Add Provider"
            onAction={() => openAddModal("openai")}
          />
        </div>
      ) : null}

      {state.status === "success" && filteredProviders.length === 0 ? (
        <div className="grouped-card">
          <EmptyState
            title={`No ${tab} providers yet`}
            description={
              tab === "opencode"
                ? "Connect a local or remote OpenCode server (`opencode serve`) over HTTP(S)."
                : "Register a custom OpenAI-compatible or Anthropic-compatible inference endpoint."
            }
            actionLabel={tab === "opencode" ? "Configure OpenCode" : "Add Custom Provider"}
            onAction={() => openAddModal(tab === "opencode" ? "opencode" : "custom")}
          />
        </div>
      ) : null}

      {state.status === "success" && filteredProviders.length > 0 ? (
        <div className="grouped-card">
          <ul className="grouped-list">
            {filteredProviders.map((provider) => {
              const badgeTone = provider.planned
                ? "muted"
                : !provider.enabled
                  ? "muted"
                  : provider.lastTestStatus === "ok"
                    ? "ok"
                    : provider.lastTestStatus === "error"
                      ? "error"
                      : provider.hasSecret || keyOptionalFor(provider)
                        ? "warning"
                        : "muted";
              const badgeLabel = provider.planned
                ? "Planned (M10)"
                : !provider.enabled
                  ? "Disabled"
                  : provider.lastTestStatus === "ok"
                    ? provider.lastTestLatencyMs !== null
                      ? `Healthy (${provider.lastTestLatencyMs} ms)`
                      : "Healthy"
                    : provider.lastTestStatus === "error"
                      ? "Probe Error"
                      : provider.hasSecret
                        ? "Key Stored"
                        : keyOptionalFor(provider)
                          ? "Untested"
                          : "No Key";

              const manualCount = provider.options?.manual_models?.length ?? 0;

              return (
                <li key={provider.id} className="agent-row">
                  <div className="agent-row-info">
                    <div className="agent-row-title-line">
                      <span className="row-title">{provider.name}</span>
                      <StatusBadge label={badgeLabel} tone={badgeTone} />
                    </div>
                    <div className="agent-row-meta">
                      <span className="mono">
                        {provider.providerType}
                        {provider.providerType === "custom" && provider.options?.protocol
                          ? ` (${provider.options.protocol})`
                          : ""}
                      </span>
                      <span>·</span>
                      <span className="mono">{provider.baseUrl}</span>
                    </div>
                    <div className="agent-row-meta">
                      <span>Default: {provider.defaultModel || "—"}</span>
                      {manualCount > 0 ? (
                        <>
                          <span>·</span>
                          <span>{manualCount} manual model{manualCount === 1 ? "" : "s"}</span>
                        </>
                      ) : null}
                      <span>·</span>
                      <span>
                        Hint: {provider.hasSecret ? provider.maskedHint : keyOptionalFor(provider) ? "Optional" : "Not configured"}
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
                          onClick={() => handleTest(provider, false)}
                        >
                          <RefreshIcon />
                          <span>{testingId === provider.id ? "Testing…" : "Test"}</span>
                        </button>
                        {provider.defaultModel ? (
                          <button
                            type="button"
                            className="btn btn-secondary btn-compact"
                            disabled={testingId === provider.id || !provider.enabled}
                            onClick={() => handleTest(provider, true)}
                          >
                            Verify Inference
                          </button>
                        ) : null}
                        <button
                          type="button"
                          className="btn btn-secondary btn-compact"
                          disabled={!provider.hasSecret && !keyOptionalFor(provider)}
                          onClick={() => handleOpenModels(provider)}
                        >
                          Models
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary btn-compact"
                          onClick={() => openEditModal(provider)}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary btn-compact"
                          onClick={() => handleToggleEnabled(provider)}
                        >
                          {provider.enabled ? "Disable" : "Enable"}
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
        title={`Models — ${modelsTarget?.name ?? ""}`}
        description="Merges manually registered models with live discovery from the provider adapter."
        onClose={() => setModelsTarget(null)}
      >
        {modelsLoading ? (
          <LoadingState label="Fetching models…" />
        ) : modelsError ? (
          <ErrorState title="Model discovery failed" message={modelsError} />
        ) : modelsList.length === 0 ? (
          <p className="text-muted-sm">
            No models returned. For custom or OpenCode endpoints, register models manually via Edit.
          </p>
        ) : (
          <div className="grouped-card">
            <ul className="grouped-list">
              {modelsList.slice(0, 60).map((m) => (
                <li key={m.id} className="grouped-row grouped-row-inline">
                  <div className="row-main">
                    <span className="row-title mono">{m.id}</span>
                    <span className="row-sub">
                      {m.name}
                      {m.source === "manual" ? " · manual" : ""}
                    </span>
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
        title={`Configure Credential — ${keyTarget?.name ?? ""}`}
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
          <FormField
            id="provider-secret-input"
            label={
              keyTarget?.providerType === "opencode"
                ? "OpenCode Server Password / Token (write-only)"
                : "API Key (write-only)"
            }
            error={secretError}
          >
            <input
              id="provider-secret-input"
              type="password"
              autoComplete="new-password"
              className="input mono"
              value={secretInput}
              onChange={(e) => setSecretInput(e.target.value)}
              placeholder="Paste credential…"
            />
          </FormField>
        </form>
      </Modal>

      <Modal
        open={formOpen}
        title={editingId ? "Edit Provider Adapter" : "Add Provider Adapter"}
        description="Base URLs are validated against SSRF policies. Loopback HTTP requires explicit opt-in."
        onClose={() => setFormOpen(false)}
        footer={
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setFormOpen(false)}>
              Cancel
            </button>
            <button type="submit" form="add-provider-form" className="btn btn-primary">
              {editingId ? "Save Changes" : "Add Provider"}
            </button>
          </>
        }
      >
        <form id="add-provider-form" className="form-stack" onSubmit={handleSaveProvider} noValidate>
          {formErrors.form ? <p className="field-error">{formErrors.form}</p> : null}
          <FormField id="prov-name" label="Display Name" error={formErrors.name}>
            <input
              id="prov-name"
              type="text"
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., Local OpenCode / My Ollama / Anthropic"
            />
          </FormField>

          {!editingId ? (
            <FormField id="prov-type" label="Adapter Type">
              <select
                id="prov-type"
                className="input"
                value={providerType}
                onChange={(e) => {
                  const next = e.target.value as ProviderType;
                  setProviderType(next);
                  setBaseUrl(DEFAULT_URLS[next]);
                  setAllowLoopbackHttp(next === "opencode");
                  setAuthMode(next === "opencode" ? "basic" : "bearer");
                }}
              >
                <option value="openai">OpenAI</option>
                <option value="gemini">Google Gemini</option>
                <option value="anthropic">Anthropic</option>
                <option value="nvidia">NVIDIA</option>
                <option value="openrouter">OpenRouter</option>
                <option value="deepseek">DeepSeek</option>
                <option value="opencode">OpenCode Server (`opencode serve`)</option>
                <option value="custom">Custom Provider (OpenAI / Anthropic-compatible)</option>
                <option value="llamacpp">Local llama.cpp (Planned)</option>
              </select>
            </FormField>
          ) : null}

          {providerType === "custom" ? (
            <FormField id="prov-protocol" label="API Protocol">
              <select
                id="prov-protocol"
                className="input"
                value={protocol}
                onChange={(e) =>
                  setProtocol(e.target.value as "openai_compatible" | "anthropic_compatible")
                }
              >
                <option value="openai_compatible">OpenAI-compatible (/chat/completions)</option>
                <option value="anthropic_compatible">Anthropic-compatible (/v1/messages)</option>
              </select>
            </FormField>
          ) : null}

          <FormField id="prov-url" label="Base URL" error={formErrors.baseUrl}>
            <input
              id="prov-url"
              type="url"
              className="input mono"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
            />
          </FormField>

          {providerType === "opencode" || providerType === "custom" ? (
            <>
              <FormField id="prov-auth-mode" label="Authentication Mode">
                <select
                  id="prov-auth-mode"
                  className="input"
                  value={authMode}
                  onChange={(e) =>
                    setAuthMode(e.target.value as "bearer" | "x_api_key" | "basic" | "none")
                  }
                >
                  {providerType === "opencode" ? <option value="basic">HTTP Basic (OPENCODE_SERVER_PASSWORD)</option> : null}
                  <option value="bearer">Bearer Token</option>
                  {providerType === "custom" ? <option value="x_api_key">x-api-key Header</option> : null}
                  <option value="none">None (local/unauthenticated only)</option>
                </select>
              </FormField>
              {providerType === "opencode" && authMode === "basic" ? (
                <FormField id="prov-oc-user" label="Basic Auth Username">
                  <input
                    id="prov-oc-user"
                    type="text"
                    className="input mono"
                    value={opencodeUser}
                    onChange={(e) => setOpencodeUser(e.target.value)}
                  />
                </FormField>
              ) : null}
              <Switch
                checked={allowLoopbackHttp}
                label="Allow loopback http:// (127.0.0.1 / ::1 / localhost)"
                description="Explicit opt-in for local OpenCode, Ollama, LM Studio, or vLLM."
                onChange={setAllowLoopbackHttp}
              />
            </>
          ) : null}

          <FormField id="prov-model" label="Default Model">
            <input
              id="prov-model"
              type="text"
              className="input mono"
              value={defaultModel}
              onChange={(e) => setDefaultModel(e.target.value)}
              placeholder={
                providerType === "opencode" ? "e.g., anthropic/claude-sonnet-4" : "Optional default model ID"
              }
            />
          </FormField>

          {providerType === "opencode" || providerType === "custom" ? (
            <div className="form-stack">
              <span className="field-label">Manual Models (optional)</span>
              {manualModels.length > 0 ? (
                <ul className="provider-manual-list">
                  {manualModels.map((m) => (
                    <li key={m.id} className="provider-manual-row">
                      <span className="mono">{m.id}</span>
                      <button
                        type="button"
                        className="chat-micro-btn"
                        onClick={() =>
                          setManualModels((prev) => prev.filter((item) => item.id !== m.id))
                        }
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}
              <div className="provider-manual-add">
                <input
                  type="text"
                  className="input mono"
                  placeholder="Model ID"
                  value={newModelId}
                  onChange={(e) => setNewModelId(e.target.value)}
                />
                <input
                  type="text"
                  className="input"
                  placeholder="Display name"
                  value={newModelName}
                  onChange={(e) => setNewModelName(e.target.value)}
                />
                <button
                  type="button"
                  className="btn btn-secondary btn-compact"
                  onClick={handleAddManualModel}
                >
                  Add
                </button>
              </div>
              <FormField
                id="prov-custom-headers"
                label="Custom Non-Secret Headers (JSON object)"
                error={formErrors.customHeaders}
              >
                <textarea
                  id="prov-custom-headers"
                  rows={2}
                  className="input mono"
                  value={customHeadersText}
                  onChange={(e) => setCustomHeadersText(e.target.value)}
                  placeholder='{"X-Client": "termux-ai-os"}'
                />
              </FormField>
            </div>
          ) : null}

          <Switch checked={enabled} label="Enabled" onChange={setEnabled} />
        </form>
      </Modal>
    </div>
  );
}
