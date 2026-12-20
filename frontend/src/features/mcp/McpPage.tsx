import { useCallback, useState, type FormEvent } from "react";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { FormField } from "../../components/ui/FormField";
import { PlusIcon, RefreshIcon, TrashIcon } from "../../components/ui/Icons";
import { Modal } from "../../components/ui/Modal";
import { PreviewBanner } from "../../components/ui/PreviewBanner";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { mockApi } from "../../mocks/mockApi";
import type { McpServerRecord } from "../../types/domain";
import { formatRelativeTime } from "../../utils/format";

const ALLOWED_STDIO_COMMANDS = new Set(["python", "python3", "node"]);

export function McpPage() {
  const loader = useCallback(() => mockApi.listMcpServers(), []);
  const isEmpty = useCallback((list: McpServerRecord[]) => list.length === 0, []);
  const { state, reload, setData } = useAsyncResource(loader, isEmpty);
  const { notify } = useToast();

  const [busyId, setBusyId] = useState<string | null>(null);
  const [inspectTarget, setInspectTarget] = useState<McpServerRecord | null>(null);
  const [addOpen, setAddOpen] = useState(false);

  const [name, setName] = useState("");
  const [transport, setTransport] = useState<"stdio" | "http">("stdio");
  const [endpoint, setEndpoint] = useState("python");
  const [argsText, setArgsText] = useState("");
  const [timeoutSec, setTimeoutSec] = useState("30");
  const [errors, setErrors] = useState<Record<string, string>>({});

  const runAction = async (
    server: McpServerRecord,
    action: "connect" | "disconnect" | "sync",
  ) => {
    setBusyId(server.id);
    try {
      const updated = await mockApi.mcpAction(server.id, action);
      setData((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      notify(`${server.name}: ${action} completed (preview).`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "MCP action failed.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (server: McpServerRecord) => {
    setBusyId(server.id);
    try {
      await mockApi.deleteMcpServer(server.id);
      setData((prev) => prev.filter((s) => s.id !== server.id));
      notify(`Removed MCP server "${server.name}" (preview).`);
    } finally {
      setBusyId(null);
    }
  };

  const handleAdd = async (event: FormEvent) => {
    event.preventDefault();
    const errs: Record<string, string> = {};
    if (name.trim().length < 2) errs.name = "Enter at least 2 characters.";

    if (transport === "stdio") {
      if (!ALLOWED_STDIO_COMMANDS.has(endpoint.trim())) {
        errs.endpoint = "Allowlisted commands only: python, python3, node.";
      }
      if (/[;&|`$]/.test(argsText)) {
        errs.args = "Shell metacharacters are not allowed in argv entries.";
      }
    } else {
      try {
        const parsed = new URL(endpoint.trim());
        if (parsed.protocol !== "https:") {
          errs.endpoint = "Remote MCP HTTP endpoints must use https://.";
        }
      } catch {
        errs.endpoint = "Enter a valid https:// URL.";
      }
    }

    const parsedTimeout = Number(timeoutSec);
    if (!Number.isInteger(parsedTimeout) || parsedTimeout < 1 || parsedTimeout > 300) {
      errs.timeoutSec = "Must be between 1 and 300 seconds.";
    }

    setErrors(errs);
    if (Object.keys(errs).length > 0) return;

    const created = await mockApi.addMcpServer({
      name: name.trim(),
      transport,
      endpoint: endpoint.trim(),
      args: argsText
        .split(/\s+/)
        .map((s) => s.trim())
        .filter(Boolean),
      timeoutSec: parsedTimeout,
    });
    setData((prev) => [...prev, created]);
    setAddOpen(false);
    setName("");
    setArgsText("");
    notify(`Added MCP server "${created.name}" (preview).`);
  };

  return (
    <div className="page-stack">
      <PreviewBanner />

      <div className="toolbar-row">
        <p className="text-muted-sm">
          Connect external Model Context Protocol servers with allowlisted stdio or SSRF-guarded
          HTTPS transports.
        </p>
        <button type="button" className="btn btn-primary" onClick={() => setAddOpen(true)}>
          <PlusIcon />
          <span>Add MCP Server</span>
        </button>
      </div>

      {state.status === "loading" ? (
        <div className="grouped-card">
          <LoadingState label="Loading MCP servers…" />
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
            title="No MCP servers configured"
            description="Register a stdio or HTTPS MCP server to expose validated tools to agents."
            actionLabel="Add MCP Server"
            onAction={() => setAddOpen(true)}
          />
        </div>
      ) : null}

      {state.status === "success" ? (
        <div className="grouped-card">
          <ul className="grouped-list">
            {state.data.map((server) => {
              const busy = busyId === server.id;
              const tone =
                server.status === "connected"
                  ? "ok"
                  : server.status === "error"
                    ? "error"
                    : "muted";
              return (
                <li key={server.id} className="agent-row">
                  <div className="agent-row-info">
                    <div className="agent-row-title-line">
                      <span className="row-title">{server.name}</span>
                      <StatusBadge label={server.status} tone={tone} />
                    </div>
                    <div className="agent-row-meta">
                      <span className="mono">{server.transport}</span>
                      <span>·</span>
                      <span className="mono">
                        {server.endpoint} {server.args.join(" ")}
                      </span>
                    </div>
                    <div className="agent-row-meta">
                      <span>{server.tools.length} tools</span>
                      <span>·</span>
                      <span>Timeout {server.timeoutSec}s</span>
                      {server.lastSyncedAt ? (
                        <>
                          <span>·</span>
                          <span>Synced {formatRelativeTime(server.lastSyncedAt)}</span>
                        </>
                      ) : null}
                    </div>
                  </div>

                  <div className="action-group">
                    {server.status === "connected" ? (
                      <>
                        <button
                          type="button"
                          className="btn btn-secondary btn-compact"
                          disabled={busy}
                          onClick={() => runAction(server, "sync")}
                        >
                          <RefreshIcon />
                          <span>Sync Tools</span>
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary btn-compact"
                          disabled={busy}
                          onClick={() => runAction(server, "disconnect")}
                        >
                          Disconnect
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-primary btn-compact"
                        disabled={busy}
                        onClick={() => runAction(server, "connect")}
                      >
                        Connect
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn btn-secondary btn-compact"
                      onClick={() => setInspectTarget(server)}
                    >
                      Tools
                    </button>
                    <button
                      type="button"
                      className="icon-btn"
                      disabled={busy}
                      aria-label={`Remove ${server.name}`}
                      onClick={() => handleDelete(server)}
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
        open={Boolean(inspectTarget)}
        title={`Tools — ${inspectTarget?.name ?? ""}`}
        description="Registered MCP tool definitions (default-deny until granted per agent)."
        onClose={() => setInspectTarget(null)}
      >
        {inspectTarget && inspectTarget.tools.length === 0 ? (
          <p className="text-muted-sm">No tools synced yet. Connect and click Sync Tools.</p>
        ) : (
          <div className="grouped-card">
            <ul className="grouped-list">
              {inspectTarget?.tools.map((tool) => (
                <li key={tool.name} className="grouped-row">
                  <div className="row-main">
                    <span className="row-title mono">{tool.name}</span>
                    <span className="row-sub">{tool.description}</span>
                    <span className="row-sub mono">
                      Params: {tool.inputParams.length > 0 ? tool.inputParams.join(", ") : "none"}
                    </span>
                  </div>
                  <StatusBadge
                    label={tool.riskLevel}
                    tone={tool.riskLevel === "high" ? "error" : tool.riskLevel === "medium" ? "warning" : "muted"}
                  />
                </li>
              ))}
            </ul>
          </div>
        )}
      </Modal>

      <Modal
        open={addOpen}
        title="Add MCP Server"
        description="No shell strings are accepted; stdio commands must match the server allowlist."
        onClose={() => setAddOpen(false)}
        footer={
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setAddOpen(false)}>
              Cancel
            </button>
            <button type="submit" form="add-mcp-form" className="btn btn-primary">
              Add Server
            </button>
          </>
        }
      >
        <form id="add-mcp-form" className="form-stack" onSubmit={handleAdd} noValidate>
          <FormField id="mcp-name" label="Server Name" error={errors.name}>
            <input
              id="mcp-name"
              type="text"
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., Workspace Search"
            />
          </FormField>
          <FormField id="mcp-transport" label="Transport">
            <select
              id="mcp-transport"
              className="input"
              value={transport}
              onChange={(e) => {
                const next = e.target.value as "stdio" | "http";
                setTransport(next);
                setEndpoint(next === "stdio" ? "python" : "https://");
              }}
            >
              <option value="stdio">stdio (allowlisted executable)</option>
              <option value="http">http (HTTPS only)</option>
            </select>
          </FormField>
          <FormField
            id="mcp-endpoint"
            label={transport === "stdio" ? "Executable" : "HTTPS URL"}
            error={errors.endpoint}
          >
            <input
              id="mcp-endpoint"
              type="text"
              className="input mono"
              value={endpoint}
              onChange={(e) => setEndpoint(e.target.value)}
            />
          </FormField>
          {transport === "stdio" ? (
            <FormField
              id="mcp-args"
              label="Arguments (space-separated argv)"
              error={errors.args}
            >
              <input
                id="mcp-args"
                type="text"
                className="input mono"
                value={argsText}
                onChange={(e) => setArgsText(e.target.value)}
                placeholder="-m my_mcp_server"
              />
            </FormField>
          ) : null}
          <FormField id="mcp-timeout" label="Timeout (sec)" error={errors.timeoutSec}>
            <input
              id="mcp-timeout"
              type="number"
              className="input"
              value={timeoutSec}
              onChange={(e) => setTimeoutSec(e.target.value)}
            />
          </FormField>
        </form>
      </Modal>
    </div>
  );
}
