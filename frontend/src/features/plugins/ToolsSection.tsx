import { useCallback } from "react";
import { extensionsApi } from "../../api/modules/controlPlane";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { ToolSettingsList } from "../../components/tools/ToolSettingsList";
import { useAsyncResource } from "../../hooks/useAsyncResource";

export function ToolsSection() {
  const loader = useCallback(() => extensionsApi.listTools(), []);
  const { state, reload, setData } = useAsyncResource(loader, (tools) => tools.length === 0);
  return (
    <section className="section-block" aria-label="All tools">
      <div className="section-header">
        <h2>All Tools</h2>
        <button type="button" className="link-btn" onClick={reload}>
          Refresh
        </button>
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
    </section>
  );
}
