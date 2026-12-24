import { useCallback, useState, type FormEvent } from "react";
import {
  systemApi,
  type SearchSecret,
  type SearchSecretName,
} from "../../api/modules/controlPlane";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { FormField } from "../../components/ui/FormField";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";

const LABELS: Record<SearchSecretName, string> = {
  tavily: "Tavily API Key",
  brave: "Brave Search API Key",
  github: "GitHub Token",
};

/** Keys go to the server once and are stored encrypted. The page only gets a masked hint back. */
export function WebSearchSection() {
  const loader = useCallback(() => systemApi.listSearchSecrets(), []);
  const { state, reload, setData } = useAsyncResource(loader);
  const { notify } = useToast();
  const [values, setValues] = useState<Partial<Record<SearchSecretName, string>>>({});
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState<SearchSecretName | null>(null);

  const replace = (secret: SearchSecret) =>
    setData((prev) => prev.map((s) => (s.name === secret.name ? secret : s)));

  const handleSave = async (event: FormEvent, name: SearchSecretName) => {
    event.preventDefault();
    const value = (values[name] ?? "").trim();
    if (value.length < 8) {
      notify("A key has at least 8 characters.", "error");
      return;
    }
    setBusy(true);
    try {
      replace(await systemApi.saveSearchSecret(name, value));
      setValues((prev) => ({ ...prev, [name]: "" }));
      notify(`Saved ${LABELS[name]}.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not save the key.", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleRemove = async () => {
    if (!removing) return;
    setBusy(true);
    try {
      await systemApi.deleteSearchSecret(removing);
      replace({ name: removing, hint: null });
      notify(`Removed ${LABELS[removing]}.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not remove the key.", "error");
    } finally {
      setBusy(false);
      setRemoving(null);
    }
  };

  return (
    <section className="section-block" aria-label="Search keys">
      <div className="section-header">
        <h2>Search Keys</h2>
      </div>
      <div className="grouped-card form-card">
        {state.status === "loading" ? <LoadingState label="Loading search keys…" /> : null}
        {state.status === "error" ? <ErrorState message={state.message} onRetry={reload} /> : null}
        {state.status === "success"
          ? state.data.map(({ name, hint }) => (
              <form key={name} onSubmit={(event) => void handleSave(event, name)} noValidate>
                <FormField
                  id={`secret-${name}`}
                  label={LABELS[name]}
                  hint={hint ? `Saved: ${hint}` : "Not saved here."}
                >
                  <div className="action-group">
                    <input
                      id={`secret-${name}`}
                      type="password"
                      className="input mono"
                      style={{ flex: "1 1 200px", width: "auto" }}
                      autoComplete="off"
                      maxLength={500}
                      value={values[name] ?? ""}
                      onChange={(e) => setValues((prev) => ({ ...prev, [name]: e.target.value }))}
                    />
                    <button
                      type="submit"
                      className="btn btn-secondary btn-compact"
                      disabled={busy || !values[name]}
                      aria-label={`Save ${LABELS[name]}`}
                    >
                      Save
                    </button>
                    {hint ? (
                      <button
                        type="button"
                        className="btn btn-secondary btn-compact"
                        disabled={busy}
                        aria-label={`Remove ${LABELS[name]}`}
                        onClick={() => setRemoving(name)}
                      >
                        Remove
                      </button>
                    ) : null}
                  </div>
                </FormField>
              </form>
            ))
          : null}
      </div>
      <ConfirmDialog
        open={Boolean(removing)}
        title={`Remove ${removing ? LABELS[removing] : "key"}?`}
        description="Searches that need this key stop working, unless the server's .env file has one."
        confirmLabel="Remove Key"
        destructive
        busy={busy}
        onCancel={() => setRemoving(null)}
        onConfirm={() => void handleRemove()}
      />
    </section>
  );
}
