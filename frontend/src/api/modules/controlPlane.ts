import { apiDelete, apiGet, apiPatch, apiPost, apiPut, setCsrfToken } from "../http";
import type {
  AgentInput,
  AgentLifecycleState,
  ApiTokenRecord,
  AuditEntry,
  BackupRecord,
  LogEntry,
  McpServerInput,
  PluginRecord,
  ProviderConfig,
  ProviderInput,
  ProviderOptions,
  ProviderType,
  RestartPolicy,
  RuntimeSettings,
} from "../../types/domain";

export interface AuthUser {
  id: string;
  username: string;
  role: "admin" | "operator" | "viewer";
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface AuthSessionPayload {
  user: AuthUser;
  csrf_token: string | null;
  auth_type: string;
}

export interface BackendProcess {
  id: string;
  agent_id: string;
  pid: number | null;
  status: string;
  started_at: string;
  exited_at: string | null;
  exit_code: number | null;
  stop_reason: string | null;
  restart_attempt: number;
  last_heartbeat_at: string | null;
  rss_bytes: number | null;
  cpu_percent: number | null;
}

export interface BackendAgent {
  id: string;
  slug: string;
  name: string;
  description: string;
  provider_id: string | null;
  model: string;
  system_prompt: string;
  lifecycle_state: AgentLifecycleState;
  desired_state: "running" | "stopped" | "disabled";
  restart_policy: RestartPolicy;
  max_restarts: number;
  heartbeat_interval_sec: number;
  max_concurrent_runs: number;
  workspace_dir: string;
  parameters: { temperature: number; max_tokens: number };
  last_error: string | null;
  active_process: BackendProcess | null;
  created_at: string;
  updated_at: string;
}

export interface BackendPermission {
  id: string;
  agent_id: string;
  scope_type: "tool" | "plugin" | "mcp_server" | "workspace_path";
  resource_id: string;
  action: "invoke" | "read" | "write";
  allowed: boolean;
  created_at: string;
}

interface BackendProvider {
  id: string;
  name: string;
  provider_type: ProviderType;
  base_url: string;
  default_model: string | null;
  enabled: boolean;
  options?: ProviderOptions;
  has_secret: boolean;
  masked_hint: string | null;
  last_test_status: "untested" | "ok" | "error";
  last_test_error: string | null;
  updated_at: string;
}

interface BackendPlugin {
  id: string;
  name: string;
  version: string;
  description: string;
  entrypoint: string;
  integrity_hash: string;
  requested_permissions: string[];
  status: "discovered" | "loaded" | "disabled" | "error";
  enabled: boolean;
  last_error: string | null;
  updated_at: string;
}

export interface BackendMcpServer {
  id: string;
  name: string;
  transport: "stdio" | "http";
  endpoint: string;
  args: string[];
  /** Names of the variables a stdio server gets. The values are in `secrets`, masked. */
  env_keys: string[];
  secrets: Record<string, string>;
  timeout_sec: number;
  enabled: boolean;
  status: "disconnected" | "connecting" | "connected" | "error";
  last_error: string | null;
  last_synced_at: string | null;
}

export interface BackendMcpSyncResult {
  server: BackendMcpServer;
  synced_tools: string[];
}

export interface BackendMcpSecretStatus {
  server_id: string;
  configured: boolean;
  hint: string | null;
}

export interface BackendToolInvocation {
  tool_name: string;
  status: "ok" | "error" | "timed_out";
  output: string;
  truncated: boolean;
  duration_ms: number;
  error_code: string | null;
  error_message: string | null;
}

export interface BackendTool {
  id: string;
  source_type: "builtin" | "plugin" | "mcp";
  source_id: string | null;
  name: string;
  description: string;
  permission_scope: string;
  risk_level: "low" | "medium" | "high";
  enabled: boolean;
  /** False while its plugin or MCP server is not loaded. */
  available: boolean;
  timeout_sec: number;
  max_output_bytes: number;
}

interface BackendLog {
  id: number;
  level: LogEntry["level"];
  category: LogEntry["category"];
  agent_id: string | null;
  source: string;
  message: string;
  created_at: string;
}

interface BackendAudit {
  id: number;
  actor_type: string;
  actor_id: string | null;
  action: string;
  target_type: string;
  target_id: string | null;
  outcome: AuditEntry["outcome"];
  ip_address: string | null;
  created_at: string;
}

export interface BackendOverview {
  agents_total: number;
  agents_running: number;
  agents_error: number;
  providers_total: number;
  providers_configured: number;
  plugins_total: number;
  plugins_enabled: number;
  mcp_servers_total: number;
  mcp_servers_connected: number;
  tools_total: number;
  recent_logs: BackendLog[];
}

export interface BackendSystemInfo {
  service: string;
  environment: string;
  platform: string;
  python_version: string;
  termux_detected: boolean;
  sqlite_size_bytes: number;
  bind_host: string;
  bind_port: number;
  runtime_execution_implemented: boolean;
}

export interface BackendSystemMetrics {
  sqlite_size_bytes: number;
  agents_total: number;
  agents_running: number;
  active_runs: number;
  memory_total_bytes: number | null;
  memory_used_bytes: number | null;
  process_rss_bytes: number | null;
  load_average_1m: number | null;
  disk_total_bytes: number | null;
  disk_used_bytes: number | null;
  collected_at: string;
}

export interface BackendBackupRestoreResult {
  restored_from: string;
  safety_backup: string;
  integrity_ok: boolean;
  restored_at: string;
}

interface BackendSettings {
  max_running_agents: number;
  log_retention_days: number;
  default_restart_policy: RestartPolicy;
  session_idle_minutes: number;
  daily_token_limit: number;
  web_search_provider: RuntimeSettings["webSearchProvider"];
  web_search_base_url: string;
}

const mapSettings = (s: BackendSettings): RuntimeSettings => ({
  maxRunningAgents: s.max_running_agents,
  logRetentionDays: s.log_retention_days,
  defaultRestartPolicy: s.default_restart_policy,
  sessionIdleMinutes: s.session_idle_minutes,
  dailyTokenLimit: s.daily_token_limit,
  webSearchProvider: s.web_search_provider,
  webSearchBaseUrl: s.web_search_base_url,
});

export type SearchSecretName = "tavily" | "brave" | "github";

export interface SearchSecret {
  name: SearchSecretName;
  hint: string | null;
}

interface BackendToken {
  id: string;
  name: string;
  token_prefix: string;
  scopes: string[];
  last_used_at: string | null;
  created_at: string;
}

const mapProvider = (p: BackendProvider): ProviderConfig => ({
  id: p.id,
  name: p.name,
  providerType: p.provider_type,
  baseUrl: p.base_url,
  defaultModel: p.default_model ?? "",
  enabled: p.enabled,
  hasSecret: p.has_secret,
  maskedHint: p.masked_hint,
  lastTestStatus: p.last_test_status,
  lastTestLatencyMs: null,
  lastTestError: p.last_test_error,
  planned: p.provider_type === "llamacpp",
  options: p.options ?? {},
  models: [
    ...(p.default_model ? [p.default_model] : []),
    ...((p.options?.manual_models ?? []).map((m) => m.id)),
  ],
  updatedAt: p.updated_at,
});

const mapPlugin = (p: BackendPlugin): PluginRecord => ({
  id: p.id,
  name: p.name,
  version: p.version,
  description: p.description,
  entrypoint: p.entrypoint,
  integrityHash: p.integrity_hash,
  requestedPermissions: p.requested_permissions,
  status: p.status,
  enabled: p.enabled,
  toolCount: 0,
  lastError: p.last_error,
  updatedAt: p.updated_at,
});

export const authApi = {
  getSetupStatus: () => apiGet<{ needs_setup: boolean }>("/api/v1/auth/setup-status"),
  setup: (bootstrapToken: string, username: string, password: string) =>
    apiPost<AuthUser>("/api/v1/auth/setup", {
      bootstrap_token: bootstrapToken,
      username,
      password,
    }),
  login: async (username: string, password: string) => {
    const res = await apiPost<AuthSessionPayload>("/api/v1/auth/login", { username, password });
    setCsrfToken(res.csrf_token);
    return res;
  },
  logout: async () => {
    await apiPost<void>("/api/v1/auth/logout");
    setCsrfToken(null);
  },
  me: () => apiGet<AuthSessionPayload>("/api/v1/auth/me"),
  listTokens: async (): Promise<ApiTokenRecord[]> => {
    const rows = await apiGet<BackendToken[]>("/api/v1/auth/tokens");
    return rows.map((t) => ({
      id: t.id,
      name: t.name,
      prefix: t.token_prefix,
      scopes: t.scopes,
      createdAt: t.created_at,
      lastUsedAt: t.last_used_at,
    }));
  },
  createToken: async (name: string, scopes: string[]) => {
    const res = await apiPost<{ token: BackendToken; secret_once: string }>(
      "/api/v1/auth/tokens",
      { name, scopes },
    );
    return {
      record: {
        id: res.token.id,
        name: res.token.name,
        prefix: res.token.token_prefix,
        scopes: res.token.scopes,
        createdAt: res.token.created_at,
        lastUsedAt: res.token.last_used_at,
      } satisfies ApiTokenRecord,
      secretOnce: res.secret_once,
    };
  },
  revokeToken: (tokenId: string) => apiDelete<void>(`/api/v1/auth/tokens/${tokenId}`),
};

export const agentsApi = {
  list: () => apiGet<BackendAgent[]>("/api/v1/agents"),
  get: (id: string) => apiGet<BackendAgent>(`/api/v1/agents/${id}`),
  create: (input: AgentInput) =>
    apiPost<BackendAgent>("/api/v1/agents", {
      slug: input.slug,
      name: input.name,
      description: input.description,
      provider_id: input.providerId,
      model: input.model,
      system_prompt: input.systemPrompt,
      restart_policy: input.restartPolicy,
      max_restarts: input.maxRestarts,
      heartbeat_interval_sec: input.heartbeatIntervalSec,
      max_concurrent_runs: input.maxConcurrentRuns,
      parameters: {
        temperature: input.parameters.temperature,
        max_tokens: input.parameters.maxTokens,
      },
    }),
  update: (id: string, input: AgentInput) =>
    apiPatch<BackendAgent>(`/api/v1/agents/${id}`, {
      slug: input.slug,
      name: input.name,
      description: input.description,
      provider_id: input.providerId,
      model: input.model,
      system_prompt: input.systemPrompt,
      restart_policy: input.restartPolicy,
      max_restarts: input.maxRestarts,
      heartbeat_interval_sec: input.heartbeatIntervalSec,
      max_concurrent_runs: input.maxConcurrentRuns,
      parameters: {
        temperature: input.parameters.temperature,
        max_tokens: input.parameters.maxTokens,
      },
    }),
  remove: (id: string) => apiDelete<void>(`/api/v1/agents/${id}`),
  start: (id: string) => apiPost<BackendAgent>(`/api/v1/agents/${id}/start`),
  stop: (id: string) => apiPost<BackendAgent>(`/api/v1/agents/${id}/stop`),
  restart: (id: string) => apiPost<BackendAgent>(`/api/v1/agents/${id}/restart`),
  disable: (id: string) => apiPost<BackendAgent>(`/api/v1/agents/${id}/disable`),
  enable: (id: string) => apiPost<BackendAgent>(`/api/v1/agents/${id}/enable`),
  listProcesses: (id: string) => apiGet<BackendProcess[]>(`/api/v1/agents/${id}/processes`),
  listPermissions: (id: string) =>
    apiGet<BackendPermission[]>(`/api/v1/agents/${id}/permissions`),
  replacePermissions: (
    id: string,
    items: Array<{
      scope_type: BackendPermission["scope_type"];
      resource_id: string;
      action: BackendPermission["action"];
      allowed: boolean;
    }>,
  ) => apiPut<BackendPermission[]>(`/api/v1/agents/${id}/permissions`, items),
};

export interface BackendModelInfo {
  id: string;
  name: string;
  provider_type: ProviderType;
  context_window: number | null;
  source?: "discovered" | "manual";
  supports_streaming?: boolean | null;
  supports_tools?: boolean | null;
}

export interface BackendProviderTestResult {
  provider_id: string;
  status: "ok" | "error";
  latency_ms: number;
  message: string;
  model_count: number | null;
  inference_verified?: boolean;
}

export const providersApi = {
  list: async () => (await apiGet<BackendProvider[]>("/api/v1/providers")).map(mapProvider),
  create: async (input: ProviderInput) =>
    mapProvider(
      await apiPost<BackendProvider>("/api/v1/providers", {
        name: input.name,
        provider_type: input.providerType,
        base_url: input.baseUrl,
        default_model: input.defaultModel || null,
        enabled: input.enabled,
        options: input.options ?? {},
      }),
    ),
  update: async (id: string, input: Partial<ProviderInput>) =>
    mapProvider(
      await apiPatch<BackendProvider>(`/api/v1/providers/${id}`, {
        ...(input.name !== undefined ? { name: input.name } : {}),
        ...(input.baseUrl !== undefined ? { base_url: input.baseUrl } : {}),
        ...(input.defaultModel !== undefined
          ? { default_model: input.defaultModel || null }
          : {}),
        ...(input.enabled !== undefined ? { enabled: input.enabled } : {}),
        ...(input.options !== undefined ? { options: input.options } : {}),
      }),
    ),
  setSecret: async (id: string, apiKey: string) =>
    mapProvider(
      await apiPut<BackendProvider>(`/api/v1/providers/${id}/secret`, { api_key: apiKey }),
    ),
  deleteSecret: (id: string) => apiDelete<void>(`/api/v1/providers/${id}/secret`),
  test: (id: string, opts?: { verifyInference?: boolean; model?: string }) =>
    apiPost<BackendProviderTestResult>(`/api/v1/providers/${id}/test`, {
      verify_inference: Boolean(opts?.verifyInference),
      model: opts?.model || null,
    }),
  listModels: (id: string) => apiGet<BackendModelInfo[]>(`/api/v1/providers/${id}/models`),
  remove: (id: string) => apiDelete<void>(`/api/v1/providers/${id}`),
};

export interface BackendConversation {
  id: string;
  agent_id: string;
  title: string;
  source: "user" | "delegated";
  summary: string;
  created_at: string;
  updated_at: string;
}

export interface BackendRun {
  id: string;
  agent_id: string;
  conversation_id: string | null;
  status: "queued" | "running" | "completed" | "failed" | "cancelled" | "timed_out";
  input_text: string;
  output_text: string | null;
  provider_type: string | null;
  model: string | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  latency_ms: number | null;
  error_code: string | null;
  error_message: string | null;
  cancel_requested: boolean;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface BackendMessage {
  id: string;
  agent_id: string;
  run_id: string | null;
  role: "system" | "user" | "assistant" | "tool";
  content: string;
  tool_name: string | null;
  tool_call_id: string | null;
  metadata?: Record<string, unknown>;
  created_at: string;
}

export interface BackendRunLog {
  id: number;
  level: LogEntry["level"];
  category: string;
  agent_id: string | null;
  run_id: string | null;
  source: string;
  message: string;
  payload: Record<string, unknown>;
  created_at: string;
}

function chatQuery(chatId: string | null): string {
  return chatId ? `?conversation_id=${encodeURIComponent(chatId)}` : "";
}

export const runsApi = {
  create: (agentId: string, inputText: string, chatId: string | null) =>
    apiPost<BackendRun>(`/api/v1/agents/${agentId}/runs`, {
      input_text: inputText,
      conversation_id: chatId,
    }),
  list: (agentId: string, chatId: string | null) =>
    apiGet<BackendRun[]>(`/api/v1/agents/${agentId}/runs${chatQuery(chatId)}`),
  listChats: (agentId: string) =>
    apiGet<BackendConversation[]>(`/api/v1/agents/${agentId}/conversations`),
  createChat: (agentId: string) =>
    apiPost<BackendConversation>(`/api/v1/agents/${agentId}/conversations`),
  renameChat: (agentId: string, chatId: string, title: string) =>
    apiPatch<BackendConversation>(`/api/v1/agents/${agentId}/conversations/${chatId}`, { title }),
  deleteChat: (agentId: string, chatId: string) =>
    apiDelete<void>(`/api/v1/agents/${agentId}/conversations/${chatId}`),
  get: (agentId: string, runId: string) =>
    apiGet<BackendRun>(`/api/v1/agents/${agentId}/runs/${runId}`),
  cancel: (agentId: string, runId: string) =>
    apiPost<BackendRun>(`/api/v1/agents/${agentId}/runs/${runId}/cancel`),
  retry: (agentId: string, runId: string) =>
    apiPost<BackendRun>(`/api/v1/agents/${agentId}/runs/${runId}/retry`),
  messages: (agentId: string, chatId: string | null) =>
    apiGet<BackendMessage[]>(`/api/v1/agents/${agentId}/messages${chatQuery(chatId)}`),
  activityLogs: (agentId: string, runId?: string, limit = 100) => {
    const params = new URLSearchParams({ category: "run", limit: String(limit) });
    if (runId) params.set("run_id", runId);
    return apiGet<BackendRunLog[]>(`/api/v1/agents/${agentId}/logs?${params.toString()}`);
  },
};

export interface McpDevStatus {
  dev_mode_enabled: boolean;
  dev_mode_active: boolean;
  remaining_seconds: number;
  dev_branch: string;
  last_checkpoint: string | null;
  auth_methods: string[];
  command_allowlist: string[];
  tier1_tools: Array<{ name: string; readOnlyHint: boolean }>;
  tier2_tools: Array<{
    name: string;
    scope: string;
    readOnlyHint: boolean;
    destructiveHint: boolean;
    active: boolean;
  }>;
}

export const extensionsApi = {
  listPlugins: async () => (await apiGet<BackendPlugin[]>("/api/v1/plugins")).map(mapPlugin),
  discoverPlugins: async () =>
    (await apiPost<BackendPlugin[]>("/api/v1/plugins/discover")).map(mapPlugin),
  registerPlugin: async (directory: string) =>
    mapPlugin(await apiPost<BackendPlugin>("/api/v1/plugins/register", { directory })),
  enablePlugin: async (id: string) =>
    mapPlugin(await apiPost<BackendPlugin>(`/api/v1/plugins/${id}/enable`)),
  disablePlugin: async (id: string) =>
    mapPlugin(await apiPost<BackendPlugin>(`/api/v1/plugins/${id}/disable`)),
  reloadPlugin: async (id: string) =>
    mapPlugin(await apiPost<BackendPlugin>(`/api/v1/plugins/${id}/reload`)),
  deletePlugin: (id: string) => apiDelete<void>(`/api/v1/plugins/${id}`),
  listMcpServers: () => apiGet<BackendMcpServer[]>("/api/v1/mcp/servers"),
  createMcpServer: (input: McpServerInput) =>
    apiPost<BackendMcpServer>("/api/v1/mcp/servers", {
      name: input.name,
      transport: input.transport,
      endpoint: input.endpoint,
      args: input.args,
      env_keys: input.envKeys,
      timeout_sec: input.timeoutSec,
    }),
  deleteMcpServer: (id: string) => apiDelete<void>(`/api/v1/mcp/servers/${id}`),
  connectMcp: (id: string) =>
    apiPost<BackendMcpSyncResult>(`/api/v1/mcp/servers/${id}/connect`),
  disconnectMcp: (id: string) =>
    apiPost<BackendMcpServer>(`/api/v1/mcp/servers/${id}/disconnect`),
  syncMcpTools: (id: string) =>
    apiPost<BackendMcpSyncResult>(`/api/v1/mcp/servers/${id}/sync-tools`),
  setMcpSecret: (id: string, token: string, envKey: string | null) =>
    apiPut<BackendMcpSecretStatus>(`/api/v1/mcp/servers/${id}/secret`, {
      token,
      env_key: envKey,
    }),
  deleteMcpSecret: (id: string) => apiDelete<void>(`/api/v1/mcp/servers/${id}/secret`),
  listMcpTools: (id: string) => apiGet<BackendTool[]>(`/api/v1/mcp/servers/${id}/tools`),
  getMcpDevStatus: () => apiGet<McpDevStatus>("/api/v1/mcp/dev-status"),
  listTools: () => apiGet<BackendTool[]>("/api/v1/tools"),
  updateTool: (
    id: string,
    change: Partial<Pick<BackendTool, "enabled" | "timeout_sec">>,
  ) => apiPatch<BackendTool>(`/api/v1/tools/${id}`, change),
  listToolHistory: (agentId?: string) =>
    apiGet<BackendLog[]>(
      agentId
        ? `/api/v1/tools/history?agent_id=${encodeURIComponent(agentId)}&limit=50`
        : "/api/v1/tools/history?limit=50",
    ),
  invokeAgentTool: (agentId: string, toolName: string, args: Record<string, unknown>) =>
    apiPost<BackendToolInvocation>(`/api/v1/agents/${agentId}/tools/invoke`, {
      tool_name: toolName,
      arguments: args,
    }),
};

export const systemApi = {
  getOverview: () => apiGet<BackendOverview>("/api/v1/system/overview"),
  getInfo: () => apiGet<BackendSystemInfo>("/api/v1/system/info"),
  getMetrics: () => apiGet<BackendSystemMetrics>("/api/v1/system/metrics"),
  queryLogs: async (filters?: {
    level?: LogEntry["level"] | "all";
    q?: string;
    limit?: number;
  }): Promise<LogEntry[]> => {
    const params = new URLSearchParams();
    params.set("limit", String(filters?.limit ?? 100));
    if (filters?.level && filters.level !== "all") {
      params.set("level", filters.level);
    }
    const trimmed = filters?.q?.trim();
    if (trimmed) {
      params.set("q", trimmed);
    }
    const rows = await apiGet<BackendLog[]>(`/api/v1/logs?${params.toString()}`);
    return rows.map((r) => ({
      id: r.id,
      level: r.level,
      category: r.category,
      agentId: r.agent_id,
      agentName: null,
      source: r.source,
      message: r.message,
      createdAt: r.created_at,
    }));
  },
  queryAudit: async (): Promise<AuditEntry[]> => {
    const rows = await apiGet<BackendAudit[]>("/api/v1/audit?limit=100");
    return rows.map((r) => ({
      id: r.id,
      actor: r.actor_id ? `${r.actor_type}:${r.actor_id.slice(0, 8)}` : r.actor_type,
      action: r.action,
      target: r.target_id ? `${r.target_type}:${r.target_id.slice(0, 8)}` : r.target_type,
      outcome: r.outcome,
      ipAddress: r.ip_address ?? "—",
      createdAt: r.created_at,
    }));
  },
  getSettings: async () => mapSettings(await apiGet<BackendSettings>("/api/v1/settings")),
  updateSettings: async (next: RuntimeSettings) =>
    mapSettings(
      await apiPatch<BackendSettings>("/api/v1/settings", {
        max_running_agents: next.maxRunningAgents,
        log_retention_days: next.logRetentionDays,
        default_restart_policy: next.defaultRestartPolicy,
        session_idle_minutes: next.sessionIdleMinutes,
        daily_token_limit: next.dailyTokenLimit,
        web_search_provider: next.webSearchProvider,
        web_search_base_url: next.webSearchBaseUrl,
      }),
    ),
  listSearchSecrets: () => apiGet<SearchSecret[]>("/api/v1/settings/secrets"),
  saveSearchSecret: (name: SearchSecretName, value: string) =>
    apiPut<SearchSecret>(`/api/v1/settings/secrets/${name}`, { value }),
  deleteSearchSecret: (name: SearchSecretName) =>
    apiDelete<void>(`/api/v1/settings/secrets/${name}`),
  listBackups: async (): Promise<BackupRecord[]> => {
    const rows = await apiGet<
      Array<{
        filename: string;
        size_bytes: number;
        integrity_ok: boolean;
        created_at: string;
      }>
    >("/api/v1/system/backups");
    return rows.map((b) => ({
      id: b.filename,
      filename: b.filename,
      sizeKb: Math.round(b.size_bytes / 1024),
      integrityOk: b.integrity_ok,
      createdAt: b.created_at,
    }));
  },
  createBackup: async (): Promise<BackupRecord> => {
    const b = await apiPost<{
      filename: string;
      size_bytes: number;
      integrity_ok: boolean;
      created_at: string;
    }>("/api/v1/system/backups");
    return {
      id: b.filename,
      filename: b.filename,
      sizeKb: Math.round(b.size_bytes / 1024),
      integrityOk: b.integrity_ok,
      createdAt: b.created_at,
    };
  },
  restoreBackup: (filename: string) =>
    apiPost<BackendBackupRestoreResult>(
      `/api/v1/system/backups/${encodeURIComponent(filename)}/restore`,
    ),
};
