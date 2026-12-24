import { useEffect, useRef, useState, type FormEvent } from "react";
import { controlApi, type ControlStatus } from "../../api/modules/control";
import { providersApi, type BackendModelInfo } from "../../api/modules/controlPlane";
import { EmptyState } from "../../components/states/EmptyState";
import { FormField } from "../../components/ui/FormField";
import { ModelPicker } from "../../components/ui/ModelPicker";
import type { ProviderConfig } from "../../types/domain";

interface ControlSetupProps {
  status: ControlStatus;
  providers: ProviderConfig[];
  onSaved: (status: ControlStatus) => void;
  onCancel?: () => void;
  onNavigate: (path: string) => void;
}

export function ControlSetup({
  status,
  providers,
  onSaved,
  onCancel,
  onNavigate,
}: ControlSetupProps) {
  const usable = providers.filter((p) => p.enabled);
  const saved = usable.find((p) => p.id === status.agent?.provider_id);
  const [providerId, setProviderId] = useState((saved ?? usable[0])?.id ?? "");
  const [model, setModel] = useState(
    saved ? (status.agent?.model ?? "") : (usable[0]?.defaultModel ?? ""),
  );
  const [models, setModels] = useState<BackendModelInfo[]>([]);
  const [loadingModels, setLoadingModels] = useState(false);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [refreshCount, setRefreshCount] = useState(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!providerId) return;
    let current = true;
    setLoadingModels(true);
    setModelsError(null);
    providersApi
      .listModels(providerId)
      .then((list) => {
        if (current) setModels(list);
      })
      .catch((err: unknown) => {
        if (!current) return;
        setModels([]);
        setModelsError(err instanceof Error ? err.message : "Could not load models.");
      })
      .finally(() => {
        if (current) setLoadingModels(false);
      });
    return () => {
      current = false;
    };
  }, [providerId, refreshCount]);

  if (usable.length === 0) {
    return (
      <div className="grouped-card">
        <EmptyState
          title="Add a provider first"
          description="The Control Center needs an AI provider that is turned on."
          actionLabel="Open Providers"
          onAction={() => onNavigate("/providers")}
        />
      </div>
    );
  }

  const save = async (enabled: boolean) => {
    if (enabled && !model.trim()) {
      setError("Choose a model.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      // Turning it off keeps the model that is saved, not one that is only half chosen.
      const agent = status.agent;
      const next =
        !enabled && agent?.provider_id
          ? { provider_id: agent.provider_id, model: agent.model, enabled }
          : { provider_id: providerId, model: model.trim(), enabled };
      const result = await controlApi.configure(next);
      if (mountedRef.current) onSaved(result);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? err.message : "Could not save. Try again.");
      }
    } finally {
      if (mountedRef.current) setSaving(false);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void save(true);
  };

  return (
    <form className="page-stack" onSubmit={handleSubmit} noValidate>
      <section className="section-block">
        <div className="section-header">
          <h2>{status.enabled ? "Control Center Model" : "Turn On the Control Center"}</h2>
        </div>
        <div className="grouped-card form-card">
          <p className="field-hint">
            Ask how the app works or why a task failed, or have an agent created or changed. It only
            proposes: you see each change first and approve or refuse it. Only administrators can
            use it.
          </p>
          <FormField id="control-provider" label="Provider">
            <select
              id="control-provider"
              className="input"
              value={providerId}
              onChange={(e) => {
                setProviderId(e.target.value);
                setModels([]);
                setModel(usable.find((p) => p.id === e.target.value)?.defaultModel ?? "");
              }}
            >
              {usable.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </FormField>
          <FormField
            id="control-model"
            label="Model"
            hint="Choose one that can use tools."
            error={error}
          >
            <ModelPicker
              id="control-model"
              value={model}
              onChange={(value) => {
                setModel(value);
                setError("");
              }}
              models={models}
              loading={loadingModels}
              error={modelsError}
              providerSelected
              onRefresh={() => setRefreshCount((n) => n + 1)}
            />
          </FormField>
          <p className="field-hint">
            Your questions and everything it reads to answer them, such as logs, chats, and
            memories of your agents, are sent to this provider. The keys and passwords saved
            in this app are not, and text that looks like a key is removed. To keep everything on
            this device, choose a provider that runs on it.
          </p>
          <div className="control-actions">
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? "Saving…" : status.enabled ? "Save" : "Turn On"}
            </button>
            {onCancel ? (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={saving}
                onClick={onCancel}
              >
                Cancel
              </button>
            ) : null}
            {status.enabled ? (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={saving}
                onClick={() => void save(false)}
              >
                Turn Off
              </button>
            ) : null}
          </div>
        </div>
      </section>
    </form>
  );
}
