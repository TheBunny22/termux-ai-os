import { apiGet, apiPost, apiPut } from "../http";

export interface Skill {
  id: string;
  description: string;
  source: "bundled" | "user";
  content_hash: string;
  enabled: boolean;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface SkillDetail extends Skill {
  instructions: string;
  files: string[];
}

const skillPath = (id: string) => `/api/v1/skills/${encodeURIComponent(id)}`;
const agentSkillsPath = (agentId: string) =>
  `/api/v1/agents/${encodeURIComponent(agentId)}/skills`;

export const skillsApi = {
  list: () => apiGet<Skill[]>("/api/v1/skills"),
  discover: () => apiPost<Skill[]>("/api/v1/skills/discover"),
  get: (id: string) => apiGet<SkillDetail>(skillPath(id)),
  /** Approves exactly the reviewed content; the backend rejects it if files changed since. */
  enable: (id: string, reviewedHash: string) =>
    apiPost<Skill>(`${skillPath(id)}/enable`, { content_hash: reviewedHash }),
  disable: (id: string) => apiPost<Skill>(`${skillPath(id)}/disable`),
  listForAgent: (agentId: string) => apiGet<Skill[]>(agentSkillsPath(agentId)),
  setForAgent: (agentId: string, skillIds: string[]) =>
    apiPut<Skill[]>(agentSkillsPath(agentId), { skill_ids: skillIds }),
};
