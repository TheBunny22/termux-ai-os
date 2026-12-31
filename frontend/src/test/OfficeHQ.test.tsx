import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { WorkforceAgentSnapshot } from "../api/modules/agentCore";
import { RealtimeClient, type WsEnvelope } from "../api/ws";
import {
  ACTIVITY_META,
  applyOfficeEvent,
  departmentOf,
  EMPTY_LIVE,
  seedFromLogs,
  stationOf,
  toolActivity,
  viewAgent,
  type OfficeLiveState,
} from "../features/overview/office/officeModel";
import { WorkforceOffice } from "../features/overview/WorkforceOffice";

function agent(change: Partial<WorkforceAgentSnapshot> = {}): WorkforceAgentSnapshot {
  return {
    agent_id: "a1",
    slug: "qh-engineering-lead",
    name: "Engineering Lead",
    description: "Builds things",
    lifecycle_state: "running",
    provider_id: "p1",
    provider_name: "NVIDIA",
    provider_status: "ok",
    model: "stored-model",
    latest_run_id: null,
    latest_run_status: null,
    current_phase: null,
    current_task: null,
    context_window: 32000,
    estimated_input_tokens: null,
    memory_count: 0,
    tool_count: 0,
    tools: [],
    profile_id: null,
    ...change,
  };
}

let nextId = 0;
function event(type: string, sequence: number | null, payload: Record<string, unknown> = {}, channel = "agent:a1"): WsEnvelope {
  const full = { run_id: "r1", agent_id: "a1", ...(sequence === null ? {} : { sequence }), ...payload };
  return {
    id: `evt-${nextId++}`,
    type,
    channel,
    timestamp: "2026-12-28T10:42:03Z",
    payload: full,
    ...(sequence === null ? {} : { sequence }),
  };
}

const play = (...events: WsEnvelope[]): OfficeLiveState => events.reduce(applyOfficeEvent, EMPTY_LIVE);
const see = (live: OfficeLiveState, change: Partial<WorkforceAgentSnapshot> = {}, waiting: string | null = null) =>
  viewAgent(agent(change), live, waiting);

describe("office live state", () => {
  it("shows a different activity for searching, coding, testing and delegating", () => {
    const names = ["web_search", "web_fetch", "workspace.write_file", "workspace.run_check", "agent_delegate"];
    const seen = names.map((tool_name) =>
      see(play(event("run.started", 1), event("run.status", 2, { stage: "tool_running", tool_name }))).activity,
    );
    expect(seen).toEqual(["searching", "reading", "coding", "testing", "delegating"]);
    expect(toolActivity("some_plugin.tool")).toBe("tool");
  });

  it("ignores the copy on the run channel, repeats, old events and tokens", () => {
    const base = play(event("run.started", 1), event("run.status", 5, { stage: "generating_response" }));
    expect(applyOfficeEvent(base, event("run.status", 6, { stage: "saving" }, "run:r1"))).toBe(base);
    expect(applyOfficeEvent(base, event("run.status", 5, { stage: "saving" }))).toBe(base);
    expect(applyOfficeEvent(base, event("run.status", 3, { stage: "saving" }))).toBe(base);
    expect(applyOfficeEvent(base, event("run.token", 7, { delta: "x" }))).toBe(base);
    expect(applyOfficeEvent(base, event("run.status", 9, { run_id: undefined }))).toBe(base);
  });

  it("never turns a failed run into a successful one", () => {
    const failed = play(event("run.started", 1), event("run.failed", 2, { status: "failed", error_code: "EMPTY_RESPONSE" }));
    const later = applyOfficeEvent(failed, event("run.completed", 3, { status: "completed" }));
    expect(see(later).activity).toBe("failed");
    expect(later.feed[0]!.text).toBe("Failed: EMPTY_RESPONSE");
    expect(see(play(event("run.started", 1), event("run.failed", 2, { status: "timed_out" }))).activity).toBe("failed");
  });

  it("reports tool errors and never shows arguments or results", () => {
    const live = play(
      event("run.started", 1),
      event("run.tool_call", null, { tool_name: "web_search", arguments: { query: "private words" } }),
      event("run.tool_result", null, { tool_name: "web_search", status: "error", result: "private words", duration_ms: 290 }),
    );
    expect(live.feed[0]).toMatchObject({ tone: "error", text: "web_search failed in 290 ms" });
    expect(live.toolUses[0]).toMatchObject({ tool: "web_search", status: "error" });
    expect(JSON.stringify(live)).not.toContain("private words");
    expect(see(live).tool).toBeNull();
  });

  it("follows a hand-off to a teammate and back", () => {
    const start = play(event("run.started", 1), event("subagent.started", 2, { subagent_slug: "qa", subagent_run_id: "r2" }));
    expect(start.handoffs).toMatchObject([{ fromAgentId: "a1", toSlug: "qa", status: "active" }]);
    const back = applyOfficeEvent(start, event("subagent.completed", 3, { subagent_slug: "qa", subagent_run_id: "r2" }));
    expect(back.handoffs).toMatchObject([{ status: "completed" }]);
    expect(applyOfficeEvent(back, event("run.completed", 4, { status: "completed" })).handoffs).toEqual([]);
  });

  it("keeps agents apart and prefers the run that still works", () => {
    const live = play(
      event("run.started", 1),
      event("run.started", 1, { run_id: "x1", agent_id: "b1" }, "agent:b1"),
      event("run.status", 2, { stage: "tool_running", tool_name: "web_search" }),
      event("run.started", 1, { run_id: "r9" }),
      event("run.completed", 2, { run_id: "r9", status: "completed" }),
    );
    expect(see(live).activity).toBe("searching");
    expect(see(live, { agent_id: "b1" }).activity).toBe("preparing");
  });

  it("uses the model that the run reports", () => {
    expect(see(play(event("run.started", 1, { model: "other-model" }))).model).toBe("other-model");
    expect(see(EMPTY_LIVE).model).toBe("stored-model");
  });

  it("trusts the stored end of a run when its last event was lost", () => {
    const live = play(event("run.started", 1));
    expect(see(live, { latest_run_id: "r1", latest_run_status: "failed", current_phase: "executing" }).activity).toBe("failed");
  });

  it("shows waiting only while the run is open", () => {
    const live = play(event("run.started", 1), event("run.status", 2, { stage: "waiting_approval", tool_name: "workspace.write_file" }));
    expect(see(live)).toMatchObject({ activity: "approval", tool: "workspace.write_file" });
    const skipped = applyOfficeEvent(live, event("run.status", 3, { stage: "tool_skipped", tool_name: "workspace.write_file" }));
    expect(see(skipped).activity).toBe("processing");
    expect(see(EMPTY_LIVE, {}, "workspace.write_file").activity).toBe("idle");
  });

  it("finds departments and tool stations for agents and tools nobody planned for", () => {
    expect(departmentOf(agent())).toBe("engineering");
    expect(departmentOf(agent({ slug: "qh-orchestrator", name: "qh-orchestrator" }))).toBe("orchestration");
    expect(departmentOf(agent({ slug: "zed", name: "Zed", description: "" }))).toBe("general");
    expect(stationOf("anything", "mcp")).toBe("extensions");
    expect(stationOf("time.now", "builtin")).toBe("other");
  });

  it("reads stored tool results, including failures", () => {
    const row = { id: 1, category: "tool", agentId: "a1", source: "tool.builtin", level: "warning", createdAt: "2026-12-28T10:00:00Z", message: "Tool 'web_search' -> error (294 ms)." };
    const seed = seedFromLogs([row, { ...row, id: 2, category: "mcp", source: "mcp.tools_list", message: "noise" }]);
    expect(seed.feed).toHaveLength(1);
    expect(seed.feed[0]!.tone).toBe("error");
    expect(seed.toolUses[0]).toMatchObject({ tool: "web_search", status: "error" });
  });

  it("names every activity", () => {
    expect(new Set(Object.values(ACTIVITY_META).map((m) => m.label)).size).toBe(Object.keys(ACTIVITY_META).length);
  });
});

describe("AI Office HQ", () => {
  let approvals: unknown[] = [];
  let emit: (evt: WsEnvelope) => void = () => undefined;

  beforeEach(() => {
    approvals = [];
    const listeners = new Set<(evt: WsEnvelope) => void>();
    emit = (evt) => act(() => listeners.forEach((l) => l(evt)));
    vi.spyOn(RealtimeClient.prototype, "onEvent").mockImplementation((l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    });
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      const reply = url.endsWith("/approvals")
        ? approvals
        : url.endsWith("/tools")
          ? [{ id: "t1", name: "web_search", description: "Finds pages", source_type: "builtin", permission_scope: "web", risk_level: "low", enabled: true, available: true }]
          : url.endsWith("/providers")
            ? [{ id: "p1", name: "NVIDIA", provider_type: "nvidia", enabled: false, last_test_status: "error", last_test_error: "Key refused", options: {} }]
            : [];
      return Promise.resolve(new Response(JSON.stringify(reply), { status: 200, headers: { "Content-Type": "application/json" } }));
    });
  });
  afterEach(() => vi.restoreAllMocks());

  const show = (agents = [agent({ tools: ["web_search"] })], onNavigate = vi.fn()) => {
    const view = render(<WorkforceOffice agents={agents} memoriesTotal={0} toolsEnabled={1} onNavigate={onNavigate} />);
    return { ...view, onNavigate };
  };
  const room = (name: RegExp) => screen.findByRole("button", { name });

  it("moves an agent through a real run", async () => {
    show();
    expect(await room(/^Engineering Lead, Engineering, Idle$/)).toBeInTheDocument();
    emit(event("run.started", 1));
    emit(event("run.status", 2, { stage: "tool_running", tool_name: "web_search" }));
    expect(await room(/^Engineering Lead, Engineering, Searching, web_search$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop Run" })).toBeInTheDocument();
    emit(event("run.failed", 3, { status: "failed", error_code: "RUN_TIMEOUT" }));
    expect(await room(/Engineering, Failed$/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Stop Run" })).not.toBeInTheDocument();
  });

  it("adds a room for a new agent without any code for it", async () => {
    const { rerender } = show();
    const fresh = agent({ agent_id: "n1", slug: "new-one", name: "Brand New", description: "" });
    rerender(<WorkforceOffice agents={[agent(), fresh]} memoriesTotal={0} toolsEnabled={1} />);
    expect(await room(/^Brand New, General, Idle$/)).toBeInTheDocument();
    rerender(<WorkforceOffice agents={[fresh]} memoriesTotal={0} toolsEnabled={1} />);
    expect(screen.queryByRole("button", { name: /^Engineering Lead,/ })).not.toBeInTheDocument();
  });

  it("shows approvals but leaves the decision to the approval banner", async () => {
    approvals = [{ id: "ap1", agent_id: "a1", agent_name: "Engineering Lead", run_id: "r1", tool_name: "workspace.write_file", risk_level: "medium", arguments: { content: "private words" }, created_at: "2026-12-28T10:00:00Z", expires_at: "2026-12-28T10:05:00Z" }];
    show();
    fireEvent.click(await room(/^Approval desk, 1 waiting$/));
    expect(screen.getByText("Engineering Lead: workspace.write_file")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(Approve|Deny)/ })).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("private words");
    const calls = vi.mocked(fetch).mock.calls;
    fireEvent.click(screen.getByRole("button", { name: "Review and Decide" }));
    expect(calls.some(([, init]) => init?.method === "POST")).toBe(false);
  });

  it("opens tool and provider details from the registries", async () => {
    show();
    fireEvent.click(await room(/^Tool room, 0 stations in use$/));
    fireEvent.click(screen.getByRole("button", { name: "web_search" }));
    expect(screen.getByText("Finds pages")).toBeInTheDocument();
    fireEvent.click(await room(/^AI providers, 0 in use$/));
    expect(screen.getByText("Disabled")).toBeInTheDocument();
    expect(screen.getByText("Key refused")).toBeInTheDocument();
  });

  it("keeps the view controls and filters working", async () => {
    const { container, onNavigate } = show();
    await room(/^Tool room/);
    const stage = container.querySelector<HTMLElement>(".office-stage")!;
    fireEvent.click(screen.getByRole("button", { name: "Zoom in office" }));
    expect(stage.style.transform).toContain("scale(1.25)");
    fireEvent.click(screen.getByRole("button", { name: "Reset office view" }));
    expect(stage.style.transform).toContain("scale(1)");
    fireEvent.click(screen.getByRole("button", { name: "Fullscreen office" }));
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByRole("button", { name: "Fullscreen office" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pause animations" }));
    expect(container.querySelector(".office-animate")).toBeNull();
    fireEvent.change(screen.getByRole("combobox", { name: "Highlight rooms" }), { target: { value: "engineering" } });
    expect(await room(/^Tool room/)).toHaveClass("office-room-dim");
    fireEvent.click(screen.getByRole("button", { name: "Open Console" }));
    expect(onNavigate).toHaveBeenCalledWith("/agents/a1/console");
  });

  it("filters the activity feed", async () => {
    show();
    await room(/^Tool room/);
    emit(event("run.queued", 1));
    emit(event("run.tool_result", null, { tool_name: "web_search", status: "timed_out", duration_ms: 1500 }));
    const feed = await screen.findByRole("list", { name: "Office activity" });
    await waitFor(() => expect(within(feed).getAllByRole("listitem")).toHaveLength(2));
    fireEvent.change(screen.getByRole("combobox", { name: "Filter activity by event" }), { target: { value: "problems" } });
    expect(within(screen.getByRole("list", { name: "Office activity" })).getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getAllByText("web_search timed out in 1.5 s").length).toBeGreaterThan(0);
  });
});
