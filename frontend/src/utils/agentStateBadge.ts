import type { AgentLifecycleState } from "../types/domain";

export type BadgeTone = "ok" | "warning" | "error" | "muted";

export function getAgentStateBadge(state: AgentLifecycleState): {
  label: string;
  tone: BadgeTone;
} {
  switch (state) {
    case "running":
      return { label: "Running", tone: "ok" };
    case "starting":
    case "restarting":
    case "stopping":
      return { label: state[0]!.toUpperCase() + state.slice(1), tone: "warning" };
    case "crashed":
    case "error":
      return { label: state[0]!.toUpperCase() + state.slice(1), tone: "error" };
    case "created":
      return { label: "Created", tone: "muted" };
    case "stopped":
      return { label: "Stopped", tone: "muted" };
    case "disabled":
      return { label: "Disabled", tone: "muted" };
  }
}
