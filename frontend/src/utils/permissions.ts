import type { BackendPermission, BackendTool } from "../api/modules/controlPlane";

export type Grant = Pick<BackendPermission, "scope_type" | "resource_id" | "action" | "allowed">;

const same = (a: Grant, b: Grant) =>
  a.scope_type === b.scope_type && a.resource_id === b.resource_id && a.action === b.action;

/**
 * The agent's whole permission list after switching one tool on or off. All other grants stay.
 * A tool of a plugin or MCP server only works when that plugin or server is assigned too.
 */
export function withToolGrant(current: Grant[], tool: BackendTool, allowed: boolean): Grant[] {
  const invoke = (scope_type: Grant["scope_type"], resource_id: string): Grant => ({
    scope_type,
    resource_id,
    action: "invoke",
    allowed: true,
  });
  const added = allowed ? [invoke("tool", tool.name)] : [];
  if (allowed && tool.source_id && tool.source_type !== "builtin") {
    added.push(invoke(tool.source_type === "mcp" ? "mcp_server" : "plugin", tool.source_id));
  }
  const removed = [invoke("tool", tool.name), ...added];
  return [
    ...current
      .filter((grant) => !removed.some((r) => same(r, grant)))
      .map(({ scope_type, resource_id, action, allowed: on }) => ({
        scope_type,
        resource_id,
        action,
        allowed: on,
      })),
    ...added,
  ];
}
