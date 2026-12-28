import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { WorkforceAgentSnapshot } from "../api/modules/agentCore";
import { runsApi } from "../api/modules/controlPlane";
import { RealtimeClient, type WsEnvelope } from "../api/ws";
import { Office3D } from "../features/overview/office/Office3D";
import { applyOfficeEvent, EMPTY_LIVE, viewAgent, type OfficeLiveState } from "../features/overview/office/officeModel";
import type { CameraOrder } from "../features/overview/office/scene/OfficeWorld";
import { useOfficeLive } from "../features/overview/office/useOfficeLive";

let near: (key: string) => void = () => {};
let walking = false;
let order: CameraOrder = { n: 0, to: "" };
vi.mock("../features/overview/office/scene/OfficeWorld", () => ({
  default: (props: { camera: CameraOrder; onNear: (key: string) => void; walk: boolean }) => {
    order = props.camera;
    near = props.onNear;
    walking = props.walk;
    return null;
  },
}));

let n = 0;
const event = (type: string, payload: Record<string, unknown>, run = "r1", agent = "a1"): WsEnvelope => ({
  id: `e${++n}`, type, channel: `agent:${agent}`, timestamp: new Date().toISOString(), payload: { run_id: run, agent_id: agent, ...payload },
});
const play = (events: WsEnvelope[]) => events.reduce<OfficeLiveState>(applyOfficeEvent, EMPTY_LIVE).calls;

describe("tool calls", () => {
  const tool = { tool_name: "web_search" };

  it("follows a call to its result", () => {
    expect(play([event("run.tool_call", tool)])).toMatchObject([{ status: "running", agentId: "a1" }]);
    expect(play([event("run.tool_call", tool), event("run.tool_result", { ...tool, status: "ok", duration_ms: 1200 })])).toMatchObject([
      { status: "ok", durationMs: 1200 },
    ]);
  });

  it("keeps two runs and two calls of one tool apart", () => {
    const calls = play([
      event("run.tool_call", tool), event("run.tool_call", tool), event("run.tool_call", tool, "r2", "a2"),
      event("run.tool_result", { ...tool, status: "timed_out" }),
    ]);
    expect(calls.map((c) => [c.runId, c.status])).toEqual([["r1", "failed"], ["r1", "running"], ["r2", "running"]]);
  });

  it("shows a call that waits for approval as one call and never as running", () => {
    const wait = event("run.status", { stage: "waiting_approval", ...tool });
    expect(play([wait])).toMatchObject([{ status: "waiting" }]);
    expect(play([event("run.tool_call", tool), wait])).toMatchObject([{ status: "waiting" }]);
    expect(play([wait, event("run.tool_call", tool)])).toMatchObject([{ status: "running" }]);
    expect(play([wait, event("run.status", { stage: "tool_skipped", ...tool })])).toMatchObject([{ status: "skipped" }]);
    expect(play([wait, event("run.cancelled", {})])).toMatchObject([{ status: "skipped" }]);
  });
});

function Harness() {
  const data = useOfficeLive();
  const agents = [["a1", "qh-orchestrator"], ["a2", "qh-research"]].map(
    ([agent_id, name]) => ({ agent_id, slug: name, name, description: "", tools: [], model: "m", lifecycle_state: "running" }) as unknown as WorkforceAgentSnapshot,
  );
  const views = agents.map((a) => viewAgent(a, data.live, null));
  return <Office3D data={data} views={views} connection="connected" detail="low" onDetail={() => {}} onBroken={() => {}} />;
}

describe("giving a task in the 3D office", () => {
  let emit: (e: WsEnvelope) => void;
  const run = (status: string, more = {}) => ({ id: "r9", agent_id: "a2", status, output_text: null, total_tokens: null, ...more }) as never;

  beforeEach(() => {
    vi.restoreAllMocks();
    const listeners = new Set<(e: WsEnvelope) => void>();
    vi.spyOn(RealtimeClient.prototype, "onEvent").mockImplementation((l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    });
    emit = (e) => act(() => listeners.forEach((l) => l(e)));
    vi.stubGlobal("fetch", vi.fn(async () => new Response("[]")));
    vi.spyOn(runsApi, "createChat").mockResolvedValue({ id: "c1" } as never);
  });

  const give = async (text: string) => {
    fireEvent.change(screen.getByLabelText("Give the task to"), { target: { value: "a2" } });
    fireEvent.change(screen.getByLabelText("Task for Research"), { target: { value: text } });
    await act(async () => {
      fireEvent.click(screen.getByLabelText("Send task"));
    });
  };

  it("starts a real run, follows its tools and shows its answer", async () => {
    const create = vi.spyOn(runsApi, "create").mockResolvedValue(run("queued"));
    const get = vi.spyOn(runsApi, "get").mockResolvedValue(run("completed", { output_text: "Forty-two" }));
    render(<Harness />);
    await give("  What is it?  ");
    expect(create).toHaveBeenCalledWith("a2", "What is it?", "c1");
    expect(order.to).toBe("a2");
    expect(screen.getByLabelText("Task for Research")).toHaveValue("");

    emit(event("run.tool_call", { tool_name: "web_search" }, "r9", "a2"));
    expect(order.to).toBe("a2@web");
    expect(screen.getAllByText("Started web_search").length).toBeGreaterThan(0);
    emit(event("run.status", { stage: "waiting_approval", tool_name: "web_fetch" }, "r9", "a2"));
    expect(order.to).toBe("approval");

    emit(event("run.completed", {}, "r9", "a2"));
    await waitFor(() => expect(screen.getByText("Forty-two")).toBeInTheDocument());
    expect(get).toHaveBeenCalledWith("a2", "r9");
    fireEvent.click(screen.getByText("Forty-two"));
    expect(await screen.findByText("What is it?")).toBeInTheDocument();
    expect(screen.getByText(/2 tool calls/)).toBeInTheDocument();
  });

  it("does not follow or show the run of somebody else", async () => {
    vi.spyOn(runsApi, "create").mockResolvedValue(run("running"));
    render(<Harness />);
    await give("Mine");
    emit(event("run.tool_call", { tool_name: "web_search" }, "other", "a1"));
    expect(order.to).toBe("a2");
    expect(screen.getByText("Sending the task…")).toBeInTheDocument();
  });

  it("follows the work that the agent hands on", async () => {
    vi.spyOn(runsApi, "create").mockResolvedValue(run("running"));
    render(<Harness />);
    await give("Mine");
    emit(event("run.tool_call", { tool_name: "agent_delegate" }, "r9", "a2"));
    emit(event("subagent.started", { subagent_slug: "qh-orchestrator", subagent_run_id: "child" }, "r9", "a2"));
    expect(order.to).toBe("a1");
    emit(event("run.tool_call", { tool_name: "memory_search" }, "child", "a1"));
    expect(order.to).toBe("a1@memory");
  });

  it("talks to the agent next to the visitor and to nobody else", async () => {
    const create = vi.spyOn(runsApi, "create").mockResolvedValue(run("running"));
    render(<Harness />);
    fireEvent.click(await screen.findByText("Walk around"));
    expect(walking).toBe(true);
    expect(screen.queryByLabelText("Send task")).toBeNull();
    act(() => near("a2"));
    fireEvent.click(screen.getByText("Talk to Research"));
    const field = screen.getByLabelText("Task for Research");
    expect(field).toHaveFocus();
    fireEvent.change(field, { target: { value: "Hello" } });
    const before = order.n;
    await act(async () => {
      fireEvent.click(screen.getByLabelText("Send task"));
    });
    expect(create).toHaveBeenCalledWith("a2", "Hello", "c1");
    // The visitor stays where they are while the agent works.
    emit(event("run.tool_call", { tool_name: "web_search" }, "r9", "a2"));
    expect(order.n).toBe(before);
    act(() => near(""));
    expect(screen.queryByLabelText("Task for Research")).toBeNull();
    fireEvent.click(screen.getByLabelText("Stop walking"));
    expect(walking).toBe(false);
  });

  it("can stop the run and keeps the text when sending fails", async () => {
    const create = vi.spyOn(runsApi, "create").mockRejectedValueOnce(new Error("Agent is stopped"));
    const cancel = vi.spyOn(runsApi, "cancel").mockResolvedValue(run("cancelled"));
    render(<Harness />);
    await give("Try");
    expect(screen.getByLabelText("Task for Research")).toHaveValue("Try");
    create.mockResolvedValue(run("running"));
    await act(async () => {
      fireEvent.click(screen.getByLabelText("Send task"));
    });
    await act(async () => {
      fireEvent.click(screen.getByLabelText("Stop Research"));
    });
    expect(cancel).toHaveBeenCalledWith("a2", "r9");
  });
});
