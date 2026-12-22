import { useState } from "react";
import type { WorkforceAgentSnapshot } from "../../api/modules/agentCore";
import { StatusBadge } from "../../components/ui/StatusBadge";

type OfficeVisualState =
  | "idle"
  | "queued"
  | "initializing"
  | "thinking"
  | "tool_running"
  | "processing"
  | "completed"
  | "failed";

function deriveVisualState(agent: WorkforceAgentSnapshot): OfficeVisualState {
  const phase = (agent.current_phase ?? agent.latest_run_status ?? "idle").toLowerCase();
  if (phase === "queued") return "queued";
  if (phase === "initializing" || phase === "retrieving_memory" || phase === "building_context") {
    return "initializing";
  }
  if (phase === "planning" || phase === "generating_response" || phase === "executing") {
    return "thinking";
  }
  if (phase === "tool_running" || phase === "tool_call") return "tool_running";
  if (phase === "processing_results" || phase === "evaluating_progress" || phase === "saving") {
    return "processing";
  }
  if (phase === "completed") return "completed";
  if (phase === "failed" || phase === "timed_out" || agent.lifecycle_state === "error") {
    return "failed";
  }
  return "idle";
}

function deskRoleLabel(agent: WorkforceAgentSnapshot): string {
  if (agent.tools.some((t) => t.includes("research") || t.includes("web_"))) return "Research Desk";
  if (agent.tools.some((t) => t.startsWith("workspace."))) return "Coding Desk";
  return "Assistant Desk";
}

const STATE_LABELS: Record<OfficeVisualState, { label: string; tone: "ok" | "warning" | "error" | "muted" }> = {
  idle: { label: "Idle", tone: "muted" },
  queued: { label: "Queued", tone: "warning" },
  initializing: { label: "Preparing", tone: "warning" },
  thinking: { label: "Thinking", tone: "warning" },
  tool_running: { label: "Using Tools", tone: "warning" },
  processing: { label: "Processing", tone: "warning" },
  completed: { label: "Completed", tone: "ok" },
  failed: { label: "Failed", tone: "error" },
};

function AgentDoodleSvg({ state }: { state: OfficeVisualState }) {
  const isWorking =
    state === "initializing" ||
    state === "thinking" ||
    state === "tool_running" ||
    state === "processing";
  const accent =
    state === "failed"
      ? "var(--error-text)"
      : state === "completed"
        ? "var(--success-text)"
        : isWorking
          ? "var(--accent)"
          : "var(--label-secondary)";

  return (
    <svg
      viewBox="0 0 120 84"
      className={`office-doodle-svg ${isWorking ? "office-doodle-working" : ""}`}
      aria-hidden="true"
    >
      {/* Desk surface */}
      <rect x="14" y="56" width="92" height="8" rx="3" fill="var(--bg-elevated)" stroke="var(--border-subtle)" strokeWidth="1.5" />
      <rect x="22" y="64" width="6" height="14" rx="2" fill="var(--border-subtle)" />
      <rect x="92" y="64" width="6" height="14" rx="2" fill="var(--border-subtle)" />
      {/* Monitor */}
      <rect x="44" y="34" width="32" height="20" rx="3" fill="var(--bg-surface)" stroke={accent} strokeWidth="1.8" />
      <line x1="50" y1="41" x2="70" y2="41" stroke={accent} strokeWidth="1.5" strokeLinecap="round" />
      <line x1="50" y1="46" x2="64" y2="46" stroke="var(--label-secondary)" strokeWidth="1.5" strokeLinecap="round" />
      {/* Agent head & shoulders */}
      <circle cx="30" cy="34" r="9" fill="var(--bg-surface)" stroke={accent} strokeWidth="1.8" />
      <circle cx="27" cy="33" r="1.3" fill={accent} />
      <circle cx="33" cy="33" r="1.3" fill={accent} />
      <path d="M19 55c0-7 5-11 11-11s11 4 11 11" fill="var(--bg-surface)" stroke={accent} strokeWidth="1.8" />
      {/* State indicator bubble */}
      {state === "thinking" || state === "queued" ? (
        <g className="office-bubble">
          <circle cx="88" cy="22" r="9" fill="var(--bg-surface)" stroke="var(--accent)" strokeWidth="1.5" />
          <circle cx="85" cy="22" r="1.2" fill="var(--accent)" />
          <circle cx="88" cy="22" r="1.2" fill="var(--accent)" />
          <circle cx="91" cy="22" r="1.2" fill="var(--accent)" />
        </g>
      ) : null}
      {state === "tool_running" ? (
        <g className="office-gear">
          <circle cx="89" cy="22" r="7" fill="none" stroke="var(--accent)" strokeWidth="2" strokeDasharray="3 2" />
          <circle cx="89" cy="22" r="2.5" fill="var(--accent)" />
        </g>
      ) : null}
      {state === "completed" ? (
        <path d="M83 22l4 4 8-8" fill="none" stroke="var(--success-text)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      ) : null}
      {state === "failed" ? (
        <path d="M84 18l8 8M92 18l-8 8" fill="none" stroke="var(--error-text)" strokeWidth="2.2" strokeLinecap="round" />
      ) : null}
    </svg>
  );
}

interface WorkforceOfficeProps {
  agents: WorkforceAgentSnapshot[];
  memoriesTotal: number;
  toolsEnabled: number;
  onNavigate?: (path: string) => void;
}

export function WorkforceOffice({
  agents,
  memoriesTotal,
  toolsEnabled,
  onNavigate,
}: WorkforceOfficeProps) {
  const [selectedId, setSelectedId] = useState<string | null>(agents[0]?.agent_id ?? null);
  const selected = agents.find((a) => a.agent_id === selectedId) ?? agents[0] ?? null;

  return (
    <section className="section-block" aria-labelledby="workforce-office-heading">
      <div className="section-header">
        <h2 id="workforce-office-heading">AI Workforce Office (Live)</h2>
        <span className="muted-copy mono">
          {toolsEnabled} tools · {memoriesTotal} memories
        </span>
      </div>

      {agents.length === 0 ? (
        <div className="grouped-card" style={{ padding: "1rem" }}>
          <p className="muted-copy">No registered agents yet. Create one to populate the office.</p>
        </div>
      ) : (
        <div className="office-grid">
          {agents.map((agent) => {
            const vstate = deriveVisualState(agent);
            const badge = STATE_LABELS[vstate];
            const isSelected = selected?.agent_id === agent.agent_id;
            return (
              <button
                key={agent.agent_id}
                type="button"
                className={`office-desk-card ${isSelected ? "office-desk-card-selected" : ""}`}
                onClick={() => setSelectedId(agent.agent_id)}
                aria-pressed={isSelected}
              >
                <div className="office-desk-top">
                  <span className="row-title">{agent.name}</span>
                  <StatusBadge label={badge.label} tone={badge.tone} />
                </div>
                <AgentDoodleSvg state={vstate} />
                <div className="office-desk-meta">
                  <span className="mono">{deskRoleLabel(agent)} · {agent.provider_name ?? "No provider"}</span>
                  <span className="mono">{agent.model}</span>
                  <span>{agent.tool_count} tools · {agent.memory_count} memories</span>
                </div>
              </button>
            );
          })}
        </div>
      )}

      {selected ? (
        <div className="grouped-card section-card" style={{ marginTop: "0.75rem" }}>
          <div className="toolbar-row">
            <div>
              <h3 className="card-heading">{selected.name}</h3>
              <p className="muted-copy">
                {selected.provider_name ?? "Unassigned"} · <span className="mono">{selected.model}</span>
                {selected.profile_id ? ` · profile: ${selected.profile_id}` : ""}
              </p>
            </div>
            {onNavigate ? (
              <div className="action-group">
                <button
                  type="button"
                  className="btn btn-secondary btn-compact"
                  onClick={() => onNavigate(`/agents/${selected.agent_id}`)}
                >
                  Configure
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-compact"
                  onClick={() => onNavigate(`/agents/${selected.agent_id}/console`)}
                >
                  Open Console
                </button>
              </div>
            ) : null}
          </div>
          <dl className="chat-details-grid">
            <div>
              <dt>Latest Task</dt>
              <dd>{selected.current_task || "No runs yet"}</dd>
            </div>
            <div>
              <dt>Context (est.)</dt>
              <dd className="mono">
                {selected.estimated_input_tokens !== null
                  ? `${selected.estimated_input_tokens.toLocaleString()} / ${selected.context_window.toLocaleString()}`
                  : `0 / ${selected.context_window.toLocaleString()} cap`}
              </dd>
            </div>
            <div>
              <dt>Connected Tools</dt>
              <dd className="mono">{selected.tools.length > 0 ? selected.tools.join(", ") : "None"}</dd>
            </div>
          </dl>
        </div>
      ) : null}
    </section>
  );
}
