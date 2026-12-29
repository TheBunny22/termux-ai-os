import { apiDelete, apiGet, apiPost, apiPut, apiUrl } from "../http";
import type { RestartPolicy } from "../../types/domain";
import type { AgentIntelligenceConfig } from "./agentCore";
import type { BackendAgent } from "./controlPlane";

/** An agent's whole setup with names instead of ids. Holds no secrets. */
export interface AgentBlueprint {
  format: "termux-ai-os/agent";
  version: 1;
  name: string;
  description: string;
  provider: string | null;
  model: string;
  system_prompt: string;
  restart_policy: RestartPolicy | null;
  max_restarts: number;
  heartbeat_interval_sec: number;
  max_concurrent_runs: number;
  parameters: { temperature: number; max_tokens: number; max_tool_steps?: number | null };
  intelligence: AgentIntelligenceConfig;
  tools: string[];
  skills: string[];
}

export interface AgentTemplate {
  id: string;
  is_builtin: boolean;
  blueprint: AgentBlueprint;
}

export interface AgentFile {
  path: string;
  size_bytes: number;
  modified_at: string;
}

export interface ScheduleInput {
  name: string;
  prompt: string;
  every_minutes: number | null;
  daily_at: string | null;
  enabled: boolean;
}

export interface Schedule extends ScheduleInput {
  id: string;
  agent_id: string;
  conversation_id: string | null;
  next_run_at: string | null;
  last_run_at: string | null;
  last_run_id: string | null;
  last_error: string | null;
  created_at: string;
}

export interface Approval {
  id: string;
  agent_id: string;
  agent_name: string;
  run_id: string;
  tool_name: string;
  risk_level: string;
  arguments: Record<string, unknown>;
  created_at: string;
  expires_at: string;
}

const agentUrl = (agentId: string) => `/api/v1/agents/${encodeURIComponent(agentId)}`;
export const agentFileUrl = (agentId: string, path: string) =>
  `${agentUrl(agentId)}/files/content?path=${encodeURIComponent(path)}`;
const fileUrl = agentFileUrl;

export const agentSetupApi = {
  listTemplates: () => apiGet<AgentTemplate[]>("/api/v1/agent-templates"),
  saveTemplate: (name: string, blueprint: AgentBlueprint) =>
    apiPost<AgentTemplate>("/api/v1/agent-templates", { name, blueprint }),
  deleteTemplate: (id: string) => apiDelete<void>(`/api/v1/agent-templates/${id}`),
  exportAgent: (agentId: string) => apiGet<AgentBlueprint>(`${agentUrl(agentId)}/export`),
  importAgent: (slug: string, providerId: string | null, blueprint: AgentBlueprint) =>
    apiPost<{ agent: BackendAgent; warnings: string[] }>("/api/v1/agents/import", {
      slug,
      provider_id: providerId,
      blueprint,
    }),

  listFiles: (agentId: string) => apiGet<AgentFile[]>(`${agentUrl(agentId)}/files`),
  uploadFile: (agentId: string, path: string, file: Blob) =>
    apiPut<AgentFile>(fileUrl(agentId, path), file),
  deleteFile: (agentId: string, path: string) => apiDelete<void>(fileUrl(agentId, path)),
  downloadUrl: (agentId: string, path: string) => apiUrl(fileUrl(agentId, path)),

  listSchedules: (agentId: string) => apiGet<Schedule[]>(`${agentUrl(agentId)}/schedules`),
  createSchedule: (agentId: string, input: ScheduleInput) =>
    apiPost<Schedule>(`${agentUrl(agentId)}/schedules`, input),
  updateSchedule: (agentId: string, id: string, input: ScheduleInput) =>
    apiPut<Schedule>(`${agentUrl(agentId)}/schedules/${id}`, input),
  deleteSchedule: (agentId: string, id: string) =>
    apiDelete<void>(`${agentUrl(agentId)}/schedules/${id}`),

  listApprovals: () => apiGet<Approval[]>("/api/v1/approvals"),
  answerApproval: (id: string, approve: boolean) =>
    apiPost<Approval>(`/api/v1/approvals/${id}`, { approve }),
};
