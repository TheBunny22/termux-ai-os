import { useState } from "react";
import { ChevronDownIcon, PluginsIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";

export interface ToolActivityItem {
  id: string;
  type: "call" | "result";
  name: string;
  summary: string;
  durationMs?: number | null;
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
  const label = item.type === "call" ? "Tool Call" : "Tool Result";

  return (
    <div className="chat-tool-card">
      <button
        type="button"
        className="chat-tool-trigger"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span className="chat-tool-title">
          <PluginsIcon width="14" height="14" />
          <span className="mono">{item.name}</span>
          <StatusBadge label={label} tone={item.type === "call" ? "warning" : "ok"} />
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
