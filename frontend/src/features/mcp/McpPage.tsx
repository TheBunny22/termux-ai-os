import { useCallback, useState, type FormEvent } from "react";
import {
  extensionsApi,
  type BackendMcpServer,
  type BackendTool,
} from "../../api/modules/controlPlane";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { FormField } from "../../components/ui/FormField";
import { PlusIcon, ShieldIcon, TrashIcon } from "../../components/ui/Icons";
import { Modal } from "../../components/ui/Modal";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";

const ALLOWED_STDIO_COMMANDS = new Set(["python", "python3", "node"]);

export function McpPage() {
  const loader = useCallback(() => extensionsApi.listMcpServers(), []);
  const isEmpty = useCallback((list: BackendMcpServer[]) => list.length === 0, []);
  const { state, reload, setData } = useAsyncResource(loader, isEmpty);
  const { notify } = useToast();

  const [addOpen, setAddOpen] = useState(false);
  const [name, setName] = useState("");
  const [transport, setTransport] = useState<"stdio" | "http">("stdio");
  const [endpoint, setEndpoint] = useState("python");
  const [argsText, setArgsText] = useState("");
  const [timeoutSec, setTimeoutSec] = useState("30");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);

  const [secretTarget, setSecretTarget] = useState<BackendMcpServer | null>(null);
  const [tokenInput, setTokenInput] = useState("");
  const [toolsTarget, setToolsTarget] = useState<BackendMcpServer | null>(null);
  const [syncedTools, setSyncedTools] = useState<BackendTool[] | null>(null);

  const handleDelete = async (serverId: string, serverName: string) => {
    setBusyId(serverId);
    try {
      await extensionsApi.deleteMcpServer(serverId);
      setData((prev) => prev.filter((s) => s.id !== serverId));
      notify(`Removed MCP server "${serverName}".`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Delete failed.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleConnect = async (server: BackendMcpServer) => {
    setBusyId(server.id);
    try {
      const res = await extensionsApi.connectMcp(server.id);
      setData((prev) => prev.map((s) => (s.id === res.server.id ? res.server : s)));
      notify(`Connected "${server.name}" (${res.synced_tools.length} tool(s) synced).`);
    } catch (error) {
      await reload();
      notify(error instanceof Error ? error.message : "Connection failed.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleDisconnect = async (server: BackendMcpServer) => {
    setBusyId(server.id);
    try {
      const updated = await extensionsApi.disconnectMcp(server.id);
      setData((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      notify(`Disconnected "${server.name}".`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Disconnect failed.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleInspectTools = async (server: BackendMcpServer) => {
    setToolsTarget(server);
    setSyncedTools(null);
    try {
      const tools = await extensionsApi.listMcpTools(server.id);
      setSyncedTools(tools);
    } catch (error) {
      setSyncedTools([]);
      notify(error instanceof Error ? error.message : "Failed to load tools.", "error");
    }
  };

  const handleSaveSecret = async (event: FormEvent) => {
    event.preventDefault();
    if (!secretTarget || !tokenInput.trim()) return;
    setBusyId(secretTarget.id);
    try {
      const status = await extensionsApi.setMcpSecret(secretTarget.id, tokenInput.trim());
      notify(`Saved encrypted Bearer token (${status.hint ?? "configured"}).`);
      setTokenInput("");
      setSecretTarget(null);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Failed to store token.", "error");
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
        if (new URL(endpoint.trim()).protocol !== "https:") {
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

    try {
      const created = await extensionsApi.createMcpServer({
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
      notify(`Registered MCP server "${created.name}" in SQLite.`);
    } catch (error) {
      setErrors({ form: error instanceof Error ? error.message : "Failed to register server." });
    }
  };

  return (
    <div className="page-stack" style={{ minWidth: 0 }}>
      <div className="trust-notice" role="note" style={{ minWidth: 0 }}>
        <ShieldIcon />
        <span style={{ minWidth: 0 }}>
          MCP auth tokens are encrypted backend-side in memory (write-only, never returned).
          Synced tools remain blocked until explicitly assigned to an agent.
        </span>
      </div>

      <div className="toolbar-row" style={{ minWidth: 0, flexWrap: "wrap", gap: "0.75rem" }}>
        <p className="text-muted-sm" style={{ minWidth: 0 }}>
          Executable allowlists (stdio) and SSRF validation (https) are enforced server-side.
        </p>
        <button type="button" className="btn btn-primary" onClick={() => setAddOpen(true)}>
          <PlusIcon />
          <span>Add MCP Server</span>
        </button>
      </div>

      {state.status === "loading" ? (
        <div className="grouped-card">
          <LoadingState label="Loading MCP servers from SQLite…" />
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
            title="No MCP servers registered"
            description="Add an allowlisted stdio or HTTPS MCP server to connect and synchronize tools."
            actionLabel="Add MCP Server"
            onAction={() => setAddOpen(true)}
          />
        </div>
      ) : null}

      {state.status === "success" ? (
        <div className="grouped-card">
          <ul className="grouped-list">
            {state.data.map((server) => (
              <li key={server.id} className="agent-row" style={{ minWidth: 0 }}>
                <div className="agent-row-info" style={{ minWidth: 0 }}>
                  <div className="agent-row-title-line" style={{ minWidth: 0, flexWrap: "wrap" }}>
                    <span className="row-title" style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                      {server.name}
                    </span>
                    <StatusBadge
                      label={server.status}
                      tone={
                        server.status === "connected"
                          ? "ok"
                          : server.status === "error"
                            ? "error"
                            : "muted"
                      }
                    />
                  </div>
                  <div className="agent-row-meta" style={{ minWidth: 0, flexWrap: "wrap" }}>
                    <span className="mono">{server.transport}</span>
                    <span>·</span>
                    <span className="mono" style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                      {server.endpoint} {server.args.join(" ")}
                    </span>
                    <span>·</span>
                    <span>Timeout {server.timeout_sec}s</span>
                  </div>
                  {server.last_error ? (
                    <p className="field-error" role="alert">
                      {server.last_error}
                    </p>
                  ) : null}
                </div>
                <div className="action-group" style={{ flexWrap: "wrap" }}>
                  {server.status === "connected" ? (
                    <>
                      <button
                        type="button"
                        className="btn btn-secondary btn-compact"
                        disabled={busyId === server.id}
                        onClick={() => handleConnect(server)}
                      >
                        Sync Tools
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary btn-compact"
                        disabled={busyId === server.id}
                        onClick={() => handleDisconnect(server)}
                      >
                        Disconnect
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-primary btn-compact"
                      disabled={busyId === server.id}
                      onClick={() => handleConnect(server)}
                    >
                      Connect
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-secondary btn-compact"
                    onClick={() => handleInspectTools(server)}
                  >
                    Tools
                  </button>
                  {server.transport === "http" ? (
                    <button
                      type="button"
                      className="btn btn-secondary btn-compact"
                      onClick={() => setSecretTarget(server)}
                    >
                      Set Token
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className="icon-btn"
                    disabled={busyId === server.id}
                    aria-label={`Remove ${server.name}`}
                    onClick={() => handleDelete(server.id, server.name)}
                  >
                    <TrashIcon />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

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
          {errors.form ? <p className="field-error">{errors.form}</p> : null}
          <FormField id="mcp-name" label="Server Name" error={errors.name}>
            <input
              id="mcp-name"
              type="text"
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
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
            <FormField id="mcp-args" label="Arguments (space-separated argv)" error={errors.args}>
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
              inputMode="numeric"
              min={1}
              max={300}
              className="input"
              value={timeoutSec}
              onChange={(e) => setTimeoutSec(e.target.value)}
            />
          </FormField>
        </form>
      </Modal>

      <Modal
        open={Boolean(secretTarget)}
        title={`Bearer Token — ${secretTarget?.name ?? ""}`}
        description="Write-only secret stored encrypted in backend memory; never displayed again."
        onClose={() => {
          setSecretTarget(null);
          setTokenInput("");
        }}
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                setSecretTarget(null);
                setTokenInput("");
              }}
            >
              Cancel
            </button>
            <button
              type="submit"
              form="mcp-secret-form"
              className="btn btn-primary"
              disabled={!tokenInput.trim() || busyId === secretTarget?.id}
            >
              Save Token
            </button>
          </>
        }
      >
        <form id="mcp-secret-form" className="form-stack" onSubmit={handleSaveSecret}>
          <FormField id="mcp-token" label="Bearer Token">
            <input
              id="mcp-token"
              type="password"
              className="input mono"
              autoComplete="off"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder="Paste MCP Bearer token"
            />
          </FormField>
        </form>
      </Modal>

      <Modal
        open={Boolean(toolsTarget)}
        title={`Synced Tools — ${toolsTarget?.name ?? ""}`}
        description="Assign this MCP server and specific tools to an agent in Agent Details."
        onClose={() => setToolsTarget(null)}
        footer={
          <button type="button" className="btn btn-secondary" onClick={() => setToolsTarget(null)}>
            Close
          </button>
        }
      >
        {syncedTools === null ? (
          <LoadingState label="Loading synced tools…" />
        ) : syncedTools.length === 0 ? (
          <p className="text-muted-sm">No tools synced yet. Click Connect or Sync Tools.</p>
        ) : (
          <ul className="grouped-list">
            {syncedTools.map((tool) => (
              <li key={tool.id} className="grouped-row">
                <div className="row-main" style={{ minWidth: 0 }}>
                  <span className="row-title mono" style={{ overflowWrap: "anywhere" }}>
                    {tool.name}
                  </span>
                  <span className="row-sub" style={{ overflowWrap: "anywhere" }}>
                    {tool.description}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Modal>
    </div>
  );
}
