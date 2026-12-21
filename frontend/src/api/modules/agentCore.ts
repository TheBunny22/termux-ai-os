import { apiDelete, apiGet, apiPost, apiPut } from "../http";

export type MemoryTypeName = "working" | "short_term" | "long_term" | "episodic" | "semantic";

export interface AgentIntelligenceConfig {
  memory: {
    enabled: boolean;
    types: MemoryTypeName[];
    max_entries: number;
    retrieval_limit: number;
    importance_threshold: number;
    auto_extract: boolean;
    auto_summarize: boolean;
    retention_days: number;
  };
  context: {
    context_window: number;
    max_output_tokens: number;
    system_reserve: number;
    tool_reserve: number;
    memory_reserve: number;
    history_budget: number;
    safety_margin: number;
    auto_compact: boolean;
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
  };
  planning: {
    enabled: boolean;
    max_steps: number;
    allow_replan: boolean;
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

export const agentCoreApi = {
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
    payload: { memory_type: MemoryTypeName; content: string; importance?: number },
  ) =>
    apiPost<MemoryEntry>(`/api/v1/agents/${agentId}/memory`, payload),
  deleteMemory: (agentId: string, memoryId: string) =>
    apiDelete<void>(`/api/v1/agents/${agentId}/memory/${memoryId}`),
  clearMemories: (agentId: string) =>
    apiDelete<{ deleted: number }>(`/api/v1/agents/${agentId}/memory`),
  getExecutionState: (agentId: string, runId: string) =>
    apiGet<ExecutionState>(`/api/v1/agents/${agentId}/runs/${runId}/state`),
};
