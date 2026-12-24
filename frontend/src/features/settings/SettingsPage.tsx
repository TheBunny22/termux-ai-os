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
import { WebSearchSection } from "./WebSearchSection";

const THEME_OPTIONS: readonly { value: ThemeMode; label: string }[] = [
  { value: "dark", label: "Dark" },
  { value: "light", label: "Light" },
];

const TOKEN_SCOPES: readonly [string, string][] = [
  ["agents:read", "See agents, chats, and results"],
  ["runs:execute", "Send tasks to agents"],
  ["agents:control", "Start and stop agents"],
  ["agents:write", "Create, change, and delete agents"],
  ["approvals:decide", "Approve or deny tools that wait"],
  ["tools:read", "See tools, plugins, and MCP servers"],
  ["tools:control", "Change tools, plugins, and MCP servers"],
  ["providers:read", "See model providers"],
  ["providers:control", "Change model providers"],
  ["logs:read", "Read logs"],
  ["logs:control", "Manage logs"],
  ["settings:read", "See settings"],
  ["settings:control", "Change settings"],
];
const DEFAULT_SCOPES = ["agents:read", "runs:execute"];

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
  const [tokenScopes, setTokenScopes] = useState<string[]>(DEFAULT_SCOPES);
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
    const idle = draft.sessionIdleMinutes;
    if (!Number.isInteger(idle) || idle < 5 || idle > 1440) {
      errs.sessionIdleMinutes = "Must be between 5 and 1,440 minutes.";
    }
    const tokens = draft.dailyTokenLimit;
    if (!Number.isInteger(tokens) || tokens < 0 || tokens > 1_000_000_000) {
      errs.dailyTokenLimit = "Must be 0 (no limit) or up to 1,000,000,000.";
    }
    if (draft.webSearchProvider === "searxng" && !draft.webSearchBaseUrl.trim()) {
      errs.webSearchBaseUrl = "SearXNG needs the address of your server.";
    }
    setErrors(errs);
    if (Object.keys(errs).length > 0) return;

    setSaving(true);
    try {
      const updated = await systemApi.updateSettings({
        ...draft,
        webSearchBaseUrl: draft.webSearchBaseUrl.trim(),
      });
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
    if (tokenScopes.length === 0) {
      setTokenError("Choose at least one thing this token may do.");
      return;
    }
    try {
      const { record, secretOnce } = await authApi.createToken(tokenName.trim(), tokenScopes);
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
          <h2>Limits, Retention & Search</h2>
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
              id="set-idle"
              label="Sign Out After (idle minutes)"
              hint="Allowed range: 5–1,440 minutes."
              error={errors.sessionIdleMinutes}
            >
              <input
                id="set-idle"
                type="number"
                inputMode="numeric"
                min={5}
                max={1440}
                className="input"
                value={draft.sessionIdleMinutes}
                onChange={(e) => setDraft({ ...draft, sessionIdleMinutes: Number(e.target.value) })}
              />
            </FormField>
            <FormField
              id="set-daily-tokens"
              label="Daily Token Limit"
              hint="All agents together. New runs stop when it is reached. 0 means no limit."
              error={errors.dailyTokenLimit}
            >
              <input
                id="set-daily-tokens"
                type="number"
                inputMode="numeric"
                min={0}
                max={1_000_000_000}
                className="input"
                value={draft.dailyTokenLimit}
                onChange={(e) => setDraft({ ...draft, dailyTokenLimit: Number(e.target.value) })}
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
            <FormField
              id="set-search"
              label="Web Search Provider"
              hint="Tavily and Brave need a key; save it under Search Keys."
            >
              <select
                id="set-search"
                className="input"
                value={draft.webSearchProvider}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    webSearchProvider: e.target.value as RuntimeSettings["webSearchProvider"],
                  })
                }
              >
                <option value="">Server default</option>
                <option value="duckduckgo">DuckDuckGo (no key)</option>
                <option value="tavily">Tavily</option>
                <option value="brave">Brave</option>
                <option value="searxng">SearXNG (your own server)</option>
              </select>
            </FormField>
            {draft.webSearchProvider === "searxng" ? (
              <FormField
                id="set-search-url"
                label="SearXNG Address"
                error={errors.webSearchBaseUrl}
              >
                <input
                  id="set-search-url"
                  type="url"
                  className="input mono"
                  value={draft.webSearchBaseUrl}
                  onChange={(e) => setDraft({ ...draft, webSearchBaseUrl: e.target.value })}
                />
              </FormField>
            ) : null}
          </div>
          <div className="form-submit-row">
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? "Saving…" : "Save Settings"}
            </button>
          </div>
        </div>
      </form>

      <WebSearchSection />

      <section className="section-block">
        <div className="section-header">
          <h2>Scoped API Tokens (SHA-256 Hashed)</h2>
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={() => {
              setOnceTokenValue(null);
              setTokenError("");
              setTokenScopes(DEFAULT_SCOPES);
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
          <form
            id="create-token-form"
            className="form-stack"
            onSubmit={handleCreateToken}
            noValidate
          >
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
            <fieldset className="settings-group">
              <legend className="field-label">This Token May</legend>
              <div className="form-stack">
                {TOKEN_SCOPES.map(([scope, label]) => (
                  <label key={scope} className="check-row">
                    <input
                      type="checkbox"
                      checked={tokenScopes.includes(scope)}
                      onChange={(e) =>
                        setTokenScopes((prev) =>
                          e.target.checked ? [...prev, scope] : prev.filter((s) => s !== scope),
                        )
                      }
                    />
                    <span>
                      {label} <span className="mono field-hint">{scope}</span>
                    </span>
                  </label>
                ))}
              </div>
            </fieldset>
          </form>
        )}
      </Modal>
    </div>
  );
}
