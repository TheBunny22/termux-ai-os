/**
 * Live state of the AI office, derived only from the workforce snapshot and real run events.
 * Nothing in here changes the runtime, and nothing is invented: when the backend does not say
 * what an agent is doing, the agent shows a general state.
 */
import type { WorkforceAgentSnapshot } from "../../../api/modules/agentCore";
import type { BackendTool } from "../../../api/modules/controlPlane";
import type { WsEnvelope } from "../../../api/ws";

export type OfficeActivity =
  | "idle"
  | "queued"
  | "preparing"
  | "thinking"
  | "planning"
  | "searching"
  | "reading"
  | "coding"
  | "testing"
  | "remembering"
  | "delegating"
  | "tool"
  | "processing"
  | "approval"
  | "completed"
  | "failed"
  | "cancelled";

export type Tone = "ok" | "warning" | "error" | "muted";

export const ACTIVITY_META: Record<OfficeActivity, { label: string; tone: Tone }> = {
  idle: { label: "Idle", tone: "muted" },
  queued: { label: "Queued", tone: "warning" },
  preparing: { label: "Preparing", tone: "warning" },
  thinking: { label: "Thinking", tone: "warning" },
  planning: { label: "Planning", tone: "warning" },
  searching: { label: "Searching", tone: "warning" },
  reading: { label: "Reading", tone: "warning" },
  coding: { label: "Editing Files", tone: "warning" },
  testing: { label: "Running Checks", tone: "warning" },
  remembering: { label: "Using Memory", tone: "warning" },
  delegating: { label: "Delegating", tone: "warning" },
  tool: { label: "Using Tools", tone: "warning" },
  processing: { label: "Processing", tone: "warning" },
  approval: { label: "Needs Approval", tone: "warning" },
  completed: { label: "Completed", tone: "ok" },
  failed: { label: "Failed", tone: "error" },
  cancelled: { label: "Cancelled", tone: "muted" },
};

const RESTING = new Set<OfficeActivity>(["idle", "completed", "failed", "cancelled"]);

export function isBusy(activity: OfficeActivity): boolean {
  return !RESTING.has(activity);
}

/** The visible action that belongs to a tool. Unknown tools get the general one. */
export function toolActivity(tool: string): OfficeActivity {
  if (tool === "agent_delegate") return "delegating";
  if (tool.startsWith("memory_")) return "remembering";
  if (tool.endsWith("_search")) return "searching";
  if (tool === "web_fetch" || tool === "skill_load") return "reading";
  if (tool === "workspace.write_file" || tool === "workspace.apply_patch") return "coding";
  if (tool === "workspace.run_check") return "testing";
  if (tool.startsWith("workspace.")) return "reading";
  return "tool";
}

function phaseActivity(phase: string, tool: string | null): OfficeActivity {
  switch (phase) {
    case "queued":
      return "queued";
    case "initializing":
    case "retrieving_memory":
    case "building_context":
    case "context_compaction":
    case "context_ready":
      return "preparing";
    case "planning":
      return "planning";
    case "connecting_provider":
    case "generating_response":
    case "executing":
    case "running":
      return "thinking";
    case "waiting_approval":
      return "approval";
    case "tool_running":
    case "tool_call":
      return tool ? toolActivity(tool) : "tool";
    case "processing_results":
    case "evaluating_progress":
    case "tool_skipped":
    case "saving":
    case "cancel_requested":
      return "processing";
    case "completed":
      return "completed";
    case "failed":
    case "timed_out":
      return "failed";
    case "cancelled":
      return "cancelled";
    default:
      return "idle";
  }
}

/* ── Departments ─────────────────────────────────────────────────────────── */

export type DepartmentId =
  | "orchestration"
  | "research"
  | "engineering"
  | "architecture"
  | "quality"
  | "business"
  | "general";

export const DEPARTMENTS: Record<DepartmentId, { name: string; role: string; color: string }> = {
  orchestration: { name: "Orchestration", role: "Operations Manager", color: "#2f55c9" },
  research: { name: "Research", role: "Research Analyst", color: "#8b5cd6" },
  engineering: { name: "Engineering", role: "Software Developer", color: "#d98a00" },
  architecture: { name: "Architecture", role: "Software Architect", color: "#2f8fdb" },
  quality: { name: "Quality", role: "QA Engineer", color: "#5b5fd0" },
  business: { name: "Business", role: "Business Analyst", color: "#b8922a" },
  general: { name: "General", role: "Assistant", color: "#64748b" },
};

const DEPARTMENT_WORDS: ReadonlyArray<[DepartmentId, RegExp]> = [
  ["orchestration", /orchestrat|chief of staff|coordinator|team lead/],
  ["architecture", /architect/],
  ["quality", /quality|\bqa\b|tester|testing/],
  ["engineering", /engineer|developer|coding|programmer/],
  ["business", /business|sales|marketing|finance|commercial/],
  ["research", /research|intelligence|analyst/],
];

/** The registry stores no department, so it follows from the name, then the description. */
export function departmentOf(
  agent: Pick<WorkforceAgentSnapshot, "slug" | "name" | "description" | "tools">,
): DepartmentId {
  for (const text of [`${agent.slug} ${agent.name}`, agent.description]) {
    const low = text.toLowerCase();
    const hit = DEPARTMENT_WORDS.find(([, words]) => words.test(low));
    if (hit) return hit[0];
  }
  if (agent.tools.includes("research_search")) return "research";
  if (agent.tools.includes("workspace.write_file")) return "engineering";
  return "general";
}

/* ── Tool stations ───────────────────────────────────────────────────────── */

export type StationId = "web" | "files" | "checks" | "memory" | "teamwork" | "extensions" | "other";

export const STATIONS: Record<StationId, string> = {
  web: "Web & Search",
  files: "Files",
  checks: "Checks",
  memory: "Memory & Skills",
  teamwork: "Teamwork",
  extensions: "Plugins & MCP",
  other: "Utilities",
};

export function stationOf(tool: string, sourceType?: BackendTool["source_type"]): StationId {
  if (sourceType === "plugin" || sourceType === "mcp") return "extensions";
  if (tool === "agent_delegate") return "teamwork";
  if (tool.startsWith("memory_") || tool === "skill_load") return "memory";
  if (tool === "web_fetch" || tool.endsWith("_search")) return "web";
  if (tool === "workspace.run_check" || tool.startsWith("security.")) return "checks";
  if (tool.startsWith("workspace.")) return "files";
  return "other";
}

/* ── Live runs ───────────────────────────────────────────────────────────── */

export interface LiveRun {
  runId: string;
  agentId: string;
  phase: string;
  /** The tool that is running or waiting for approval right now. */
  tool: string | null;
  model: string | null;
  tokens: number | null;
  lastSequence: number;
  /** Order in which events arrived; the agent shows its newest run. */
  touched: number;
  finished: boolean;
}

export type HandoffStatus = "active" | "completed" | "failed" | "cancelled";

export interface Handoff {
  id: string;
  leadRunId: string;
  fromAgentId: string;
  toSlug: string;
  status: HandoffStatus;
}

export type FeedKind = "run" | "tool" | "handoff" | "approval" | "model";

export interface FeedEntry {
  id: string;
  at: string;
  agentId: string | null;
  /** The run the entry belongs to; stored log lines have none. */
  runId?: string;
  kind: FeedKind;
  tone: Tone;
  text: string;
  tool: string | null;
}

export interface ToolUse {
  tool: string;
  status: string;
  at: string;
  agentId: string | null;
}

export type CallStatus = "running" | "waiting" | "ok" | "failed" | "skipped";

/** One real tool call from its start to its result. Arguments and results are left out on purpose. */
export interface ToolCall {
  id: string;
  runId: string;
  agentId: string;
  tool: string;
  status: CallStatus;
  durationMs: number | null;
}

export const isOpenCall = (call: ToolCall): boolean => call.status === "running" || call.status === "waiting";

export function callText(call: ToolCall): string {
  if (call.status === "running") return "Running";
  if (call.status === "waiting") return "Needs approval";
  if (call.status === "skipped") return "Not run";
  const took = call.durationMs === null ? "" : call.durationMs < 1000 ? ` in ${Math.round(call.durationMs)} ms` : ` in ${(call.durationMs / 1000).toFixed(1)} s`;
  return `${call.status === "ok" ? "Done" : "Failed"}${took}`;
}

export interface OfficeLiveState {
  calls: ToolCall[];
  runs: Record<string, LiveRun>;
  handoffs: Handoff[];
  feed: FeedEntry[];
  toolUses: ToolUse[];
  counter: number;
}

export const EMPTY_LIVE: OfficeLiveState = {
  calls: [],
  runs: {},
  handoffs: [],
  feed: [],
  toolUses: [],
  counter: 0,
};

const FEED_LIMIT = 80;
const FINISHED_RUN_LIMIT = 40;
const TERMINAL_EVENTS = new Set(["run.completed", "run.failed", "run.cancelled"]);

const text = (value: unknown): string | null =>
  typeof value === "string" && value ? value : null;

function duration(ms: unknown): string {
  if (typeof ms !== "number") return "";
  return ms < 1000 ? ` in ${ms} ms` : ` in ${(ms / 1000).toFixed(1)} s`;
}

/** Feed text uses names and statuses only. Tool arguments and results are never shown. */
function feedFor(evt: WsEnvelope): Omit<FeedEntry, "id" | "at" | "agentId" | "runId"> | null {
  const p = evt.payload;
  const tool = text(p.tool_name);
  switch (evt.type) {
    case "run.queued":
      return { kind: "run", tone: "muted", text: "Received a task", tool: null };
    case "run.completed":
      return p.empty_response === true
        ? { kind: "run", tone: "warning", text: "Finished without an answer", tool: null }
        : { kind: "run", tone: "ok", text: `Finished${duration(p.latency_ms)}`, tool: null };
    case "run.failed": {
      const code = text(p.error_code);
      return { kind: "run", tone: "error", text: code ? `Failed: ${code}` : "Failed", tool: null };
    }
    case "run.cancelled":
      return { kind: "run", tone: "muted", text: "Cancelled", tool: null };
    case "run.tool_call":
      return tool ? { kind: "tool", tone: "muted", text: `Started ${tool}`, tool } : null;
    case "run.tool_result": {
      if (!tool) return null;
      const status = text(p.status) ?? "unknown";
      const took = duration(p.duration_ms);
      if (status === "ok") return { kind: "tool", tone: "ok", text: `${tool} finished${took}`, tool };
      const word = status === "timed_out" ? "timed out" : "failed";
      return { kind: "tool", tone: "error", text: `${tool} ${word}${took}`, tool };
    }
    case "run.status":
      if (p.stage === "waiting_approval") {
        return { kind: "approval", tone: "warning", text: `Waits for approval of ${tool ?? "a tool"}`, tool };
      }
      if (p.stage === "tool_skipped") {
        return { kind: "tool", tone: "warning", text: `${tool ?? "A tool"} was not run`, tool };
      }
      if (p.stage === "connecting_provider") {
        const model = text(p.model);
        return { kind: "model", tone: "muted", text: model ? `Asked ${model}` : "Asked the model", tool: null };
      }
      return null;
    case "subagent.started":
    case "subagent.completed":
    case "subagent.failed":
    case "subagent.cancelled": {
      const slug = text(p.subagent_slug) ?? "a teammate";
      const table = {
        "subagent.started": ["muted", `Handed a task to ${slug}`],
        "subagent.completed": ["ok", `Got an answer from ${slug}`],
        "subagent.failed": ["error", `${slug} could not finish the task`],
        "subagent.cancelled": ["muted", `Task for ${slug} was cancelled`],
      } as const;
      const [tone, line] = table[evt.type];
      return { kind: "handoff", tone, text: line, tool: null };
    }
    default:
      return null;
  }
}

const CALL_LIMIT = 30;

/** Follow each tool call. A call that waits for approval is the same call once it runs. */
function trackCalls(calls: ToolCall[], evt: WsEnvelope, runId: string, agentId: string): ToolCall[] {
  const p = evt.payload;
  if (TERMINAL_EVENTS.has(evt.type)) {
    return calls.some((c) => c.runId === runId && isOpenCall(c))
      ? calls.map((c) => (c.runId === runId && isOpenCall(c) ? { ...c, status: "skipped" as const } : c))
      : calls;
  }
  const tool = text(p.tool_name);
  if (!tool) return calls;
  let status: CallStatus;
  if (evt.type === "run.tool_call") status = "running";
  else if (evt.type === "run.tool_result") status = p.status === "ok" ? "ok" : "failed";
  else if (evt.type === "run.status" && p.stage === "waiting_approval") status = "waiting";
  else if (evt.type === "run.status" && p.stage === "tool_skipped") status = "skipped";
  else return calls;

  const same = (c: ToolCall) => c.runId === runId && c.tool === tool;
  // A second start while the first one runs is a second call. Everything else continues an open one.
  const index = calls.findIndex((c) => same(c) && (status === "running" ? c.status === "waiting" : isOpenCall(c)));
  const durationMs = typeof p.duration_ms === "number" ? p.duration_ms : null;
  if (index >= 0) return calls.map((c, i) => (i === index ? { ...c, status, durationMs } : c));
  return [...calls, { id: evt.id, runId, agentId, tool, status, durationMs }].slice(-CALL_LIMIT);
}

function pruneRuns(runs: Record<string, LiveRun>): Record<string, LiveRun> {
  const finished = Object.values(runs)
    .filter((r) => r.finished)
    .sort((a, b) => b.touched - a.touched);
  if (finished.length <= FINISHED_RUN_LIMIT) return runs;
  const drop = new Set(finished.slice(FINISHED_RUN_LIMIT).map((r) => r.runId));
  return Object.fromEntries(Object.entries(runs).filter(([id]) => !drop.has(id)));
}

/**
 * Apply one realtime event. Returns the same object when the event changes nothing: the server
 * sends every run event on two channels, and reconnects can repeat or reorder them.
 */
export function applyOfficeEvent(state: OfficeLiveState, evt: WsEnvelope): OfficeLiveState {
  const isRun = evt.type.startsWith("run.");
  if (!isRun && !evt.type.startsWith("subagent.")) return state;
  if (evt.type === "run.token" || !evt.channel.startsWith("agent:")) return state;
  const p = evt.payload;
  const runId = text(p.run_id);
  const agentId = text(p.agent_id);
  if (!runId || !agentId) return state;

  const known = state.runs[runId];
  if (known?.finished) return state;
  // Tool events carry no sequence; the others must move forward.
  const sequence = evt.sequence ?? (typeof p.sequence === "number" ? p.sequence : null);
  if (known && sequence !== null && sequence <= known.lastSequence) return state;

  const counter = state.counter + 1;
  const run: LiveRun = known
    ? { ...known }
    : {
        runId,
        agentId,
        phase: "running",
        tool: null,
        model: null,
        tokens: null,
        lastSequence: 0,
        touched: counter,
        finished: false,
      };
  run.touched = counter;
  if (sequence !== null) run.lastSequence = sequence;
  run.model = text(p.model) ?? run.model;
  if (typeof p.total_tokens === "number") run.tokens = p.total_tokens;

  let { handoffs, toolUses } = state;
  if (evt.type === "run.queued") run.phase = "queued";
  else if (evt.type === "run.started") run.phase = "initializing";
  else if (evt.type === "run.status") {
    run.phase = text(p.stage) ?? run.phase;
    if (run.phase === "tool_running" || run.phase === "waiting_approval") {
      run.tool = text(p.tool_name) ?? run.tool;
    } else run.tool = null;
  } else if (evt.type === "run.tool_call") {
    run.phase = "tool_running";
    run.tool = text(p.tool_name);
  } else if (evt.type === "run.tool_result") {
    run.phase = "processing_results";
    run.tool = null;
    const tool = text(p.tool_name);
    if (tool) {
      const use = { tool, status: text(p.status) ?? "unknown", at: evt.timestamp, agentId };
      toolUses = [use, ...toolUses].slice(0, FEED_LIMIT);
    }
  } else if (TERMINAL_EVENTS.has(evt.type)) {
    run.phase = text(p.status) ?? evt.type.slice(4);
    run.tool = null;
    run.finished = true;
    handoffs = handoffs.filter((h) => h.leadRunId !== runId);
  } else if (evt.type.startsWith("subagent.")) {
    const id = text(p.subagent_run_id);
    const toSlug = text(p.subagent_slug);
    if (id && toSlug) {
      const word = evt.type.slice("subagent.".length);
      const status: HandoffStatus = word === "started" ? "active" : (word as HandoffStatus);
      handoffs = [
        ...handoffs.filter((h) => h.id !== id),
        { id, leadRunId: runId, fromAgentId: agentId, toSlug, status },
      ];
    }
  }

  const line = feedFor(evt);
  const feed = line
    ? [{ id: evt.id, at: evt.timestamp, agentId, runId, ...line }, ...state.feed].slice(0, FEED_LIMIT)
    : state.feed;
  return { runs: pruneRuns({ ...state.runs, [runId]: run }), handoffs, feed, toolUses, counter, calls: trackCalls(state.calls, evt, runId, agentId) };
}

export interface StoredLog {
  id: number;
  category: string;
  agentId: string | null;
  source: string;
  level: string;
  message: string;
  createdAt: string;
}

const LOG_SOURCES = /^(run\.(queued|completed|failed|cancelled)|subagent\.|tool\.)/;

/** Fill the feed with events from before this page was open. */
export function seedFromLogs(logs: readonly StoredLog[]): Pick<OfficeLiveState, "feed" | "toolUses"> {
  const feed: FeedEntry[] = [];
  const toolUses: ToolUse[] = [];
  for (const log of logs) {
    if (!["run", "tool"].includes(log.category) || !LOG_SOURCES.test(log.source)) continue;
    const match = /^Tool '([^']+)' -> (\w+)/.exec(log.message);
    const tool = match?.[1] ?? null;
    if (match && tool) {
      toolUses.push({ tool, status: match[2]!, at: log.createdAt, agentId: log.agentId });
    }
    const bad = log.level === "error" || log.level === "warning";
    const done = log.source === "run.completed" || log.source === "subagent.completed";
    feed.push({
      id: `log-${log.id}`,
      at: log.createdAt,
      agentId: log.agentId,
      kind: log.source.startsWith("subagent.") ? "handoff" : tool ? "tool" : "run",
      tone: bad ? "error" : done || match?.[2] === "ok" ? "ok" : "muted",
      text: log.message,
      tool,
    });
  }
  return { feed: feed.slice(0, FEED_LIMIT), toolUses: toolUses.slice(0, FEED_LIMIT) };
}

/* ── What each agent shows ───────────────────────────────────────────────── */

export interface OfficeAgentView {
  agent: WorkforceAgentSnapshot;
  department: DepartmentId;
  activity: OfficeActivity;
  tool: string | null;
  model: string;
  runId: string | null;
  tokens: number | null;
  /** True while a request to the model is open. */
  usesProvider: boolean;
}

const RUN_OVER = new Set(["completed", "failed", "cancelled", "timed_out"]);

export function viewAgent(
  agent: WorkforceAgentSnapshot,
  live: OfficeLiveState,
  waitingTool: string | null,
): OfficeAgentView {
  const mine = Object.values(live.runs).filter((r) => r.agentId === agent.agent_id);
  // A run that still works wins over a finished one, then the newest wins.
  const run = mine.sort(
    (a, b) => Number(a.finished) - Number(b.finished) || b.touched - a.touched,
  )[0];
  const snapshotOver = RUN_OVER.has(agent.latest_run_status ?? "");
  // The stored status is final. It corrects a live run whose last event was lost.
  const useLive = run && !(run.runId === agent.latest_run_id && snapshotOver && !run.finished);

  const phase = useLive
    ? run.phase
    : snapshotOver
      ? agent.latest_run_status!
      : (agent.current_phase ?? agent.latest_run_status ?? "idle").toLowerCase();
  let tool = useLive ? run.tool : null;
  let activity = phaseActivity(phase, tool);
  const crashed = agent.lifecycle_state === "error" || agent.lifecycle_state === "crashed";
  if (!isBusy(activity) && crashed) activity = "failed";
  if (waitingTool && isBusy(activity)) {
    activity = "approval";
    tool = waitingTool;
  }
  return {
    agent,
    department: departmentOf(agent),
    activity,
    tool,
    model: (useLive && run.model) || agent.model,
    runId: isBusy(activity) ? (useLive ? run.runId : agent.latest_run_id) : null,
    tokens: useLive ? run.tokens : null,
    usesProvider: phase === "connecting_provider" || phase === "generating_response",
  };
}

const MIN_ZOOM = 0.5;
const MAX_ZOOM = 3;

export function clampZoom(zoom: number): number {
  return Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, Number(zoom.toFixed(2))));
}
