import { useCallback, useEffect, useState, type FormEvent } from "react";
import { authApi, systemApi } from "../../api/modules/controlPlane";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { FormField } from "../../components/ui/FormField";
import { KeyIcon, PlusIcon, TrashIcon } from "../../components/ui/Icons";
import { Modal } from "../../components/ui/Modal";
import { SegmentedControl } from "../../components/ui/SegmentedControl";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { useTheme, type ThemeMode } from "../../hooks/useTheme";
import type { BackupRecord, RestartPolicy, RuntimeSettings } from "../../types/domain";
import { formatRelativeTime } from "../../utils/format";
import { useAuth } from "../auth/AuthContext";

const THEME_OPTIONS: readonly { value: ThemeMode; label: string }[] = [
  { value: "dark", label: "Dark" },
  { value: "light", label: "Light" },
];

export function SettingsPage() {
  const { user, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { notify } = useToast();

  const loader = useCallback(async () => {
    const [settings, tokens, backups] = await Promise.all([
      systemApi.getSettings(),
      authApi.listTokens(),
      systemApi.listBackups(),
    ]);
    return { settings, tokens, backups };
  }, []);
  const { state, reload, setData } = useAsyncResource(loader);

  const [draft, setDraft] = useState<RuntimeSettings | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [restoreTarget, setRestoreTarget] = useState<BackupRecord | null>(null);
  const [restoring, setRestoring] = useState(false);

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
      const updated = await systemApi.updateSettings(draft);
      setData((prev) => ({ ...prev, settings: updated }));
      notify("Settings saved to SQLite.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Save failed.", "error");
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
    try {
      const { record, secretOnce } = await authApi.createToken(tokenName.trim(), [
        "agents:read",
        "agents:control",
      ]);
      setData((prev) => ({ ...prev, tokens: [record, ...prev.tokens] }));
      setOnceTokenValue(secretOnce);
      setTokenName("");
      setTokenError("");
      notify("Created scoped Bearer token.");
    } catch (error) {
      setTokenError(error instanceof Error ? error.message : "Failed to create token.");
    }
  };

  const handleRevoke = async (tokenId: string) => {
    try {
      await authApi.revokeToken(tokenId);
      setData((prev) => ({ ...prev, tokens: prev.tokens.filter((t) => t.id !== tokenId) }));
      notify("API token revoked.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Revoke failed.", "error");
    }
  };

  const handleBackup = async () => {
    try {
      const bak = await systemApi.createBackup();
      setData((prev) => ({ ...prev, backups: [bak, ...prev.backups] }));
      notify(`Created verified SQLite backup ${bak.filename}.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Backup failed.", "error");
    }
  };

  const handleRestore = async () => {
    if (!restoreTarget) return;
    setRestoring(true);
    try {
      const res = await systemApi.restoreBackup(restoreTarget.filename);
      notify(`Restored ${res.restored_from} (safety backup: ${res.safety_backup}).`);
      setRestoreTarget(null);
      await reload();
    } catch (error) {
      notify(error instanceof Error ? error.message : "Restore failed.", "error");
    } finally {
      setRestoring(false);
    }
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
          message={state.status === "error" ? state.message : "Could not load settings."}
          onRetry={reload}
        />
      </div>
    );
  }

  return (
    <div className="page-stack">
      <section className="section-block">
        <div className="section-header">
          <h2>Account & Appearance</h2>
        </div>
        <div className="grouped-card">
          <div className="grouped-row grouped-row-inline">
            <div className="row-main">
              <span className="row-title">{user?.username ?? "Account"}</span>
              <span className="row-sub">Role: {user?.role ?? "—"}</span>
            </div>
            <button type="button" className="btn btn-secondary btn-compact" onClick={logout}>
              Sign Out
            </button>
          </div>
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
          <h2>Runtime Limits & Retention (SQLite)</h2>
        </div>
        <div className="grouped-card form-card">
          <div className="form-grid-2">
            <FormField
              id="set-max-agents"
              label="Max Running Agents"
              hint="Allowed range: 1–20 concurrent agents."
              error={errors.maxRunningAgents}
            >
              <input
                id="set-max-agents"
                type="number"
                inputMode="numeric"
                min={1}
                max={20}
                className="input"
                value={draft.maxRunningAgents}
                onChange={(e) => setDraft({ ...draft, maxRunningAgents: Number(e.target.value) })}
              />
            </FormField>
            <FormField
              id="set-retention"
              label="Log Retention (days)"
              hint="Allowed range: 1–365 days."
              error={errors.logRetentionDays}
            >
              <input
                id="set-retention"
                type="number"
                inputMode="numeric"
                min={1}
                max={365}
                className="input"
                value={draft.logRetentionDays}
                onChange={(e) => setDraft({ ...draft, logRetentionDays: Number(e.target.value) })}
              />
            </FormField>
            <FormField
              id="set-metrics"
              label="Metrics Sampling (sec)"
              hint="Sampling interval between 5 and 300 seconds."
              error={errors.metricsIntervalSec}
            >
              <input
                id="set-metrics"
                type="number"
                inputMode="numeric"
                min={5}
                max={300}
                className="input"
                value={draft.metricsIntervalSec}
                onChange={(e) => setDraft({ ...draft, metricsIntervalSec: Number(e.target.value) })}
              />
            </FormField>
            <FormField
              id="set-policy"
              label="Default Restart Policy"
              hint="Applied to newly created agents unless overridden."
            >
              <select
                id="set-policy"
                className="input"
                value={draft.defaultRestartPolicy}
                onChange={(e) =>
                  setDraft({ ...draft, defaultRestartPolicy: e.target.value as RestartPolicy })
                }
              >
                <option value="on_failure">On Failure</option>
                <option value="always">Always</option>
                <option value="never">Never</option>
              </select>
            </FormField>
          </div>
          <div className="form-submit-row">
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? "Saving…" : "Save Settings"}
            </button>
          </div>
        </div>
      </form>

      <section className="section-block">
        <div className="section-header">
          <h2>Scoped API Tokens (SHA-256 Hashed)</h2>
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
              <p>Create a scoped Bearer token for CLI or automation access.</p>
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
          <h2>SQLite Online Backups</h2>
          <button type="button" className="btn btn-secondary btn-compact" onClick={handleBackup}>
            Create Backup
          </button>
        </div>
        <div className="grouped-card">
          {state.data.backups.length === 0 ? (
            <div className="state-card">
              <h3>No backups found</h3>
              <p>Trigger an online backup verified by PRAGMA integrity_check.</p>
            </div>
          ) : (
            <ul className="grouped-list">
              {state.data.backups.map((bak) => (
                <li key={bak.id} className="grouped-row grouped-row-inline">
                  <div className="row-main">
                    <span className="row-title mono">{bak.filename}</span>
                    <span className="row-sub">
                      {bak.sizeKb} KB · {formatRelativeTime(bak.createdAt)}
                    </span>
                  </div>
                  <div className="action-group">
                    <StatusBadge
                      label={bak.integrityOk ? "Integrity OK" : "Failed"}
                      tone={bak.integrityOk ? "ok" : "error"}
                    />
                    <button
                      type="button"
                      className="btn btn-secondary btn-compact"
                      disabled={!bak.integrityOk}
                      onClick={() => setRestoreTarget(bak)}
                    >
                      Restore
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <ConfirmDialog
        open={Boolean(restoreTarget)}
        title={`Restore ${restoreTarget?.filename ?? ""}?`}
        description="A pre-restore safety backup of the current SQLite database will be created automatically first."
        confirmLabel="Restore Backup"
        destructive
        busy={restoring}
        onCancel={() => setRestoreTarget(null)}
        onConfirm={handleRestore}
      />

      <Modal
        open={tokenOpen}
        title="Create Scoped API Token"
        description="The raw token is displayed exactly once. Only its SHA-256 hash is persisted in SQLite."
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
            <h3>Copy this token now (shown once)</h3>
            <p className="mono token-once">{onceTokenValue}</p>
          </div>
        ) : (
          <form id="create-token-form" onSubmit={handleCreateToken} noValidate>
            <FormField
              id="tok-name"
              label="Token Label"
              hint="Minimum 2 characters. Used to identify this token in audit logs."
              error={tokenError}
            >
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
