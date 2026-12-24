import type { AgentIntelligenceConfig, ExecutionProfile } from "../api/modules/agentCore";
import type { AgentBlueprint, AgentTemplate } from "../api/modules/agentSetup";
import type { BackendAgent, BackendTool } from "../api/modules/controlPlane";

const NOW = "2026-12-21T00:00:00Z";

export const intelligence: AgentIntelligenceConfig = {
  memory: {
    enabled: true,
    types: ["working", "short_term"],
    max_entries: 300,
    retrieval_limit: 6,
    importance_threshold: 0.25,
    auto_extract: true,
    retention_days: 60,
    embedding_model: "",
    embedding_min_similarity: 0.3,
  },
  context: {
    context_window: 32000,
    max_output_tokens: 2048,
    tool_reserve: 2000,
    memory_reserve: 2500,
    history_budget: 8000,
    safety_margin: 1500,
    auto_compact: true,
    summary_model: "",
  },
  loop: {
    max_iterations: 6,
    max_tool_calls: 6,
    max_repeated_calls: 2,
    max_consecutive_failures: 2,
    max_retries: 1,
    no_progress_threshold: 2,
    timeout_sec: 120,
    parallel_tools: false,
    ask_before: "never",
    max_tokens_per_run: 0,
    max_tokens_per_day: 0,
  },
  planning: { enabled: true, max_steps: 6 },
};

export const blueprint: AgentBlueprint = {
  format: "termux-ai-os/agent",
  version: 1,
  name: "General Assistant",
  description: "Everyday questions.",
  provider: null,
  model: "",
  system_prompt: "Be helpful.",
  restart_policy: null,
  max_restarts: 5,
  heartbeat_interval_sec: 10,
  max_concurrent_runs: 1,
  parameters: { temperature: 0.2, max_tokens: 2048 },
  intelligence,
  tools: ["time.now"],
  skills: [],
};

export const assistantTemplate: AgentTemplate = {
  id: "builtin-assistant",
  is_builtin: true,
  blueprint,
};

export const codingProfile: ExecutionProfile = {
  id: "coding-agent",
  name: "Coding Agent",
  description: "Longer runs",
  is_builtin: true,
  config: {
    ...intelligence,
    loop: { ...intelligence.loop, max_iterations: 10, max_tool_calls: 10, timeout_sec: 240 },
  },
  created_at: NOW,
  updated_at: NOW,
};

export const agent: BackendAgent = {
  id: "a1",
  slug: "helper",
  name: "Helper",
  description: "",
  provider_id: "p1",
  model: "gpt-4o-mini",
  system_prompt: "",
  lifecycle_state: "stopped",
  desired_state: "stopped",
  restart_policy: "on_failure",
  max_restarts: 5,
  heartbeat_interval_sec: 10,
  max_concurrent_runs: 1,
  workspace_dir: "ws",
  parameters: { temperature: 0.2, max_tokens: 1024 },
  last_error: null,
  active_process: null,
  created_at: NOW,
  updated_at: NOW,
};

export const tool = (name: string, extra: Partial<BackendTool> = {}): BackendTool => ({
  id: `id-${name}`,
  source_type: "builtin",
  source_id: null,
  name,
  description: `About ${name}`,
  permission_scope: "read_only",
  risk_level: "low",
  enabled: true,
  available: true,
  timeout_sec: 20,
  max_output_bytes: 65536,
  ...extra,
});

export const provider = {
  id: "p1",
  name: "Main",
  provider_type: "openai",
  base_url: null,
  default_model: "gpt-4o-mini",
  enabled: true,
  options: {},
  has_secret: true,
  masked_hint: "…",
  secret_updated_at: null,
  last_test_status: "ok",
  last_test_at: null,
  last_test_error: null,
  created_at: NOW,
  updated_at: NOW,
};
