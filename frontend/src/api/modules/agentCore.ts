import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from "../http";

export type MemoryTypeName = "working" | "short_term" | "long_term" | "episodic" | "semantic";

export interface AgentIntelligenceConfig {
  memory: {
    enabled: boolean;
    types: MemoryTypeName[];
    max_entries: number;
    retrieval_limit: number;
    importance_threshold: number;
    auto_extract: boolean;
    retention_days: number;
    embedding_model: string;
    embedding_min_similarity: number;
  };
  context: {
    context_window: number;
    max_output_tokens: number;
    tool_reserve: number;
    memory_reserve: number;
    history_budget: number;
    safety_margin: number;
    auto_compact: boolean;
    summary_model: string;
  };
  loop: {
    max_iterations: number;
    max_tool_calls: number;
    max_repeated_calls: number;
    max_consecutive_failures: number;
    max_retries: number;
    no_progress_threshold: number;
    timeout_sec: number;
    parallel_tools: boolean;
    ask_before: "never" | "high" | "medium" | "all";
    max_tokens_per_run: number;
    max_tokens_per_day: number;
  };
  planning: {
    enabled: boolean;
    max_steps: number;
  };
}

export interface ExecutionProfile {
  id: string;
  name: string;
  description: string;
  is_builtin: boolean;
  config: AgentIntelligenceConfig;
  created_at: string;
  updated_at: string;
}

export interface AgentIntelligenceResponse {
  agent_id: string;
  profile_id: string | null;
  config: AgentIntelligenceConfig;
  updated_at: string | null;
}

export interface MemoryEntry {
  id: string;
  agent_id: string;
  run_id: string | null;
  user_id: string | null;
  memory_type: MemoryTypeName;
  content: string;
  summary: string | null;
  source_ref: string | null;
  metadata: Record<string, unknown>;
  importance: number;
  version: number;
  access_count: number;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
  score: number | null;
}

export interface ContextMetrics {
  context_window?: number;
  max_output_tokens?: number;
  safety_margin?: number;
  system_tokens?: number;
  memory_tokens?: number;
  tool_tokens?: number;
  history_tokens?: number;
  current_user_tokens?: number;
  estimated_input_tokens?: number;
  available_budget?: number;
  compactions?: number;
  overflow_warning?: boolean;
  estimated?: boolean;
}

export interface PlanStep {
  id: string;
  title: string;
  status: "pending" | "in_progress" | "completed" | "failed" | "blocked";
  note: string | null;
}

export interface ExecutionState {
  run_id: string;
  agent_id: string;
  current_phase: string;
  current_task: string;
  plan: PlanStep[];
  completed_steps: string[];
  pending_steps: string[];
  memory_refs: string[];
  saved_memory_refs: string[];
  context_summary: string | null;
  context_metrics: ContextMetrics;
  iteration_count: number;
  tool_call_count: number;
  retry_count: number;
  no_progress_count: number;
  resumable: boolean;
  last_successful_op: string | null;
  completion_reason: string | null;
  error_info: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkforceAgentSnapshot {
  agent_id: string;
  slug: string;
  name: string;
  description: string;
  lifecycle_state: string;
  provider_id: string | null;
  provider_name: string | null;
  provider_status: string | null;
  model: string;
  latest_run_id: string | null;
  latest_run_status: string | null;
  current_phase: string | null;
  current_task: string | null;
  context_window: number;
  estimated_input_tokens: number | null;
  memory_count: number;
  tool_count: number;
  tools: string[];
  profile_id: string | null;
}

export interface WorkforceStats {
  agents_total: number;
  agents_active: number;
  agents_idle: number;
  agents_queued: number;
  agents_failed: number;
  runs_active: number;
  runs_completed: number;
  runs_failed: number;
  avg_duration_ms: number | null;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_tokens: number;
  tool_calls_total: number;
  tool_failures_total: number;
  memories_total: number;
  tools_registered: number;
  tools_enabled: number;
  agents: WorkforceAgentSnapshot[];
}

export interface MemorySummary {
  agent_id: string;
  total_entries: number;
  by_type: Record<string, number>;
  summary_text: string;
}

export const agentCoreApi = {
  getWorkforceStats: () => apiGet<WorkforceStats>("/api/v1/system/workforce-stats"),
  listProfiles: () => apiGet<ExecutionProfile[]>("/api/v1/execution-profiles"),
  getIntelligence: (agentId: string) =>
    apiGet<AgentIntelligenceResponse>(`/api/v1/agents/${agentId}/intelligence`),
  updateIntelligence: (
    agentId: string,
    payload: { profile_id?: string | null; config?: AgentIntelligenceConfig },
  ) =>
    apiPut<AgentIntelligenceResponse>(`/api/v1/agents/${agentId}/intelligence`, payload),
  listMemories: (agentId: string, memoryType?: MemoryTypeName) =>
    apiGet<MemoryEntry[]>(
      `/api/v1/agents/${agentId}/memory${memoryType ? `?memory_type=${memoryType}` : ""}`,
    ),
  storeMemory: (
    agentId: string,
    payload: {
      memory_type: MemoryTypeName;
      content: string;
      summary?: string;
      importance?: number;
    },
  ) =>
    apiPost<MemoryEntry>(`/api/v1/agents/${agentId}/memory`, payload),
  updateMemory: (
    agentId: string,
    memoryId: string,
    payload: { content?: string; summary?: string; importance?: number },
  ) => apiPatch<MemoryEntry>(`/api/v1/agents/${agentId}/memory/${memoryId}`, payload),
  searchMemories: (agentId: string, query: string, limit = 12) =>
    apiPost<MemoryEntry[]>(`/api/v1/agents/${agentId}/memory/search`, { query, limit }),
  summarizeMemories: (agentId: string) =>
    apiGet<MemorySummary>(`/api/v1/agents/${agentId}/memory/summary`),
  deleteMemory: (agentId: string, memoryId: string) =>
    apiDelete<void>(`/api/v1/agents/${agentId}/memory/${memoryId}`),
  clearMemories: (agentId: string) =>
    apiDelete<{ deleted: number }>(`/api/v1/agents/${agentId}/memory`),
  getExecutionState: (agentId: string, runId: string) =>
    apiGet<ExecutionState>(`/api/v1/agents/${agentId}/runs/${runId}/state`),
};
