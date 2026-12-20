export type AgentLifecycleState =
  | "created"
  | "starting"
  | "running"
  | "stopping"
  | "stopped"
  | "restarting"
  | "crashed"
  | "error"
  | "disabled";

export type RestartPolicy = "never" | "on_failure" | "always";

export type ProviderType = "openai" | "gemini" | "openrouter" | "deepseek" | "llamacpp";

export type LogLevel = "debug" | "info" | "warning" | "error" | "critical";

export type AuditOutcome = "success" | "denied" | "failure";

export interface AgentParameters {
  temperature: number;
  maxTokens: number;
  maxToolSteps: number;
}

export interface AgentProcessSummary {
  id: string;
  pid: number;
  status: "starting" | "running" | "stopping" | "exited" | "crashed" | "killed";
  startedAt: string;
  lastHeartbeatAt: string;
  restartAttempt: number;
  rssBytes: number;
  cpuPercent: number;
}

export interface AgentPermission {
  id: string;
  scopeType: "tool" | "plugin" | "mcp_server" | "workspace_path";
  resourceId: string;
  label: string;
  action: "invoke" | "read" | "write";
  allowed: boolean;
}

export interface AgentRecord {
  id: string;
  slug: string;
  name: string;
  description: string;
  providerId: string | null;
  model: string;
  systemPrompt: string;
  lifecycleState: AgentLifecycleState;
  desiredState: "running" | "stopped" | "disabled";
  restartPolicy: RestartPolicy;
  maxRestarts: number;
  heartbeatIntervalSec: number;
  maxConcurrentRuns: number;
  workspaceDir: string;
  parameters: AgentParameters;
  lastError: string | null;
  activeProcess: AgentProcessSummary | null;
  permissions: AgentPermission[];
  createdAt: string;
  updatedAt: string;
}

export interface AgentInput {
  slug: string;
  name: string;
  description: string;
  providerId: string | null;
  model: string;
  systemPrompt: string;
  restartPolicy: RestartPolicy;
  maxRestarts: number;
  heartbeatIntervalSec: number;
  maxConcurrentRuns: number;
  parameters: AgentParameters;
}

export interface ProviderConfig {
  id: string;
  name: string;
  providerType: ProviderType;
  baseUrl: string;
  defaultModel: string;
  enabled: boolean;
  hasSecret: boolean;
  maskedHint: string | null;
  lastTestStatus: "untested" | "ok" | "error";
  lastTestLatencyMs: number | null;
  lastTestError: string | null;
  planned?: boolean;
  models: string[];
  updatedAt: string;
}

export interface ProviderInput {
  name: string;
  providerType: ProviderType;
  baseUrl: string;
  defaultModel: string;
  enabled: boolean;
}

export interface PluginRecord {
  id: string;
  name: string;
  version: string;
  description: string;
  entrypoint: string;
  integrityHash: string;
  requestedPermissions: string[];
  status: "discovered" | "loaded" | "disabled" | "error";
  enabled: boolean;
  toolCount: number;
  lastError: string | null;
  updatedAt: string;
}

export interface McpToolSchema {
  name: string;
  description: string;
  riskLevel: "low" | "medium" | "high";
  inputParams: string[];
}

export interface McpServerRecord {
  id: string;
  name: string;
  transport: "stdio" | "http";
  endpoint: string;
  args: string[];
  timeoutSec: number;
  enabled: boolean;
  status: "disconnected" | "connecting" | "connected" | "error";
  lastError: string | null;
  lastSyncedAt: string | null;
  tools: McpToolSchema[];
}

export interface McpServerInput {
  name: string;
  transport: "stdio" | "http";
  endpoint: string;
  args: string[];
  timeoutSec: number;
}

export interface ConsoleMessage {
  id: string;
  agentId: string;
  role: "user" | "assistant" | "system";
  content: string;
  createdAt: string;
  status?: "streaming" | "complete" | "cancelled";
}

export interface LogEntry {
  id: number;
  level: LogLevel;
  category: "system" | "agent" | "supervisor" | "provider" | "plugin" | "mcp" | "tool";
  agentId: string | null;
  agentName: string | null;
  source: string;
  message: string;
  createdAt: string;
}

export interface AuditEntry {
  id: number;
  actor: string;
  action: string;
  target: string;
  outcome: AuditOutcome;
  ipAddress: string;
  createdAt: string;
}

export interface SystemMetricsSnapshot {
  timestamp: string;
  cpuPercent: number;
  memoryUsedMb: number;
  memoryTotalMb: number;
  diskUsedGb: number;
  diskTotalGb: number;
  runningAgents: number;
  activeRuns: number;
}

export interface SystemOverviewData {
  cpuHistory: number[];
  memoryHistory: number[];
  latest: SystemMetricsSnapshot;
  sqliteSizeMb: number;
  uptimeSeconds: number;
  environmentLabel: string;
  termuxDetected: boolean;
  bindAddress: string;
}

export interface ApiTokenRecord {
  id: string;
  name: string;
  prefix: string;
  scopes: string[];
  createdAt: string;
  lastUsedAt: string | null;
}

export interface BackupRecord {
  id: string;
  filename: string;
  sizeKb: number;
  integrityOk: boolean;
  createdAt: string;
}

export interface RuntimeSettings {
  maxRunningAgents: number;
  logRetentionDays: number;
  metricsIntervalSec: number;
  defaultRestartPolicy: RestartPolicy;
  sessionIdleMinutes: number;
  allowNonLoopbackWarningAck: boolean;
}
