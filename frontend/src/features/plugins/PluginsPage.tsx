import { useCallback, useState } from "react";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { RefreshIcon, ShieldIcon, TrashIcon } from "../../components/ui/Icons";
import { PreviewBanner } from "../../components/ui/PreviewBanner";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { mockApi } from "../../mocks/mockApi";
import type { PluginRecord } from "../../types/domain";

export function PluginsPage() {
  const loader = useCallback(() => mockApi.listPlugins(), []);
  const isEmpty = useCallback((list: PluginRecord[]) => list.length === 0, []);
  const { state, reload, setData } = useAsyncResource(loader, isEmpty);
  const { notify } = useToast();
  const [busyId, setBusyId] = useState<string | null>(null);
  const [discovering, setDiscovering] = useState(false);

  const handleDiscover = async () => {
    setDiscovering(true);
    try {
      const next = await mockApi.discoverPlugins();
      setData(next);
      notify("Plugin directory scan complete (preview).");
    } finally {
      setDiscovering(false);
    }
  };

  const handleAction = async (
    plugin: PluginRecord,
    action: "enable" | "disable" | "reload",
  ) => {
    setBusyId(plugin.id);
    try {
      const updated = await mockApi.updatePluginAction(plugin.id, action);
      setData((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      notify(`${plugin.name}: ${action} completed (preview).`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Action failed.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleRemove = async (plugin: PluginRecord) => {
    setBusyId(plugin.id);
    try {
      await mockApi.deletePlugin(plugin.id);
      setData((prev) => prev.filter((p) => p.id !== plugin.id));
      notify(`Unregistered ${plugin.name} (preview).`);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="page-stack">
      <PreviewBanner />

      <div className="trust-notice" role="note">
        <ShieldIcon />
        <span>
          Security notice: In-process Python plugins run with control-plane Python privileges.
          Only enable trusted local plugins after reviewing their SHA-256 hash and requested
          permissions.
        </span>
      </div>

      <div className="toolbar-row">
        <p className="text-muted-sm">Plugins start disabled until explicitly approved by an admin.</p>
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
          <LoadingState label="Loading plugins…" />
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
            title="No plugins discovered"
            description="Place verified Python plugin packages inside the control-plane plugins directory and scan again."
            actionLabel="Discover Plugins"
            onAction={handleDiscover}
          />
        </div>
      ) : null}

      {state.status === "success" ? (
        <div className="grouped-card">
          <ul className="grouped-list">
            {state.data.map((plugin) => {
              const tone =
                plugin.status === "loaded"
                  ? "ok"
                  : plugin.status === "error"
                    ? "error"
                    : "muted";
              const busy = busyId === plugin.id;
              return (
                <li key={plugin.id} className="agent-row">
                  <div className="agent-row-info">
                    <div className="agent-row-title-line">
                      <span className="row-title">
                        {plugin.name} <span className="text-muted-sm">v{plugin.version}</span>
                      </span>
                      <StatusBadge label={plugin.status} tone={tone} />
                    </div>
                    <p className="agent-row-desc">{plugin.description}</p>
                    <div className="agent-row-meta">
                      <span className="mono">{plugin.integrityHash}</span>
                      <span>·</span>
                      <span>{plugin.toolCount} tools</span>
                      <span>·</span>
                      <span>Scopes: {plugin.requestedPermissions.join(", ")}</span>
                    </div>
                  </div>
                  <div className="action-group">
                    {plugin.enabled ? (
                      <>
                        <button
                          type="button"
                          className="btn btn-secondary btn-compact"
                          disabled={busy}
                          onClick={() => handleAction(plugin, "reload")}
                        >
                          Reload
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary btn-compact"
                          disabled={busy}
                          onClick={() => handleAction(plugin, "disable")}
                        >
                          Disable
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-primary btn-compact"
                        disabled={busy}
                        onClick={() => handleAction(plugin, "enable")}
                      >
                        Approve & Enable
                      </button>
                    )}
                    <button
                      type="button"
                      className="icon-btn"
                      disabled={busy}
                      aria-label={`Remove ${plugin.name}`}
                      onClick={() => handleRemove(plugin)}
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
    </div>
  );
}
