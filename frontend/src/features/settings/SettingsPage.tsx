import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { FormField } from "../../components/ui/FormField";
import { KeyIcon, PlusIcon, RefreshIcon, TrashIcon } from "../../components/ui/Icons";
import { Modal } from "../../components/ui/Modal";
import { PreviewBanner } from "../../components/ui/PreviewBanner";
import { SegmentedControl } from "../../components/ui/SegmentedControl";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { Switch } from "../../components/ui/Switch";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { useTheme, type ThemeMode } from "../../hooks/useTheme";
import { mockApi } from "../../mocks/mockApi";
import type { RestartPolicy, RuntimeSettings } from "../../types/domain";
import { formatRelativeTime } from "../../utils/format";

const THEME_OPTIONS: readonly { value: ThemeMode; label: string }[] = [
  { value: "dark", label: "Dark" },
  { value: "light", label: "Light" },
];

export function SettingsPage() {
  const loader = useCallback(() => mockApi.getSettingsBundle(), []);
  const { state, reload, setData } = useAsyncResource(loader);
  const { theme, toggleTheme } = useTheme();
  const { notify } = useToast();

  const [draft, setDraft] = useState<RuntimeSettings | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);

  const [tokenOpen, setTokenOpen] = useState(false);
  const [tokenName, setTokenName] = useState("");
  const [tokenError, setTokenError] = useState("");
  const [onceTokenValue, setOnceTokenValue] = useState<string | null>(null);

  useEffect(() => {
    if (state.status === "success" && !draft) {
      setDraft(state.data.settings);
    }
  }, [state, draft]);

  const handleSaveSettings = async (event: FormEvent) => {
    event.preventDefault();
    if (!draft) return;
    const errs: Record<string, string> = {};
    if (draft.maxRunningAgents < 1 || draft.maxRunningAgents > 20) {
      errs.maxRunningAgents = "Must be between 1 and 20.";
    }
    if (draft.logRetentionDays < 1 || draft.logRetentionDays > 365) {
      errs.logRetentionDays = "Must be between 1 and 365 days.";
    }
    if (draft.metricsIntervalSec < 5 || draft.metricsIntervalSec > 300) {
      errs.metricsIntervalSec = "Must be between 5 and 300 seconds.";
    }
    setErrors(errs);
    if (Object.keys(errs).length > 0) return;

    setSaving(true);
    try {
      const updated = await mockApi.updateSettings(draft);
      setData((prev) => ({ ...prev, settings: updated }));
      notify("Runtime settings saved (preview).");
    } finally {
      setSaving(false);
    }
  };

  const handleCreateToken = async (event: FormEvent) => {
    event.preventDefault();
    if (tokenName.trim().length < 2) {
      setTokenError("Enter at least 2 characters.");
      return;
    }
    const { record, oncePreviewValue } = await mockApi.createPreviewToken(tokenName.trim(), [
      "agents:read",
      "agents:control",
    ]);
    setData((prev) => ({ ...prev, tokens: [record, ...prev.tokens] }));
    setOnceTokenValue(oncePreviewValue);
    setTokenName("");
    setTokenError("");
    notify("Created scoped preview token.");
  };

  const handleRevoke = async (tokenId: string) => {
    await mockApi.revokeToken(tokenId);
    setData((prev) => ({ ...prev, tokens: prev.tokens.filter((t) => t.id !== tokenId) }));
    notify("Token revoked (preview).");
  };

  const handleBackup = async () => {
    const bak = await mockApi.triggerBackup();
    setData((prev) => ({ ...prev, backups: [bak, ...prev.backups] }));
    notify(`Created backup ${bak.filename} (preview).`);
  };

  const handleResetPreview = async () => {
    await mockApi.resetPreviewData();
    setDraft(null);
    reload();
    notify("Preview mock data reset to initial seed.");
  };

  if (state.status === "loading" || (state.status === "success" && !draft)) {
    return (
      <div className="grouped-card">
        <LoadingState label="Loading settings…" />
      </div>
    );
  }

  if (state.status === "error" || state.status === "empty" || !draft) {
    return (
      <div className="grouped-card">
        <ErrorState
          message={
            state.status === "error" ? state.message : "Could not load runtime settings."
          }
          onRetry={reload}
        />
      </div>
    );
  }

  return (
    <div className="page-stack">
      <PreviewBanner />

      <section className="section-block">
        <div className="section-header">
          <h2>Appearance</h2>
        </div>
        <div className="grouped-card">
          <div className="grouped-row grouped-row-inline">
            <div className="row-main">
              <span className="row-title">Theme Mode</span>
              <span className="row-sub">Synced with the top navbar toggle button.</span>
            </div>
            <SegmentedControl
              label="Theme mode"
              options={THEME_OPTIONS}
              value={theme}
              onChange={(next) => {
                if (next !== theme) toggleTheme();
              }}
            />
          </div>
        </div>
      </section>

      <form className="section-block" onSubmit={handleSaveSettings} noValidate>
        <div className="section-header">
          <h2>Runtime Limits & Retention</h2>
        </div>
        <div className="grouped-card form-card">
          <div className="form-grid-2">
            <FormField
              id="set-max-agents"
              label="Max Running Agents"
              error={errors.maxRunningAgents}
            >
              <input
                id="set-max-agents"
                type="number"
                className="input"
                value={draft.maxRunningAgents}
                onChange={(e) =>
                  setDraft({ ...draft, maxRunningAgents: Number(e.target.value) })
                }
              />
            </FormField>
            <FormField
              id="set-retention"
              label="Log Retention (days)"
              error={errors.logRetentionDays}
            >
              <input
                id="set-retention"
                type="number"
                className="input"
                value={draft.logRetentionDays}
                onChange={(e) =>
                  setDraft({ ...draft, logRetentionDays: Number(e.target.value) })
                }
              />
            </FormField>
            <FormField
              id="set-metrics"
              label="Metrics Sampling (sec)"
              error={errors.metricsIntervalSec}
            >
              <input
                id="set-metrics"
                type="number"
                className="input"
                value={draft.metricsIntervalSec}
                onChange={(e) =>
                  setDraft({ ...draft, metricsIntervalSec: Number(e.target.value) })
                }
              />
            </FormField>
            <FormField id="set-policy" label="Default Restart Policy">
              <select
                id="set-policy"
                className="input"
                value={draft.defaultRestartPolicy}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    defaultRestartPolicy: e.target.value as RestartPolicy,
                  })
                }
              >
                <option value="on_failure">On Failure</option>
                <option value="always">Always</option>
                <option value="never">Never</option>
              </select>
            </FormField>
          </div>
          <Switch
            checked={draft.allowNonLoopbackWarningAck}
            label="Acknowledge Non-Loopback Warning"
            description="Production servers default to 127.0.0.1 loopback only."
            onChange={(next) =>
              setDraft({ ...draft, allowNonLoopbackWarningAck: next })
            }
          />
          <div className="form-submit-row">
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? "Saving…" : "Save Settings"}
            </button>
          </div>
        </div>
      </form>

      <section className="section-block">
        <div className="section-header">
          <h2>API Tokens (Preview)</h2>
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={() => {
              setOnceTokenValue(null);
              setTokenOpen(true);
            }}
          >
            <PlusIcon />
            <span>Create Token</span>
          </button>
        </div>
        <div className="grouped-card">
          {state.data.tokens.length === 0 ? (
            <div className="state-card">
              <h3>No API tokens</h3>
              <p>Create a scoped token for programmatic JSON-RPC clients.</p>
            </div>
          ) : (
            <ul className="grouped-list">
              {state.data.tokens.map((tok) => (
                <li key={tok.id} className="grouped-row grouped-row-inline">
                  <div className="row-main">
                    <span className="row-title">
                      <KeyIcon /> {tok.name}
                    </span>
                    <span className="row-sub mono">
                      {tok.prefix}•••• · Scopes: {tok.scopes.join(", ")}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary btn-compact"
                    onClick={() => handleRevoke(tok.id)}
                  >
                    <TrashIcon />
                    <span>Revoke</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <section className="section-block">
        <div className="section-header">
          <h2>Database Backups & Preview Reset</h2>
          <div className="action-group">
            <button type="button" className="btn btn-secondary btn-compact" onClick={handleBackup}>
              Create Backup
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              onClick={handleResetPreview}
            >
              <RefreshIcon />
              <span>Reset Preview Data</span>
            </button>
          </div>
        </div>
        <div className="grouped-card">
          <ul className="grouped-list">
            {state.data.backups.map((bak) => (
              <li key={bak.id} className="grouped-row grouped-row-inline">
                <div className="row-main">
                  <span className="row-title mono">{bak.filename}</span>
                  <span className="row-sub">
                    {bak.sizeKb} KB · {formatRelativeTime(bak.createdAt)}
                  </span>
                </div>
                <StatusBadge
                  label={bak.integrityOk ? "Integrity OK" : "Check Failed"}
                  tone={bak.integrityOk ? "ok" : "error"}
                />
              </li>
            ))}
          </ul>
        </div>
      </section>

      <Modal
        open={tokenOpen}
        title="Create Scoped API Token"
        description="Preview token only — real tokens are generated & hashed server-side starting in Milestone M1."
        onClose={() => setTokenOpen(false)}
        footer={
          onceTokenValue ? (
            <button type="button" className="btn btn-primary" onClick={() => setTokenOpen(false)}>
              Done
            </button>
          ) : (
            <>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setTokenOpen(false)}
              >
                Cancel
              </button>
              <button type="submit" form="create-token-form" className="btn btn-primary">
                Generate Token
              </button>
            </>
          )
        }
      >
        {onceTokenValue ? (
          <div className="state-card">
            <h3>Shown once (preview placeholder)</h3>
            <p className="mono token-once">{onceTokenValue}</p>
          </div>
        ) : (
          <form id="create-token-form" onSubmit={handleCreateToken} noValidate>
            <FormField id="tok-name" label="Token Label" error={tokenError}>
              <input
                id="tok-name"
                type="text"
                className="input"
                value={tokenName}
                onChange={(e) => setTokenName(e.target.value)}
                placeholder="e.g., Termux CLI Script"
              />
            </FormField>
          </form>
        )}
      </Modal>
    </div>
  );
}
