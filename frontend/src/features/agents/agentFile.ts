import type { AgentBlueprint } from "../../api/modules/agentSetup";

export const AGENT_FILE_FORMAT = "termux-ai-os/agent";

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** Takes a value from the file only when it has the same type as the default. */
function fill<T>(base: T, value: unknown): T {
  if (Array.isArray(base)) {
    return (
      Array.isArray(value) ? value.filter((item) => typeof item === "string") : base
    ) as T;
  }
  if (isObject(base)) {
    const source = isObject(value) ? value : {};
    return Object.fromEntries(
      Object.entries(base).map(([key, item]) => [key, fill(item, source[key])]),
    ) as T;
  }
  return (typeof value === typeof base ? value : base) as T;
}

/** Reads an exported agent. The server checks every value again on import. */
export function parseAgentFile(text: string, defaults: AgentBlueprint): AgentBlueprint {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error("This file is not valid JSON.");
  }
  if (!isObject(data) || data.format !== AGENT_FILE_FORMAT) {
    throw new Error("This file is not an exported agent.");
  }
  if (data.version !== 1) {
    throw new Error("This agent file was made by a newer version of Termux AI OS.");
  }
  const policy = data.restart_policy;
  return {
    ...fill({ ...defaults, tools: [], skills: [] }, data),
    provider: typeof data.provider === "string" ? data.provider : null,
    restart_policy:
      policy === "never" || policy === "on_failure" || policy === "always" ? policy : null,
  };
}

export function downloadAgentFile(blueprint: AgentBlueprint): void {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(blueprint, null, 2)], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = `${toSlug(blueprint.name) || "agent"}.agent.json`;
  link.click();
  URL.revokeObjectURL(url);
}

export function toSlug(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .slice(0, 64)
    .replace(/^-+|-+$/g, "");
}
