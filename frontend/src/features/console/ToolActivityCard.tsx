import { useState, type ComponentType, type SVGProps } from "react";
import {
  AgentsIcon,
  BrainIcon,
  ChevronDownIcon,
  ClockIcon,
  ConsoleIcon,
  LogsIcon,
  PluginsIcon,
  SearchIcon,
  ShieldIcon,
  SkillsIcon,
} from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";

export interface ToolActivityItem {
  id: string;
  type: "call" | "result";
  name: string;
  summary: string;
  durationMs?: number | null;
  status?: "running" | "completed" | "failed" | "cancelled";
}

type IconCmp = ComponentType<SVGProps<SVGSVGElement>>;

function isSubAgentTool(name: string): boolean {
  return name === "agent_delegate" || name.startsWith("sub_agent");
}

function getToolIcon(name: string): IconCmp {
  if (isSubAgentTool(name)) return AgentsIcon;
  if (name === "workspace.run_check") return ConsoleIcon;
  if (name.startsWith("workspace.")) return LogsIcon;
  if (name.startsWith("memory_")) return BrainIcon;
  if (name.startsWith("skill_")) return SkillsIcon;
  if (name.startsWith("system.") || name.startsWith("security.")) return ShieldIcon;
  if (
    name === "web_search" ||
    name === "web_fetch" ||
    name === "research_search" ||
    name === "github_search"
  ) {
    return SearchIcon;
  }
  if (name === "time.now") return ClockIcon;
  return PluginsIcon;
}

function extractSubAgentSlug(summary: string): string | null {
  try {
    const parsed: unknown = JSON.parse(summary);
    if (!parsed || typeof parsed !== "object") return null;
    const obj = parsed as Record<string, unknown>;
    const candidate = obj.agent ?? obj.target_slug ?? obj.slug;
    return typeof candidate === "string" && candidate.trim() ? candidate.trim() : null;
  } catch {
    return null;
  }
}

function formatJsonOrText(raw: string): string {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return raw;
  }
}

export function ToolActivityCard({ item }: { item: ToolActivityItem }) {
  const [open, setOpen] = useState(false);
  const subAgent = isSubAgentTool(item.name);
  const slug = subAgent ? extractSubAgentSlug(item.summary) : null;
  const Icon = getToolIcon(item.name);
  const label = item.status
    ? `${subAgent ? "Sub-agent" : "Tool"} · ${item.status}`
    : subAgent
      ? item.type === "call"
        ? "Sub-agent"
        : "Sub-agent Result"
      : item.type === "call"
        ? "Tool Call"
        : "Tool Result";
  const tone =
    item.status === "failed"
      ? "error"
      : item.status === "running" || item.status === "cancelled"
        ? "warning"
        : item.status === "completed"
          ? "ok"
          : item.type === "call"
            ? "warning"
            : "ok";

  return (
    <div className={`chat-tool-card ${subAgent ? "chat-tool-card-subagent" : ""}`}>
      <button
        type="button"
        className="chat-tool-trigger"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span className="chat-tool-title">
          <Icon width="14" height="14" />
          <span className="mono">{slug ?? item.name}</span>
          <StatusBadge label={label} tone={tone} />
          {item.durationMs != null ? (
            <span className="chat-tool-meta mono">{item.durationMs} ms</span>
          ) : null}
        </span>
        <ChevronDownIcon className={`chat-tool-chevron ${open ? "chat-tool-chevron-open" : ""}`} />
      </button>
      {open ? (
        <pre className="chat-tool-body mono">{formatJsonOrText(item.summary)}</pre>
      ) : null}
    </div>
  );
}

/** Collapses multiple consecutive tool/sub-agent rows into a single expandable summary pill. */
export function ToolActivityGroup({ items }: { items: ToolActivityItem[] }) {
  const [open, setOpen] = useState(false);
  const [first] = items;
  if (items.length === 1 && first) {
    return <ToolActivityCard item={first} />;
  }

  const subAgentCount = items.filter((i) => isSubAgentTool(i.name)).length;
  const toolCount = items.length - subAgentCount;
  const parts: string[] = [];
  if (toolCount > 0) parts.push(`${toolCount} tool${toolCount === 1 ? "" : "s"}`);
  if (subAgentCount > 0) parts.push(`${subAgentCount} sub-agent${subAgentCount === 1 ? "" : "s"}`);
  const uniqueNames = Array.from(new Set(items.map((i) => i.name))).slice(0, 4);

  return (
    <div className="chat-tool-group">
      <button
        type="button"
        className="chat-tool-group-trigger"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span className="chat-tool-title">
          <span className="chat-tool-icon-stack" aria-hidden="true">
            {uniqueNames.map((name) => {
              const Icon = getToolIcon(name);
              return (
                <span
                  key={name}
                  className={`chat-tool-icon-chip ${isSubAgentTool(name) ? "chat-tool-icon-chip-subagent" : ""}`}
                >
                  <Icon width="12" height="12" />
                </span>
              );
            })}
          </span>
          <span>Used {parts.join(" · ")}</span>
        </span>
        <ChevronDownIcon className={`chat-tool-chevron ${open ? "chat-tool-chevron-open" : ""}`} />
      </button>
      {open ? (
        <div className="chat-tool-group-list">
          {items.map((item) => (
            <ToolActivityCard key={item.id} item={item} />
          ))}
        </div>
      ) : null}
    </div>
  );
}
