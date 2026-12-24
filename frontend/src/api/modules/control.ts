import { apiGet, apiPut } from "../http";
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

export const controlApi = {
  get: () => apiGet<ControlStatus>("/api/v1/control"),
  configure: (settings: ControlSettings) =>
    apiPut<ControlStatus>("/api/v1/control", settings),
};
