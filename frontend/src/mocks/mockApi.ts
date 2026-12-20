/**
 * ISOLATED PREVIEW MOCK API LAYER.
 *
 * Strictly separated from production backend API modules in `src/api/`.
 * Used during Phase 2 UI development for endpoints not yet implemented on the
 * FastAPI backend. Nothing here makes real network requests or stores secrets
 * in browser storage.
 */

import type {
  AgentInput,
  AgentLifecycleState,
  AgentRecord,
  ApiTokenRecord,
  AuditEntry,
  BackupRecord,
  ConsoleMessage,
  LogEntry,
  McpServerInput,
  McpServerRecord,
  PluginRecord,
  ProviderConfig,
  ProviderInput,
  RuntimeSettings,
  SystemOverviewData,
} from "../types/domain";
import { createSeedState, type PreviewSeedState } from "./seedData";

let state: PreviewSeedState = createSeedState();
let nextLogId = 106;
let nextAuditId = 205;

const wait = (ms = 140): Promise<void> =>
  new Promise((resolve) => {
    setTimeout(resolve, ms);
  });

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

const nowIso = (): string => new Date().toISOString();

const makeId = (prefix: string): string =>
  `${prefix}-${Math.random().toString(36).slice(2, 10)}`;

function appendLog(
  level: LogEntry["level"],
  category: LogEntry["category"],
  source: string,
  message: string,
  agent: Pick<AgentRecord, "id" | "name"> | null = null,
): void {
  state.logs.unshift({
    id: nextLogId++,
    level,
    category,
    agentId: agent?.id ?? null,
    agentName: agent?.name ?? null,
    source,
    message,
    createdAt: nowIso(),
  });
}

function appendAudit(
  action: string,
  target: string,
  outcome: AuditEntry["outcome"] = "success",
): void {
  state.audit.unshift({
    id: nextAuditId++,
    actor: "admin (preview)",
    action,
    target,
    outcome,
    ipAddress: "127.0.0.1",
    createdAt: nowIso(),
  });
}

export const mockApi = {
  async resetPreviewData(): Promise<void> {
    await wait(80);
    state = createSeedState();
    nextLogId = 106;
    nextAuditId = 205;
  },

  // --- Agents ---
  async listAgents(): Promise<AgentRecord[]> {
    await wait();
    return clone(state.agents);
  },

  async getAgent(agentId: string): Promise<AgentRecord> {
    await wait();
    const found = state.agents.find((a) => a.id === agentId);
    if (!found) {
      throw new Error("Agent not found.");
    }
    return clone(found);
  },

  async createAgent(input: AgentInput): Promise<AgentRecord> {
    await wait();
    if (state.agents.some((a) => a.slug === input.slug)) {
      throw new Error(`An agent with slug "${input.slug}" already exists.`);
    }
    const id = makeId("agent");
    const ts = nowIso();
    const record: AgentRecord = {
      id,
      slug: input.slug,
      name: input.name,
      description: input.description,
      providerId: input.providerId,
      model: input.model,
      systemPrompt: input.systemPrompt,
      lifecycleState: "created",
      desiredState: "stopped",
      restartPolicy: input.restartPolicy,
      maxRestarts: input.maxRestarts,
      heartbeatIntervalSec: input.heartbeatIntervalSec,
      maxConcurrentRuns: input.maxConcurrentRuns,
      workspaceDir: `workspaces/agents/${id}`,
      parameters: clone(input.parameters),
      lastError: null,
      activeProcess: null,
      permissions: [
        {
          id: makeId("perm"),
          scopeType: "tool",
          resourceId: "workspace.read_file",
          label: "workspace.read_file",
          action: "invoke",
          allowed: true,
        },
        {
          id: makeId("perm"),
          scopeType: "tool",
          resourceId: "workspace.write_file",
          label: "workspace.write_file",
          action: "invoke",
          allowed: false,
        },
      ],
      createdAt: ts,
      updatedAt: ts,
    };
    state.agents.unshift(record);
    appendLog("info", "agent", "agent.service", `Created agent "${record.name}".`, record);
    appendAudit("agent.created", record.id);
    return clone(record);
  },

  async updateAgent(agentId: string, input: AgentInput): Promise<AgentRecord> {
    await wait();
    const idx = state.agents.findIndex((a) => a.id === agentId);
    const current = state.agents[idx];
    if (!current) throw new Error("Agent not found.");
    if (state.agents.some((a) => a.slug === input.slug && a.id !== agentId)) {
      throw new Error(`Slug "${input.slug}" is already used by another agent.`);
    }
    const updated: AgentRecord = {
      ...current,
      ...input,
      parameters: clone(input.parameters),
      updatedAt: nowIso(),
    };
    state.agents[idx] = updated;
    appendLog("info", "agent", "agent.service", `Updated config for "${updated.name}".`, updated);
    appendAudit("agent.updated", updated.id);
    return clone(updated);
  },

  async transitionAgent(
    agentId: string,
    action: "start" | "stop" | "restart" | "disable" | "enable",
  ): Promise<AgentRecord> {
    await wait(180);
    const agent = state.agents.find((a) => a.id === agentId);
    if (!agent) throw new Error("Agent not found.");

    const now = nowIso();
    let nextState: AgentLifecycleState = agent.lifecycleState;

    if (action === "start" || action === "restart") {
      if (agent.lifecycleState === "disabled") {
        throw new Error("Enable this agent before starting it.");
      }
      nextState = "running";
      agent.desiredState = "running";
      agent.lastError = null;
      agent.activeProcess = {
        id: makeId("proc"),
        pid: Math.floor(15000 + Math.random() * 9000),
        status: "running",
        startedAt: now,
        lastHeartbeatAt: now,
        restartAttempt: action === "restart" ? (agent.activeProcess?.restartAttempt ?? 0) + 1 : 0,
        rssBytes: Math.floor((34 + Math.random() * 14) * 1_000_000),
        cpuPercent: Number((1.1 + Math.random() * 2.5).toFixed(1)),
      };
    } else if (action === "stop") {
      nextState = "stopped";
      agent.desiredState = "stopped";
      agent.activeProcess = null;
    } else if (action === "disable") {
      nextState = "disabled";
      agent.desiredState = "disabled";
      agent.activeProcess = null;
    } else if (action === "enable") {
      nextState = "stopped";
      agent.desiredState = "stopped";
    }

    agent.lifecycleState = nextState;
    agent.updatedAt = now;
    appendLog("info", "supervisor", "supervisor.lifecycle", `Agent "${agent.name}" ${action} -> ${nextState}.`, agent);
    appendAudit(`agent.${action}`, agent.id);
    return clone(agent);
  },

  async deleteAgent(agentId: string): Promise<void> {
    await wait();
    const agent = state.agents.find((a) => a.id === agentId);
    if (!agent) throw new Error("Agent not found.");
    if (agent.lifecycleState === "running") {
      throw new Error("Stop the agent before deleting it.");
    }
    state.agents = state.agents.filter((a) => a.id !== agentId);
    appendLog("warning", "agent", "agent.service", `Deleted agent "${agent.name}".`);
    appendAudit("agent.deleted", agentId);
  },

  async toggleAgentPermission(agentId: string, permissionId: string): Promise<AgentRecord> {
    await wait(80);
    const agent = state.agents.find((a) => a.id === agentId);
    if (!agent) throw new Error("Agent not found.");
    const perm = agent.permissions.find((p) => p.id === permissionId);
    if (!perm) throw new Error("Permission not found.");
    perm.allowed = !perm.allowed;
    agent.updatedAt = nowIso();
    appendAudit("agent.permissions_updated", `${agent.id}:${perm.resourceId}`);
    return clone(agent);
  },

  // --- Providers ---
  async listProviders(): Promise<ProviderConfig[]> {
    await wait();
    return clone(state.providers);
  },

  async saveProvider(input: ProviderInput, providerId?: string): Promise<ProviderConfig> {
    await wait();
    if (providerId) {
      const idx = state.providers.findIndex((p) => p.id === providerId);
      const current = state.providers[idx];
      if (!current) throw new Error("Provider not found.");
      const updated: ProviderConfig = { ...current, ...input, updatedAt: nowIso() };
      state.providers[idx] = updated;
      appendAudit("provider.updated", updated.id);
      return clone(updated);
    }
    const created: ProviderConfig = {
      id: makeId("prov"),
      ...input,
      hasSecret: false,
      maskedHint: null,
      lastTestStatus: "untested",
      lastTestLatencyMs: null,
      lastTestError: null,
      models:
        input.defaultModel.trim().length > 0 ? [input.defaultModel.trim()] : [],
      updatedAt: nowIso(),
    };
    state.providers.push(created);
    appendAudit("provider.created", created.id);
    return clone(created);
  },

  async rotateProviderSecret(providerId: string, secretValue: string): Promise<ProviderConfig> {
    await wait(120);
    const provider = state.providers.find((p) => p.id === providerId);
    if (!provider) throw new Error("Provider not found.");
    const tail = secretValue.trim().slice(-4);
    // Intentionally discard the plaintext secret — retain only a masked hint in preview state.
    provider.hasSecret = true;
    provider.maskedHint = `••••${tail}`;
    provider.updatedAt = nowIso();
    appendAudit("provider.secret_rotated", provider.id);
    appendLog("info", "provider", "vault.preview", `Rotated masked key hint for ${provider.name} (not stored).`);
    return clone(provider);
  },

  async deleteProviderSecret(providerId: string): Promise<ProviderConfig> {
    await wait(100);
    const provider = state.providers.find((p) => p.id === providerId);
    if (!provider) throw new Error("Provider not found.");
    provider.hasSecret = false;
    provider.maskedHint = null;
    provider.lastTestStatus = "untested";
    provider.lastTestLatencyMs = null;
    provider.updatedAt = nowIso();
    appendAudit("provider.secret_deleted", provider.id);
    return clone(provider);
  },

  async testProvider(providerId: string): Promise<ProviderConfig> {
    await wait(320);
    const provider = state.providers.find((p) => p.id === providerId);
    if (!provider) throw new Error("Provider not found.");
    if (provider.planned) {
      throw new Error("Local llama.cpp integration is planned for Milestone M10.");
    }
    if (!provider.hasSecret) {
      provider.lastTestStatus = "error";
      provider.lastTestLatencyMs = null;
      provider.lastTestError = "No API key configured for this provider.";
    } else {
      provider.lastTestStatus = "ok";
      provider.lastTestLatencyMs = Math.floor(150 + Math.random() * 220);
      provider.lastTestError = null;
    }
    provider.updatedAt = nowIso();
    appendLog(
      provider.lastTestStatus === "ok" ? "info" : "warning",
      "provider",
      "gateway.probe",
      `Preview probe for ${provider.name}: ${provider.lastTestStatus}.`,
    );
    return clone(provider);
  },

  // --- Plugins ---
  async listPlugins(): Promise<PluginRecord[]> {
    await wait();
    return clone(state.plugins);
  },

  async discoverPlugins(): Promise<PluginRecord[]> {
    await wait(220);
    appendLog("info", "plugin", "plugin.loader", "Scanned preview plugin directory; all manifests up to date.");
    return clone(state.plugins);
  },

  async updatePluginAction(
    pluginId: string,
    action: "enable" | "disable" | "reload",
  ): Promise<PluginRecord> {
    await wait(140);
    const plugin = state.plugins.find((p) => p.id === pluginId);
    if (!plugin) throw new Error("Plugin not found.");
    if (action === "enable") {
      plugin.enabled = true;
      plugin.status = "loaded";
    } else if (action === "disable") {
      plugin.enabled = false;
      plugin.status = "disabled";
    } else if (plugin.enabled) {
      plugin.status = "loaded";
    }
    plugin.updatedAt = nowIso();
    appendAudit(`plugin.${action}`, plugin.id);
    return clone(plugin);
  },

  async deletePlugin(pluginId: string): Promise<void> {
    await wait();
    state.plugins = state.plugins.filter((p) => p.id !== pluginId);
    appendAudit("plugin.deleted", pluginId);
  },

  // --- MCP ---
  async listMcpServers(): Promise<McpServerRecord[]> {
    await wait();
    return clone(state.mcpServers);
  },

  async addMcpServer(input: McpServerInput): Promise<McpServerRecord> {
    await wait();
    const record: McpServerRecord = {
      id: makeId("mcp"),
      ...input,
      enabled: false,
      status: "disconnected",
      lastError: null,
      lastSyncedAt: null,
      tools: [],
    };
    state.mcpServers.push(record);
    appendAudit("mcp.created", record.id);
    return clone(record);
  },

  async mcpAction(
    serverId: string,
    action: "connect" | "disconnect" | "sync",
  ): Promise<McpServerRecord> {
    await wait(220);
    const server = state.mcpServers.find((s) => s.id === serverId);
    if (!server) throw new Error("MCP server not found.");
    if (action === "connect") {
      server.enabled = true;
      server.status = "connected";
      server.lastError = null;
    } else if (action === "disconnect") {
      server.enabled = false;
      server.status = "disconnected";
    } else {
      if (server.status !== "connected") {
        throw new Error("Connect the MCP server before syncing tools.");
      }
      server.lastSyncedAt = nowIso();
      if (server.tools.length === 0) {
        server.tools.push({
          name: `mcp.${server.name.toLowerCase().replace(/[^a-z0-9]+/g, "_")}.ping`,
          description: "Simulated health probe tool returned during preview sync.",
          riskLevel: "low",
          inputParams: [],
        });
      }
    }
    appendAudit(`mcp.${action}`, server.id);
    return clone(server);
  },

  async deleteMcpServer(serverId: string): Promise<void> {
    await wait();
    state.mcpServers = state.mcpServers.filter((s) => s.id !== serverId);
    appendAudit("mcp.deleted", serverId);
  },

  // --- Console ---
  async listMessages(agentId: string): Promise<ConsoleMessage[]> {
    await wait(80);
    return clone(state.messages.filter((m) => m.agentId === agentId));
  },

  async clearMessages(agentId: string): Promise<void> {
    await wait(60);
    state.messages = state.messages.filter((m) => m.agentId !== agentId);
  },

  appendMessage(message: ConsoleMessage): void {
    state.messages.push(clone(message));
  },

  // --- Logs & Audit ---
  async listLogs(): Promise<LogEntry[]> {
    await wait();
    return clone(state.logs);
  },

  async listAudit(): Promise<AuditEntry[]> {
    await wait();
    return clone(state.audit);
  },

  // --- System ---
  async getSystemOverview(): Promise<SystemOverviewData> {
    await wait();
    const runningAgents = state.agents.filter((a) => a.lifecycleState === "running").length;
    return clone({
      ...state.system,
      latest: {
        ...state.system.latest,
        timestamp: nowIso(),
        runningAgents,
      },
    });
  },

  // --- Settings, Tokens & Backups ---
  async getSettingsBundle(): Promise<{
    settings: RuntimeSettings;
    tokens: ApiTokenRecord[];
    backups: BackupRecord[];
  }> {
    await wait();
    return clone({
      settings: state.settings,
      tokens: state.tokens,
      backups: state.backups,
    });
  },

  async updateSettings(next: RuntimeSettings): Promise<RuntimeSettings> {
    await wait(120);
    state.settings = clone(next);
    appendAudit("settings.updated", "system");
    return clone(state.settings);
  },

  async createPreviewToken(name: string, scopes: string[]): Promise<{
    record: ApiTokenRecord;
    oncePreviewValue: string;
  }> {
    await wait(100);
    const random = Math.random().toString(36).slice(2, 10);
    const record: ApiTokenRecord = {
      id: makeId("tok"),
      name,
      prefix: `tao_${random.slice(0, 4)}`,
      scopes,
      createdAt: nowIso(),
      lastUsedAt: null,
    };
    state.tokens.unshift(record);
    appendAudit("api_token.created", record.id);
    return {
      record: clone(record),
      oncePreviewValue: `tao_preview_${random}_not_a_real_secret`,
    };
  },

  async revokeToken(tokenId: string): Promise<void> {
    await wait(80);
    state.tokens = state.tokens.filter((t) => t.id !== tokenId);
    appendAudit("api_token.revoked", tokenId);
  },

  async triggerBackup(): Promise<BackupRecord> {
    await wait(240);
    const record: BackupRecord = {
      id: makeId("bak"),
      filename: `termux-ai-os-${nowIso().slice(0, 10)}-${Math.floor(Math.random() * 90 + 10)}.db`,
      sizeKb: 4920 + state.agents.length * 12,
      integrityOk: true,
      createdAt: nowIso(),
    };
    state.backups.unshift(record);
    appendAudit("system.backup_created", record.id);
    return clone(record);
  },
};
