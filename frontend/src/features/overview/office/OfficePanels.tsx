import { useState, type ReactNode } from "react";
import type { Approval } from "../../../api/modules/agentSetup";
import { runsApi, type BackendTool } from "../../../api/modules/controlPlane";
import { StatusBadge } from "../../../components/ui/StatusBadge";
import { useToast } from "../../../components/ui/ToastProvider";
import type { ProviderConfig } from "../../../types/domain";
import { formatRelativeTime } from "../../../utils/format";
import {
  ACTIVITY_META,
  DEPARTMENTS,
  STATIONS,
  stationOf,
  type FeedEntry,
  type FeedKind,
  type OfficeAgentView,
  type StationId,
  type ToolUse,
} from "./officeModel";

type Navigate = ((path: string) => void) | undefined;

interface PanelProps {
  title: string;
  subtitle: ReactNode;
  badge?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}

function Panel({ title, subtitle, badge, actions, children }: PanelProps) {
  return (
    <div className="grouped-card section-card">
      <div className="toolbar-row">
        <div className="office-panel-title">
          <h3 className="card-heading">{title}</h3>
          <p className="muted-copy">{subtitle}</p>
        </div>
        {badge}
      </div>
      {children}
      {actions ? <div className="action-group">{actions}</div> : null}
    </div>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function FeedRow({ entry, who }: { entry: FeedEntry; who: string | null }) {
  const time = new Date(entry.at).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
  return (
    <li className={`office-feed-row office-feed-${entry.tone}`}>
      <time dateTime={entry.at} className="mono">
        {time}
      </time>
      <span>
        {who ? <strong>{who}: </strong> : null}
        {entry.text}
      </span>
    </li>
  );
}

interface AgentPanelProps {
  view: OfficeAgentView;
  recent: readonly FeedEntry[];
  onNavigate: Navigate;
}

export function AgentPanel({ view, recent, onNavigate }: AgentPanelProps) {
  const { notify } = useToast();
  const [stopping, setStopping] = useState(false);
  const { agent, runId } = view;
  const meta = ACTIVITY_META[view.activity];
  const dept = DEPARTMENTS[view.department];

  const stop = async (id: string) => {
    setStopping(true);
    try {
      await runsApi.cancel(agent.agent_id, id);
      notify("Stop requested.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not stop the run.", "error");
    } finally {
      setStopping(false);
    }
  };

  const actions = onNavigate ? (
    <>
      <button
        type="button"
        className="btn btn-primary btn-compact"
        onClick={() => onNavigate(`/agents/${agent.agent_id}/console`)}
      >
        Open Console
      </button>
      <button
        type="button"
        className="btn btn-secondary btn-compact"
        onClick={() => onNavigate(`/agents/${agent.agent_id}`)}
      >
        Configure
      </button>
      {runId ? (
        <button
          type="button"
          className="btn btn-danger btn-compact"
          disabled={stopping}
          onClick={() => void stop(runId)}
        >
          {stopping ? "Stopping…" : "Stop Run"}
        </button>
      ) : null}
    </>
  ) : null;

  return (
    <Panel
      title={agent.name}
      subtitle={`${dept.role} · ${dept.name}`}
      badge={<StatusBadge label={meta.label} tone={meta.tone} />}
      actions={actions}
    >
      {agent.description ? <p className="muted-copy">{agent.description}</p> : null}
      <dl className="chat-details-grid office-facts">
        <Fact name="Latest Task">{agent.current_task || "No runs yet"}</Fact>
        {view.tool ? <Fact name="Tool Now">{view.tool}</Fact> : null}
        <Fact name="Provider">{agent.provider_name ?? "Unassigned"}</Fact>
        <Fact name="Model">{view.model}</Fact>
        {view.tokens !== null ? (
          <Fact name="Tokens This Run">{view.tokens.toLocaleString()}</Fact>
        ) : null}
        <Fact name="Context (est.)">
          {agent.estimated_input_tokens !== null
            ? `${agent.estimated_input_tokens.toLocaleString()} / ${agent.context_window.toLocaleString()}`
            : `0 / ${agent.context_window.toLocaleString()} cap`}
        </Fact>
        <Fact name="Memories">{agent.memory_count}</Fact>
        <Fact name="Connected Tools">
          {agent.tools.length > 0 ? agent.tools.join(", ") : "None"}
        </Fact>
      </dl>
      {recent.length > 0 ? (
        <ul className="office-feed" aria-label={`Recent activity of ${agent.name}`}>
          {recent.slice(0, 5).map((entry) => (
            <FeedRow key={entry.id} entry={entry} who={null} />
          ))}
        </ul>
      ) : null}
    </Panel>
  );
}

interface ToolsPanelProps {
  tools: readonly BackendTool[];
  uses: readonly ToolUse[];
  views: readonly OfficeAgentView[];
  active: ReadonlySet<string>;
}

export function ToolsPanel({ tools, uses, views, active }: ToolsPanelProps) {
  const [chosen, setChosen] = useState<string | null>(null);
  const tool = tools.find((t) => t.name === chosen) ?? null;
  const history = uses.filter((u) => u.tool === chosen);
  const last = history[0];
  const names = new Map(views.map((v) => [v.agent.agent_id, v.agent.name]));
  const groups = (Object.keys(STATIONS) as StationId[])
    .map((id) => ({ id, items: tools.filter((t) => stationOf(t.name, t.source_type) === id) }))
    .filter((g) => g.items.length > 0);
  const stateOf = (t: BackendTool) =>
    !t.enabled ? "Turned off" : !t.available ? "Not loaded" : active.has(t.name) ? "In use" : "Ready";

  return (
    <Panel title="Tool Room" subtitle={`${tools.length} registered tools. Choose one for details.`}>
      {groups.map((group) => (
        <div key={group.id}>
          <h4 className="office-group-title">{STATIONS[group.id]}</h4>
          <div className="action-group">
            {group.items.map((t) => (
              <button
                key={t.id}
                type="button"
                className={`btn btn-compact ${chosen === t.name ? "btn-primary" : "btn-secondary"}`}
                aria-pressed={chosen === t.name}
                onClick={() => setChosen(t.name)}
              >
                {t.name}
                {stateOf(t) === "Ready" ? "" : ` · ${stateOf(t).toLowerCase()}`}
              </button>
            ))}
          </div>
        </div>
      ))}
      {tool ? (
        <>
          <p className="muted-copy">{tool.description}</p>
          <dl className="chat-details-grid office-facts">
            <Fact name="Status">{stateOf(tool)}</Fact>
            <Fact name="Risk">{tool.risk_level}</Fact>
            <Fact name="Source">{tool.source_type}</Fact>
            <Fact name="Granted To">
              {views
                .filter((v) => v.agent.tools.includes(tool.name))
                .map((v) => v.agent.name)
                .join(", ") || "Nobody"}
            </Fact>
            <Fact name="Recent Uses">
              {`${history.length} (${history.filter((u) => u.status !== "ok").length} not ok)`}
            </Fact>
            <Fact name="Last Use">
              {last
                ? `${last.status}, ${formatRelativeTime(last.at)}, ${names.get(last.agentId ?? "") ?? "unknown agent"}`
                : "None in the recent log"}
            </Fact>
          </dl>
        </>
      ) : null}
    </Panel>
  );
}

interface ProvidersPanelProps {
  providers: readonly ProviderConfig[];
  views: readonly OfficeAgentView[];
  onNavigate: Navigate;
}

function providerBadge(p: ProviderConfig) {
  if (!p.enabled) return <StatusBadge label="Disabled" tone="muted" />;
  if (p.lastTestStatus === "ok") return <StatusBadge label="Last Test OK" tone="ok" />;
  if (p.lastTestStatus === "error") return <StatusBadge label="Last Test Failed" tone="error" />;
  return <StatusBadge label="Untested" tone="warning" />;
}

export function ProvidersPanel({ providers, views, onNavigate }: ProvidersPanelProps) {
  return (
    <Panel
      title="AI Providers"
      subtitle="Who uses which model."
      actions={
        onNavigate ? (
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={() => onNavigate("/providers")}
          >
            Manage Providers
          </button>
        ) : null
      }
    >
      <ul className="office-list">
        {providers.map((p) => {
          const staff = views.filter((v) => v.agent.provider_id === p.id);
          const open = staff.filter((v) => v.usesProvider).length;
          return (
            <li key={p.id}>
              <div className="toolbar-row">
                <strong>{p.name}</strong>
                {providerBadge(p)}
              </div>
              <p className="muted-copy">
                {open > 0 ? `Open requests: ${open}. ` : ""}
                {staff.length > 0
                  ? staff.map((v) => `${v.agent.name} (${v.model})`).join(", ")
                  : "No agent uses it."}
              </p>
              {p.lastTestError ? <p className="text-error">{p.lastTestError}</p> : null}
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

interface ApprovalsPanelProps {
  approvals: readonly Approval[];
  onReview: () => void;
}

export function ApprovalsPanel({ approvals, onReview }: ApprovalsPanelProps) {
  const waiting = approvals.length > 0;
  return (
    <Panel
      title="Approval Desk"
      subtitle={waiting ? "These runs stand still until you decide." : "Nothing is waiting for you."}
      actions={
        waiting ? (
          <button type="button" className="btn btn-primary btn-compact" onClick={onReview}>
            Review and Decide
          </button>
        ) : null
      }
    >
      {waiting ? (
        <ul className="office-list">
          {approvals.map((a) => (
            <li key={a.id}>
              <div className="toolbar-row">
                <strong>{`${a.agent_name}: ${a.tool_name}`}</strong>
                <StatusBadge
                  label={`Risk: ${a.risk_level}`}
                  tone={a.risk_level === "high" ? "error" : "warning"}
                />
              </div>
              <p className="muted-copy">
                {`Asked ${formatRelativeTime(a.created_at)}. Not run without an answer by ${new Date(a.expires_at).toLocaleTimeString()}.`}
              </p>
            </li>
          ))}
        </ul>
      ) : null}
    </Panel>
  );
}

type FeedFilter = FeedKind | "all" | "problems";

const FEED_FILTERS: Record<FeedFilter, string> = {
  all: "All events",
  run: "Tasks",
  tool: "Tools",
  handoff: "Hand-offs",
  approval: "Approvals",
  model: "Model requests",
  problems: "Problems only",
};

interface ActivityFeedProps {
  feed: readonly FeedEntry[];
  views: readonly OfficeAgentView[];
}

export function ActivityFeed({ feed, views }: ActivityFeedProps) {
  const [kind, setKind] = useState<FeedFilter>("all");
  const [agentId, setAgentId] = useState("");
  const names = new Map(views.map((v) => [v.agent.agent_id, v.agent.name]));
  const rows = feed.filter((e) => {
    const fits = kind === "all" || (kind === "problems" ? e.tone === "error" : e.kind === kind);
    return fits && (!agentId || e.agentId === agentId);
  });
  return (
    <div className="grouped-card section-card">
      <div className="toolbar-row">
        <h3 className="card-heading">Office Activity</h3>
        <div className="office-filters">
          <select
            className="input"
            aria-label="Filter activity by event"
            value={kind}
            onChange={(e) => setKind(e.target.value as FeedFilter)}
          >
            {Object.entries(FEED_FILTERS).map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
          <select
            className="input"
            aria-label="Filter activity by agent"
            value={agentId}
            onChange={(e) => setAgentId(e.target.value)}
          >
            <option value="">Everyone</option>
            {views.map((v) => (
              <option key={v.agent.agent_id} value={v.agent.agent_id}>
                {v.agent.name}
              </option>
            ))}
          </select>
        </div>
      </div>
      {rows.length === 0 ? (
        <p className="muted-copy">No matching events yet.</p>
      ) : (
        <ul className="office-feed office-feed-scroll" tabIndex={0} aria-label="Office activity">
          {rows.map((entry) => (
            <FeedRow
              key={entry.id}
              entry={entry}
              who={entry.agentId ? (names.get(entry.agentId) ?? "Former agent") : "System"}
            />
          ))}
        </ul>
      )}
    </div>
  );
}
