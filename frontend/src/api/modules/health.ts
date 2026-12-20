import { apiGet } from "../http";
import type { HealthStatus } from "../../types/api";

export function fetchHealth(signal?: AbortSignal): Promise<HealthStatus> {
  return apiGet<HealthStatus>("/api/v1/health", signal);
}
