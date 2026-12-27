import { useCallback, useState } from "react";
import { extensionsApi, type BackendTool } from "../../api/modules/controlPlane";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { ToolSettingsList } from "../../components/tools/ToolSettingsList";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";

export function ToolsSection() {
  const loader = useCallback(() => extensionsApi.listTools(), []);
  const { state, reload, setData } = useAsyncResource(loader, (tools) => tools.length === 0);
  const { notify } = useToast();
  const [bulkAction, setBulkAction] = useState<"enable" | "disable" | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);

  const disabledTools = state.status === "success" ? state.data.filter((t) => !t.enabled) : [];
  const enabledTools = state.status === "success" ? state.data.filter((t) => t.enabled) : [];
  const showBulk = state.status === "success" && state.data.length > 5;

  const handleBulk = async (action: "enable" | "disable") => {
    const targets = action === "enable" ? disabledTools : enabledTools;
    if (targets.length === 0) {
      setBulkAction(null);
      return;
    }
    setBulkBusy(true);
    let ok = 0;
    let failed = 0;
    const updatedMap = new Map<string, BackendTool>();
    for (const tool of targets) {
      try {
        const res = await extensionsApi.updateTool(tool.id, { enabled: action === "enable" });
        updatedMap.set(res.id, res);
        ok += 1;
      } catch {
        failed += 1;
      }
    }
    if (updatedMap.size > 0) {
      setData((prev) => prev.map((t) => updatedMap.get(t.id) ?? t));
    }
    setBulkBusy(false);
    setBulkAction(null);
    notify(
      failed > 0
        ? `${action === "enable" ? "Enabled" : "Disabled"} ${ok}, ${failed} failed.`
        : `${action === "enable" ? "Enabled" : "Disabled"} ${ok} tool(s).`,
      failed > 0 ? "error" : "success",
    );
  };

  return (
    <section className="section-block" aria-label="All tools">
      <div className="section-header">
        <h2>All Tools</h2>
        <div className="action-group">
          {showBulk && disabledTools.length > 0 ? (
            <button
              type="button"
              className="btn btn-primary btn-compact"
              disabled={bulkBusy}
              onClick={() => setBulkAction("enable")}
            >
              Enable All ({disabledTools.length})
            </button>
          ) : null}
          {showBulk && enabledTools.length > 0 ? (
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              disabled={bulkBusy}
              onClick={() => setBulkAction("disable")}
            >
              Disable All ({enabledTools.length})
            </button>
          ) : null}
          <button type="button" className="link-btn" onClick={reload}>
            Refresh
          </button>
        </div>
      </div>
      <div className="grouped-card">
        {state.status === "loading" ? <LoadingState label="Loading tools…" /> : null}
        {state.status === "error" ? <ErrorState message={state.message} onRetry={reload} /> : null}
        {state.status === "empty" ? (
          <div className="state-card">
            <h3>No tools registered</h3>
            <p>Enable a plugin or connect an MCP server to add tools.</p>
          </div>
        ) : null}
        {state.status === "success" ? (
          <ToolSettingsList
            tools={state.data}
            onChanged={(tool) =>
              setData((prev) => prev.map((t) => (t.id === tool.id ? tool : t)))
            }
          />
        ) : null}
      </div>
      <ConfirmDialog
        open={bulkAction !== null}
        title={
          bulkAction === "enable"
            ? `Enable ${disabledTools.length} tool(s)?`
            : `Disable ${enabledTools.length} tool(s)?`
        }
        description={
          bulkAction === "enable"
            ? "Enabled tools become available to agents that have explicit permission to use them."
            : "Disabled tools cannot be called by any agent until re-enabled."
        }
        confirmLabel={bulkAction === "enable" ? "Enable All" : "Disable All"}
        busy={bulkBusy}
        onCancel={() => setBulkAction(null)}
        onConfirm={() => {
          if (bulkAction) void handleBulk(bulkAction);
        }}
      />
    </section>
  );
}
