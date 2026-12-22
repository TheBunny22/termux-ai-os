import type { BackendRun } from "../api/modules/controlPlane";

export function getRunBadgeTone(
  status: BackendRun["status"],
): "ok" | "error" | "warning" | "muted" {
  if (status === "completed") return "ok";
  if (status === "failed" || status === "timed_out") return "error";
  if (status === "queued" || status === "running") return "warning";
  return "muted";
}
