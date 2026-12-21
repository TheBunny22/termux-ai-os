import { useEffect, useRef, useState } from "react";
import type { BackendAgent } from "../../api/modules/controlPlane";
import { AgentsIcon, CheckIcon, ChevronDownIcon } from "../../components/ui/Icons";
import { getAgentStateBadge } from "../../utils/agentStateBadge";

interface AgentSelectorProps {
  agents: BackendAgent[];
  selectedAgentId: string;
  onSelect: (agentId: string) => void;
}

export function AgentSelector({ agents, selectedAgentId, onSelect }: AgentSelectorProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const selected = agents.find((a) => a.id === selectedAgentId) ?? agents[0];

  useEffect(() => {
    if (!open) return;
    const handleOutside = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleKey);
    };
  }, [open]);

  if (!selected) return null;
  const selectedBadge = getAgentStateBadge(selected.lifecycle_state);

  return (
    <div ref={rootRef} className="chat-agent-selector">
      <button
        type="button"
        className="chat-agent-trigger"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Select agent, currently ${selected.name}`}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="chat-agent-avatar" aria-hidden="true">
          <AgentsIcon width="15" height="15" />
          <span className={`chat-agent-dot chat-dot-${selectedBadge.tone}`} />
        </span>
        <span className="chat-agent-trigger-text">
          <span className="chat-agent-name">{selected.name}</span>
          <span className="chat-agent-model mono">{selected.model}</span>
        </span>
        <ChevronDownIcon
          className={`chat-tool-chevron ${open ? "chat-tool-chevron-open" : ""}`}
          width="15"
          height="15"
        />
      </button>

      {open ? (
        <ul className="chat-agent-menu" role="listbox" aria-label="Available agents">
          {agents.map((agent) => {
            const active = agent.id === selected.id;
            const badge = getAgentStateBadge(agent.lifecycle_state);
            return (
              <li key={agent.id} role="option" aria-selected={active}>
                <button
                  type="button"
                  className={`chat-agent-option ${active ? "chat-agent-option-active" : ""}`}
                  onClick={() => {
                    onSelect(agent.id);
                    setOpen(false);
                  }}
                >
                  <span className="chat-agent-option-main">
                    <span className="chat-agent-option-name">{agent.name}</span>
                    <span className="chat-agent-option-meta mono">
                      {agent.model} · {badge.label}
                    </span>
                  </span>
                  {active ? <CheckIcon width="15" height="15" className="chat-agent-check" /> : null}
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}
