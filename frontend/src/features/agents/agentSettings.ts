import type {
  AgentIntelligenceConfig,
  ExecutionProfile,
  MemoryTypeName,
} from "../../api/modules/agentCore";

export const ALL_MEMORY_TYPES: MemoryTypeName[] = [
  "working",
  "short_term",
  "long_term",
  "episodic",
  "semantic",
];

export type SettingsGroup = "memory" | "context" | "behavior";

export interface NumberSetting {
  part: keyof AgentIntelligenceConfig;
  key: string;
  group: SettingsGroup;
  label: string;
  hint: string;
  min: number;
  max: number;
  step?: number;
  /** Shown without opening the advanced view. */
  basic?: boolean;
}

/** Limits are the same as in backend/app/core/intelligence.py. */
export const NUMBER_SETTINGS: readonly NumberSetting[] = [
  { part: "loop", key: "max_iterations", group: "behavior", label: "Max Iterations", min: 1, max: 25, basic: true, hint: "How many times the agent may ask the model in one run." },
  { part: "loop", key: "max_tool_calls", group: "behavior", label: "Max Tool Calls / Run", min: 0, max: 30, basic: true, hint: "0 lets the agent answer without tools only." },
  { part: "loop", key: "timeout_sec", group: "behavior", label: "Run Time Limit (seconds)", min: 5, max: 1800, basic: true, hint: "Waiting for your approval does not count." },
  { part: "loop", key: "max_tokens_per_run", group: "behavior", label: "Token Limit per Run", min: 0, max: 100_000_000, basic: true, hint: "The run stops when it is reached. 0 means no limit." },
  { part: "loop", key: "max_tokens_per_day", group: "behavior", label: "Token Limit per Day", min: 0, max: 100_000_000, basic: true, hint: "All runs of this agent together. 0 means no limit." },
  { part: "planning", key: "max_steps", group: "behavior", label: "Max Plan Steps", min: 1, max: 15, hint: "Longest plan the agent may write when task planning is on." },
  { part: "loop", key: "max_retries", group: "behavior", label: "Retries After a Provider Error", min: 0, max: 5, hint: "0 stops at the first error." },
  { part: "loop", key: "max_repeated_calls", group: "behavior", label: "Same Tool Call Limit", min: 1, max: 10, hint: "Stops an agent that repeats one call with the same arguments." },
  { part: "loop", key: "max_consecutive_failures", group: "behavior", label: "Failed Tool Calls in a Row", min: 1, max: 10, hint: "The run stops after this many." },
  { part: "loop", key: "no_progress_threshold", group: "behavior", label: "No-Progress Threshold", min: 1, max: 10, hint: "Rounds without anything new before the run stops." },
  { part: "memory", key: "retention_days", group: "memory", label: "Keep Memories (days)", min: 1, max: 365, basic: true, hint: "Older memories are removed." },
  { part: "memory", key: "retrieval_limit", group: "memory", label: "Memory Retrieval Limit", min: 0, max: 25, hint: "How many memories the agent reads before a run." },
  { part: "memory", key: "max_entries", group: "memory", label: "Max Stored Memories", min: 10, max: 5000, hint: "The least important ones are removed first." },
  { part: "memory", key: "importance_threshold", group: "memory", label: "Minimum Importance", min: 0, max: 1, step: 0.05, hint: "0 to 1. Less important memories are left out." },
  { part: "context", key: "context_window", group: "context", label: "Context Window (tokens)", min: 2048, max: 2_000_000, basic: true, hint: "Not more than the model supports." },
  { part: "context", key: "history_budget", group: "context", label: "History Budget (tokens)", min: 0, max: 256_000, basic: true, hint: "Earlier chat messages sent with a new one. 0 sends none." },
  { part: "context", key: "max_output_tokens", group: "context", label: "Room for the Answer (tokens)", min: 64, max: 128_000, hint: "Kept free in the context window." },
  { part: "context", key: "tool_reserve", group: "context", label: "Room for Tool Results (tokens)", min: 0, max: 64_000, hint: "A long chat always leaves this much free." },
  { part: "context", key: "memory_reserve", group: "context", label: "Room for Memories (tokens)", min: 0, max: 64_000, hint: "The most that memories may use." },
  { part: "context", key: "safety_margin", group: "context", label: "Safety Margin (tokens)", min: 128, max: 32_000, hint: "Covers errors in the token estimate." },
];

export function numberSettingError(setting: NumberSetting, value: number): string | undefined {
  const whole = setting.step === undefined && setting.key !== "timeout_sec";
  if (
    Number.isNaN(value) ||
    value < setting.min ||
    value > setting.max ||
    (whole && !Number.isInteger(value))
  ) {
    return `Enter a ${whole ? "whole " : ""}number from ${setting.min.toLocaleString("en-US")} to ${setting.max.toLocaleString("en-US")}.`;
  }
  return undefined;
}

export function readNumber(config: AgentIntelligenceConfig, setting: NumberSetting): number {
  return (config[setting.part] as unknown as Record<string, number>)[setting.key] ?? NaN;
}

/** The first wrong number, or null. Also finds fields that are hidden at the moment. */
export function settingsProblem(
  config: AgentIntelligenceConfig,
): { group: SettingsGroup; message: string } | null {
  for (const setting of NUMBER_SETTINGS) {
    const error = numberSettingError(setting, readNumber(config, setting));
    if (error) return { group: setting.group, message: `${setting.label}: ${error}` };
  }
  return null;
}

/** A profile never changes who gets asked, what may be spent, or which extra models are used. */
export function applyProfile(
  current: AgentIntelligenceConfig,
  profile: ExecutionProfile,
): AgentIntelligenceConfig {
  const next = structuredClone(profile.config);
  next.loop.ask_before = current.loop.ask_before;
  next.loop.max_tokens_per_run = current.loop.max_tokens_per_run;
  next.loop.max_tokens_per_day = current.loop.max_tokens_per_day;
  next.memory.embedding_model = current.memory.embedding_model;
  next.memory.embedding_min_similarity = current.memory.embedding_min_similarity;
  next.context.summary_model = current.context.summary_model;
  return next;
}

export type MemoryPreset = "none" | "conversation" | "persistent" | "advanced";

const PRESET_TYPES: Record<Exclude<MemoryPreset, "none">, MemoryTypeName[]> = {
  conversation: ["working", "short_term"],
  persistent: ["working", "short_term", "long_term", "episodic"],
  advanced: ["working", "short_term", "long_term", "episodic", "semantic"],
};

const DEFAULT_HISTORY = 8000;

/** "No memory" also stops sending earlier chat messages; that is what the option promises. */
export function applyMemoryPreset(
  config: AgentIntelligenceConfig,
  preset: MemoryPreset,
): AgentIntelligenceConfig {
  if (preset === "none") {
    return {
      ...config,
      memory: { ...config.memory, enabled: false },
      context: { ...config.context, history_budget: 0 },
    };
  }
  return {
    ...config,
    memory: { ...config.memory, enabled: true, types: PRESET_TYPES[preset] },
    context: {
      ...config.context,
      history_budget: config.context.history_budget || DEFAULT_HISTORY,
    },
  };
}

export function memoryPresetOf(config: AgentIntelligenceConfig): MemoryPreset | null {
  if (!config.memory.enabled) return config.context.history_budget === 0 ? "none" : null;
  const types = [...config.memory.types].sort().join();
  const found = (Object.keys(PRESET_TYPES) as (keyof typeof PRESET_TYPES)[]).find(
    (preset) => [...PRESET_TYPES[preset]].sort().join() === types,
  );
  return found ?? null;
}
