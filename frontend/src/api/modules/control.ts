import { apiGet, apiPost, apiPut } from "../http";
import type { BackendAgent } from "./controlPlane";

export interface ControlStatus {
  enabled: boolean;
  /** Null until an administrator sets it up. */
  agent: BackendAgent | null;
  provider_name: string | null;
  skill_id: string;
  skill_approved: boolean;
}

export interface ControlSettings {
  provider_id: string;
  model: string;
  enabled: boolean;
}

export type ControlActionStatus =
  | "pending"
  | "applying"
  | "applied"
  | "refused"
  | "expired"
  | "failed"
  | "unknown"
  | "undoing"
  | "undone";

/** A change the system agent proposed, with the exact values the server will apply. */
export interface ControlAction {
  id: string;
  tool_name: string;
  target_type: string;
  target_id: string;
  title: string;
  /** What to look at first, such as new access. */
  notes: string[];
  changes: { field: string; before: unknown; after: unknown }[];
  status: ControlActionStatus;
  undoable: boolean;
  error: string | null;
  created_at: string;
  decided_at: string | null;
  expires_at: string | null;
}

export const controlApi = {
  get: () => apiGet<ControlStatus>("/api/v1/control"),
  configure: (settings: ControlSettings) =>
    apiPut<ControlStatus>("/api/v1/control", settings),
  listActions: () => apiGet<ControlAction[]>("/api/v1/control/actions"),
  decide: (id: string, approve: boolean) =>
    apiPost<ControlAction>(`/api/v1/control/actions/${encodeURIComponent(id)}`, { approve }),
  undo: (id: string) =>
    apiPost<ControlAction>(`/api/v1/control/actions/${encodeURIComponent(id)}/undo`),
};
