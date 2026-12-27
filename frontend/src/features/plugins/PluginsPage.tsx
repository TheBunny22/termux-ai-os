import { useCallback, useState } from "react";
import { extensionsApi, type McpDevStatus } from "../../api/modules/controlPlane";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { RefreshIcon, ShieldIcon, TrashIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import type { PluginRecord } from "../../types/domain";
import { ToolsSection } from "./ToolsSection";

export function PluginsPage() {
  const loader = useCallback(() => extensionsApi.listPlugins(), []);
  const isEmpty = useCallback((list: PluginRecord[]) => list.length === 0, []);
  const { state, reload, setData } = useAsyncResource(loader, isEmpty);
  const { notify } = useToast();
  const [busyId, setBusyId] = useState<string | null>(null);
  const [discovering, setDiscovering] = useState(false);

  const handleDiscover = async () => {
    setDiscovering(true);
    try {
      const next = await extensionsApi.discoverPlugins();
      setData(next);
      notify(`Plugin scan complete (${next.length} found).`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Scan failed.", "error");
    } finally {
      setDiscovering(false);
    }
  };

  const handleToggle = async (plugin: PluginRecord) => {
    setBusyId(plugin.id);
    try {
      const updated = plugin.enabled
        ? await extensionsApi.disablePlugin(plugin.id)
        : await extensionsApi.enablePlugin(plugin.id);
      setData((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      notify(`${plugin.name}: ${updated.enabled ? "enabled" : "disabled"}.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Action failed.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleReload = async (plugin: PluginRecord) => {
    setBusyId(plugin.id);
    try {
      const updated = await extensionsApi.reloadPlugin(plugin.id);
      setData((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      notify(`Reloaded ${plugin.name} after integrity check.`);
    } catch (error) {
      await reload();
      notify(error instanceof Error ? error.message : "Reload failed.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleRemove = async (plugin: PluginRecord) => {
    setBusyId(plugin.id);
    try {
      await extensionsApi.deletePlugin(plugin.id);
      setData((prev) => prev.filter((p) => p.id !== plugin.id));
      notify(`Removed ${plugin.name}.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Delete failed.", "error");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="page-stack">
      <div className="trust-notice" role="note">
        <ShieldIcon />
        <span>
          Security notice: In-process Python plugins execute with control-plane Python privileges.
          Only approve trusted plugins after checking their SHA-256 manifest hash.
        </span>
      </div>

      <div className="toolbar-row">
        <p className="text-muted-sm">
          Plugins start disabled until approved. Assign enabled plugins and tools inside Agent Details.
        </p>
        <button
          type="button"
          className="btn btn-primary"
          disabled={discovering}
          onClick={handleDiscover}
        >
          <RefreshIcon />
          <span>{discovering ? "Scanning…" : "Discover Plugins"}</span>
        </button>
      </div>

      {state.status === "loading" ? (
        <div className="grouped-card">
          <LoadingState label="Loading plugins from SQLite…" />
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
            title="No plugins registered"
            description="Place valid manifest.json plugin directories under TERMUX_AI_OS_DATA_DIR/plugins/ and click Discover Plugins."
            actionLabel="Discover Plugins"
            onAction={handleDiscover}
          />
        </div>
      ) : null}

      {state.status === "success" ? (
        <div className="grouped-card">
          <ul className="grouped-list">
            {state.data.map((plugin) => (
              <li key={plugin.id} className="agent-row">
                <div className="agent-row-info">
                  <div className="agent-row-title-line">
                    <span className="row-title">
                      {plugin.name} <span className="text-muted-sm">v{plugin.version}</span>
                    </span>
                    <StatusBadge
                      label={plugin.status}
                      tone={
                        plugin.status === "error"
                          ? "error"
                          : plugin.enabled
                            ? "ok"
                            : "muted"
                      }
                    />
                  </div>
                  <p className="agent-row-desc">{plugin.description}</p>
                  <div className="agent-row-meta">
                    <span className="mono">{plugin.integrityHash.slice(0, 24)}…</span>
                    {plugin.requestedPermissions.length > 0 ? (
                      <>
                        <span>·</span>
                        <span>Permissions: {plugin.requestedPermissions.join(", ")}</span>
                      </>
                    ) : null}
                  </div>
                  {plugin.lastError ? (
                    <p className="field-error" role="alert">
                      {plugin.lastError}
                    </p>
                  ) : null}
                </div>
                <div className="action-group">
                  {plugin.enabled || plugin.status === "error" ? (
                    <button
                      type="button"
                      className="btn btn-secondary btn-compact"
                      disabled={busyId === plugin.id}
                      onClick={() => handleReload(plugin)}
                    >
                      Reload
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className={
                      plugin.enabled
                        ? "btn btn-secondary btn-compact"
                        : "btn btn-primary btn-compact"
                    }
                    disabled={busyId === plugin.id}
                    onClick={() => handleToggle(plugin)}
                  >
                    {plugin.enabled ? "Disable" : "Approve & Enable"}
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    disabled={busyId === plugin.id}
                    aria-label={`Remove ${plugin.name}`}
                    onClick={() => handleRemove(plugin)}
                  >
                    <TrashIcon />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <McpDevStatusCard />

      <ToolsSection />
    </div>
  );
}

function McpDevStatusCard() {
  const loader = useCallback(() => extensionsApi.getMcpDevStatus(), []);
  const isEmpty = useCallback(
    (d: McpDevStatus) => d.tier1_tools.length === 0 && d.tier2_tools.length === 0,
    [],
  );
  const { state, reload } = useAsyncResource(loader, isEmpty);

  return (
    <section className="grouped-card" aria-label="Inbound MCP Server Status">
      <div className="toolbar-row" style={{ marginBottom: 8 }}>
        <strong>Inbound MCP Server &amp; Dev Mode</strong>
        <button type="button" className="btn btn-secondary btn-compact" onClick={reload}>
          <RefreshIcon />
          <span>Refresh</span>
        </button>
      </div>
      {state.status === "loading" ? (
        <LoadingState label="Checking MCP status…" />
      ) : state.status === "error" ? (
        <ErrorState message={state.message} onRetry={reload} />
      ) : state.status === "empty" ? (
        <EmptyState
          title="No MCP tools exposed"
          description="Enable TERMUX_AI_OS_MCP_SERVER_ENABLED=true and restart to expose tools."
        />
      ) : (
        <div className="page-stack" style={{ gap: 8 }}>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
            <StatusBadge
              status={state.data.dev_mode_active ? "running" : "idle"}
              label={
                state.data.dev_mode_active
                  ? `Dev Mode active (${Math.ceil(state.data.remaining_seconds / 60)}m left)`
                  : "Dev Mode off (Tier 1 read-only)"
              }
            />
            <span className="text-muted-sm">Branch: {state.data.dev_branch}</span>
            {state.data.last_checkpoint ? (
              <span className="text-muted-sm">
                Checkpoint: {state.data.last_checkpoint.slice(0, 8)}
              </span>
            ) : null}
            <span className="text-muted-sm">
              Auth: {state.data.auth_methods.join(", ")}
            </span>
          </div>
          <details>
            <summary className="text-muted-sm" style={{ cursor: "pointer" }}>
              Tier 1 tools ({state.data.tier1_tools.length}) · Tier 2 dev tools (
              {state.data.tier2_tools.length})
            </summary>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 8 }}>
              {state.data.tier1_tools.map((t) => (
                <span key={t.name} className="tag-chip">
                  {t.name}
                </span>
              ))}
              {state.data.tier2_tools.map((t) => (
                <span
                  key={t.name}
                  className="tag-chip"
                  title={`${t.scope}${t.active ? " · active" : " · inactive"}`}
                >
                  {t.name}
                </span>
              ))}
            </div>
          </details>
        </div>
      )}
    </section>
  );
}
