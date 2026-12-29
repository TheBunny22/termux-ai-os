import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { WsEnvelope } from "../api/ws";
import { ToastProvider } from "../components/ui/ToastProvider";
import { ActivityTimeline } from "../features/console/ActivityTimeline";
import { ChatMarkdown } from "../features/console/ChatMarkdown";
import { ConsolePage } from "../features/console/ConsolePage";
import { FailurePanel } from "../features/console/FailurePanel";
import { ToolActivityGroup } from "../features/console/ToolActivityCard";

const wsHandler = vi.hoisted(() => ({
  current: null as ((event: WsEnvelope) => void) | null,
}));

vi.mock("../hooks/useWebSocket", () => ({
  useWebSocketEvents: (_channels: string[], handler: (event: WsEnvelope) => void) => {
    wsHandler.current = handler;
  },
  useWebSocketReconnect: () => undefined,
  useWebSocketStatus: () => "connected",
}));

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const sampleAgent = {
  id: "ag-1",
  slug: "research-agent",
  name: "Research Agent",
  description: "Researches topics",
  provider_id: "prov-1",
  model: "gpt-4o-mini",
  system_prompt: "",
  lifecycle_state: "running",
  desired_state: "running",
  restart_policy: "on_failure",
  max_restarts: 5,
  heartbeat_interval_sec: 10,
  max_concurrent_runs: 1,
  workspace_dir: "workspaces/agents/ag-1",
  parameters: { temperature: 0.2, max_tokens: 1024 },
  last_error: null,
  active_process: null,
  created_at: "2026-12-21T00:00:00.000Z",
  updated_at: "2026-12-21T00:00:00.000Z",
};

describe("ChatMarkdown rendering & security", () => {
  it("renders headings, GFM tables, task lists, nested lists, and code blocks with copy", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    const md = [
      "# Main Heading",
      "",
      "| Col A | Col B |",
      "| :--- | ---: |",
      "| one | 2 |",
      "",
      "- [x] Done task",
      "- [ ] Open task",
      "  - Nested item",
      "",
      "```python",
      'def hello():\n    print("hi")',
      "```",
    ].join("\n");

    render(<ChatMarkdown content={md} />);
    expect(screen.getByRole("heading", { level: 1, name: "Main Heading" })).toBeInTheDocument();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("one")).toBeInTheDocument();
    expect(screen.getByText("Done task")).toBeInTheDocument();
    expect(screen.getByText("Nested item")).toBeInTheDocument();
    expect(screen.getByText("python")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Copy code" }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith('def hello():\n    print("hi")');
    });
  });

  it("handles unclosed streaming code fences and blocks unsafe links and raw HTML", () => {
    const md = [
      "Click [bad](javascript:alert(1)) or [ok](https://example.com).",
      "",
      "<script>alert('xss')</script>",
      "",
      "```ts",
      "const x = 42;",
    ].join("\n");

    const { container } = render(<ChatMarkdown content={md} />);
    expect(container.querySelector("script")).toBeNull();
    expect(screen.getByText(/<script>alert/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "ok" })).toHaveAttribute("href", "https://example.com");
    expect(screen.queryByRole("link", { name: "bad" })).not.toBeInTheDocument();
    expect(screen.getByText(/ts · streaming…/)).toBeInTheDocument();
  });
});

describe("ActivityTimeline", () => {
  it("expands real lifecycle events and shows replay gap notice", () => {
    render(
      <ActivityTimeline
        currentStage="completed"
        currentMessage="Completed in 240 ms."
        isActive={false}
        replayGap
        entries={[
          {
            id: "log-1",
            stage: "connecting_provider",
            message: "Connecting to configured model provider…",
            level: "info",
            timestamp: "2026-12-21T00:00:00.000Z",
          },
        ]}
      />,
    );

    fireEvent.click(screen.getByRole("button", { expanded: false }));
    expect(screen.getByText(/Reconnected:/)).toBeInTheDocument();
    expect(screen.getByText(/Initialization/)).toBeInTheDocument();
  });

  it("groups repeated tool executions and keeps error groups visibly expanded", () => {
    render(
      <ActivityTimeline
        currentStage="failed"
        currentMessage="Tool step limit reached"
        isActive={false}
        entries={[
          {
            id: "1",
            stage: "tool_running",
            toolName: "web_search",
            message: "Executing web_search 1",
            level: "info",
            timestamp: "2026-12-21T00:00:01.000Z",
          },
          {
            id: "2",
            stage: "tool_result",
            toolName: "web_search",
            message: "web_search failed (202)",
            level: "error",
            errorCode: "TOOL_ERROR",
            durationMs: 700,
            timestamp: "2026-12-21T00:00:02.000Z",
          },
          {
            id: "3",
            stage: "processing_results",
            message: "Processing tool results…",
            level: "info",
            timestamp: "2026-12-21T00:00:03.000Z",
          },
          {
            id: "4",
            stage: "tool_running",
            toolName: "web_search",
            message: "Executing web_search 2",
            level: "info",
            timestamp: "2026-12-21T00:00:04.000Z",
          },
          {
            id: "5",
            stage: "tool_running",
            toolName: "github_search",
            message: "Executing github_search",
            level: "info",
            timestamp: "2026-12-21T00:00:05.000Z",
          },
          {
            id: "6",
            stage: "processing_results",
            message: "Processing tool results…",
            level: "info",
            timestamp: "2026-12-21T00:00:06.000Z",
          },
        ]}
      />,
    );

    fireEvent.click(screen.getByRole("button", { expanded: false }));
    expect(screen.getByText("web_search")).toBeInTheDocument();
    expect(screen.getByText(/2 executions · 1 failed · 700 ms/)).toBeInTheDocument();
    expect(screen.getByText("github_search")).toBeInTheDocument();
    // Error group is auto-expanded so critical failures are never hidden
    expect(screen.getByText("web_search failed (202)")).toBeInTheDocument();
  });
});

describe("FailurePanel", () => {
  it("renders category-specific guidance and expandable details", () => {
    const onRetry = vi.fn();
    const { rerender } = render(
      <FailurePanel
        errorCode="TOOL_STEP_LIMIT"
        errorMessage="Agent exceeded maximum tool steps (6)."
        runId="run-abc123"
        canRetry
        onRetry={onRetry}
      />,
    );
    expect(screen.getByText("Tool step limit reached")).toBeInTheDocument();
    expect(screen.getByText(/reached Max Iterations or Max Tool Calls/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(screen.getByText(/run_id: run-abc123/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry run" }));
    expect(onRetry).toHaveBeenCalledTimes(1);

    rerender(
      <FailurePanel
        errorCode="PROVIDER_AUTH_ERROR"
        errorMessage="Invalid API key"
        runId="run-auth"
        canRetry
        onRetry={onRetry}
      />,
    );
    expect(screen.getByText("Provider authentication failed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Retry/ })).not.toBeInTheDocument();
  });
});

describe("ConsolePage states, composer, and controls", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows empty state when no agents exist", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse([]));
    render(
      <ToastProvider>
        <ConsolePage />
      </ToastProvider>,
    );
    await waitFor(() => {
      expect(screen.getByText("No agents available")).toBeInTheDocument();
    });
  });

  it("renders error state with retry if agent list fails", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      jsonResponse({ error: { code: "INTERNAL_ERROR", message: "Backend down" } }, 500),
    );
    render(
      <ToastProvider>
        <ConsolePage />
      </ToastProvider>,
    );
    await waitFor(() => {
      expect(screen.getByText("Backend down")).toBeInTheDocument();
    });
  });

  it("renders Markdown history, preserves prompt on send failure, and supports search & runs panel", async () => {
    const messages = [
      {
        id: "m1",
        agent_id: "ag-1",
        run_id: "r1",
        role: "user",
        content: "Explain FastAPI",
        tool_name: null,
        tool_call_id: null,
        created_at: "2026-12-21T00:00:00.000Z",
      },
      {
        id: "m2",
        agent_id: "ag-1",
        run_id: "r1",
        role: "assistant",
        content: "## FastAPI\n\nFast **async** Python API.",
        tool_name: null,
        tool_call_id: null,
        created_at: "2026-12-21T00:00:01.000Z",
      },
    ];
    const runs = [
      {
        id: "r1",
        agent_id: "ag-1",
        status: "failed",
        input_text: "Explain FastAPI",
        output_text: null,
        provider_type: "openai",
        model: "gpt-4o-mini",
        prompt_tokens: 10,
        completion_tokens: 0,
        total_tokens: 10,
        latency_ms: 150,
        error_code: "PROVIDER_ERROR",
        error_message: "Upstream 502",
        cancel_requested: false,
        created_at: "2026-12-21T00:00:00.000Z",
        started_at: "2026-12-21T00:00:00.000Z",
        completed_at: "2026-12-21T00:00:01.000Z",
      },
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.endsWith("/api/v1/agents")) return Promise.resolve(jsonResponse([sampleAgent]));
      if (url.endsWith("/conversations")) return Promise.resolve(jsonResponse([]));
      if (url.endsWith("/api/v1/agents/ag-1/messages")) return Promise.resolve(jsonResponse(messages));
      if (url.endsWith("/api/v1/agents/ag-1/runs") && init?.method === "POST") {
        return Promise.resolve(
          jsonResponse({ error: { code: "RATE_LIMITED", message: "Try again shortly" } }, 429),
        );
      }
      if (url.endsWith("/api/v1/agents/ag-1/runs")) return Promise.resolve(jsonResponse(runs));
      if (url.includes("/api/v1/agents/ag-1/logs")) return Promise.resolve(jsonResponse([]));
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(
      <ToastProvider>
        <ConsolePage />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByRole("heading", { level: 2, name: "FastAPI" })).toBeInTheDocument();
    });
    expect(screen.getByText("async")).toBeInTheDocument();

    // Prompt preserved when POST fails
    const composer = screen.getByLabelText("Prompt message") as HTMLTextAreaElement;
    fireEvent.change(composer, { target: { value: "Keep this prompt" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => {
      expect(screen.getAllByText("Try again shortly").length).toBeGreaterThanOrEqual(1);
    });
    expect(composer.value).toBe("Keep this prompt");

    // Toggle run history panel
    fireEvent.click(screen.getByRole("button", { name: "Toggle run history" }));
    expect(screen.getByRole("complementary", { name: "Run history" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry run r1" })).toBeInTheDocument();

    // Technical metadata hidden by default, revealed via collapsible Run Details toggle
    expect(screen.queryByRole("region", { name: "Run details" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Toggle run details" }));
    expect(screen.getByRole("region", { name: "Run details" })).toBeInTheDocument();
    expect(screen.getByText("150 ms")).toBeInTheDocument();

    // No duplicate WS: status badge inside the console toolbar
    expect(screen.queryByText(/WS:/)).not.toBeInTheDocument();

    // Compact AgentSelector opens and selects cleanly
    fireEvent.click(screen.getByRole("button", { name: /Select agent, currently Research Agent/ }));
    expect(screen.getByRole("listbox", { name: "Available agents" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    // Toggle message search and filter
    fireEvent.click(screen.getByRole("button", { name: "Toggle search" }));
    fireEvent.change(screen.getByLabelText("Search messages"), { target: { value: "nonexistent" } });
    expect(screen.getByText("No matching messages")).toBeInTheDocument();
  });

  it.each(["first message", "message after an earlier run"])(
    "keeps live updates that arrive before the reply to the request (%s)",
    async (kind) => {
      const run = {
        id: "new",
        agent_id: "ag-1",
        conversation_id: "c1",
        status: "queued",
        input_text: "Write a note",
        output_text: null,
        error_code: null,
        error_message: null,
        latency_ms: null,
        total_tokens: null,
        created_at: "2026-12-21T00:00:00.000Z",
      };
      const earlier = kind === "first message" ? [] : [{ ...run, id: "old", status: "completed" }];
      vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
        const url = String(input);
        if (url.endsWith("/api/v1/agents")) return Promise.resolve(jsonResponse([sampleAgent]));
        if (url.endsWith("/runs") && init?.method === "POST") {
          wsHandler.current?.({
            id: "e1",
            type: "run.status",
            channel: "agent:ag-1",
            sequence: 2,
            timestamp: "2026-12-21T00:00:00.000Z",
            payload: {
              agent_id: "ag-1",
              run_id: "new",
              stage: "waiting_approval",
              message: "Waiting for your OK to use 'x'.",
            },
          });
          return Promise.resolve(jsonResponse(run, 201));
        }
        if (url.includes("/runs")) return Promise.resolve(jsonResponse(earlier));
        return Promise.resolve(jsonResponse([]));
      });
      render(
        <ToastProvider>
          <ConsolePage />
        </ToastProvider>,
      );
      fireEvent.change(await screen.findByLabelText("Prompt message"), {
        target: { value: "Write a note" },
      });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      expect(await screen.findByText("Write a note")).toBeInTheDocument();
      expect(screen.getAllByText(/Waiting for your/).length).toBeGreaterThan(0);
      expect(screen.queryByText("Queued for execution…")).not.toBeInTheDocument();
    },
  );

  it("renders persisted tool messages as collapsible ToolActivityCard items", async () => {
    const messages = [
      {
        id: "t1",
        agent_id: "ag-1",
        run_id: "r1",
        role: "tool",
        content: '{"results":[{"title":"arXiv Paper"}]}',
        tool_name: "research_search",
        tool_call_id: "call-1",
        metadata: { status: "ok", duration_ms: 820 },
        created_at: "2026-12-21T00:00:00.000Z",
      },
    ];
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/agents")) return Promise.resolve(jsonResponse([sampleAgent]));
      if (url.endsWith("/conversations")) return Promise.resolve(jsonResponse([]));
      if (url.endsWith("/api/v1/agents/ag-1/messages")) return Promise.resolve(jsonResponse(messages));
      if (url.endsWith("/api/v1/agents/ag-1/runs")) return Promise.resolve(jsonResponse([]));
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(
      <ToastProvider>
        <ConsolePage />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("research_search")).toBeInTheDocument();
    });
    expect(screen.getByText("820 ms")).toBeInTheDocument();
    expect(screen.queryByText(/arXiv Paper/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /research_search/ }));
    expect(screen.getByText(/arXiv Paper/)).toBeInTheDocument();
  });

  it("shows each tool step once after the saved messages load", async () => {
    let saved: object[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/agents")) return Promise.resolve(jsonResponse([sampleAgent]));
      return Promise.resolve(jsonResponse(url.includes("/messages") ? saved : []));
    });
    render(
      <ToastProvider>
        <ConsolePage />
      </ToastProvider>,
    );
    await screen.findByRole("log");
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(expect.stringContaining("/messages"), expect.anything());
      expect(screen.getByLabelText("Refresh conversation")).toBeEnabled();
    });
    const send = (type: string, sequence: number) =>
      act(() => {
        wsHandler.current?.({
          id: `e${sequence}`,
          type,
          channel: "agent:ag-1",
          timestamp: "2026-12-21T00:00:00.000Z",
          sequence,
          payload: { agent_id: "ag-1", run_id: "r1", tool_name: "time.now", result: "12:00" },
        } as unknown as WsEnvelope);
      });
    send("run.tool_call", 1);
    send("run.tool_result", 2);
    fireEvent.click(screen.getByRole("button", { name: /Used 2 tools/i }));
    expect(screen.getAllByRole("button", { name: /time\.now/ })).toHaveLength(2);

    const row = { agent_id: "ag-1", run_id: "r1", created_at: "2026-12-21T00:00:00.000Z" };
    saved = [
      { ...row, id: "m1", role: "tool", tool_name: "time.now", content: "12:00" },
      { ...row, id: "m2", role: "assistant", content: "It is noon." },
    ];
    send("run.completed", 3);
    expect(await screen.findByText("It is noon.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /time\.now/ })).toHaveLength(1);
  });

  it("switches chats, starts a new one, and ignores live output from other chats", async () => {
    const chat = (id: string, title: string) => ({
      id,
      agent_id: "ag-1",
      title,
      source: "user",
      summary: "",
      created_at: "2026-12-21T00:00:00.000Z",
      updated_at: "2026-12-21T00:00:00.000Z",
    });
    const chats = [chat("c2", "Fix the engine"), chat("c1", "Plan the garden")];
    const replies: Record<string, string> = { c1: "Plant roses", c2: "Check the oil" };
    const posted: unknown[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = new URL(String(input), "http://localhost");
      const chatId = url.searchParams.get("conversation_id") ?? "";
      if (url.pathname.endsWith("/agents")) return Promise.resolve(jsonResponse([sampleAgent]));
      if (url.pathname.endsWith("/conversations")) {
        if (init?.method !== "POST") return Promise.resolve(jsonResponse(chats));
        chats.unshift(chat("c3", ""));
        return Promise.resolve(jsonResponse(chats[0], 201));
      }
      if (url.pathname.endsWith("/messages")) {
        const content = replies[chatId];
        const rows = content
          ? [{ id: chatId, agent_id: "ag-1", run_id: `r-${chatId}`, role: "assistant", content }]
          : [];
        return Promise.resolve(jsonResponse(rows));
      }
      if (url.pathname.endsWith("/runs") && init?.method === "POST") {
        posted.push(JSON.parse(String(init.body)));
        return Promise.resolve(jsonResponse({ error: { code: "X", message: "Stopped" } }, 429));
      }
      if (url.pathname.endsWith("/runs")) return Promise.resolve(jsonResponse([]));
      return Promise.reject(new Error(`Unexpected fetch: ${url.pathname}`));
    });

    render(
      <ToastProvider>
        <ConsolePage />
      </ToastProvider>,
    );

    // The most recent chat opens first.
    expect(await screen.findByText("Check the oil")).toBeInTheDocument();
    const picker = screen.getByLabelText("Chat") as HTMLSelectElement;
    expect(picker.value).toBe("c2");

    const token = (chatId: string, delta: string) =>
      act(() => {
        wsHandler.current?.({
          id: delta,
          type: "run.token",
          version: 1,
          channel: "agent:ag-1",
          timestamp: "2026-12-21T00:00:00.000Z",
          sequence: 1,
          payload: { agent_id: "ag-1", run_id: `live-${chatId}`, conversation_id: chatId, delta },
        });
      });
    token("c1", "from the garden chat");
    expect(screen.queryByText("from the garden chat")).not.toBeInTheDocument();
    token("c2", "from this chat");
    expect(screen.getByText("from this chat")).toBeInTheDocument();

    fireEvent.change(picker, { target: { value: "c1" } });
    expect(await screen.findByText("Plant roses")).toBeInTheDocument();
    expect(screen.queryByText("Check the oil")).not.toBeInTheDocument();
    expect(screen.queryByText("from this chat")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    await waitFor(() => expect(picker.value).toBe("c3"));
    await waitFor(() => expect(screen.queryByText("Plant roses")).not.toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Prompt message"), { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(posted).toEqual([{ input_text: "Hello", conversation_id: "c3" }]));
  });

  it("renames and deletes chats, and keeps the dialog open when deleting fails", async () => {
    const chat = (id: string, title: string, source = "user") => ({
      id,
      agent_id: "ag-1",
      title,
      source,
      summary: "",
      created_at: "2026-12-21T00:00:00.000Z",
      updated_at: "2026-12-21T00:00:00.000Z",
    });
    let chats = [chat("d1", "Task from Lead", "delegated"), chat("c1", "Plan the garden")];
    let busy = true;
    const unfiltered: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname.endsWith("/agents")) return Promise.resolve(jsonResponse([sampleAgent]));
      if (url.pathname.endsWith("/intelligence")) {
        return Promise.resolve(jsonResponse({ config: { loop: { ask_before: "medium" } } }));
      }
      if (url.pathname.endsWith("/conversations")) return Promise.resolve(jsonResponse(chats));
      if (url.pathname.endsWith("/conversations/c1")) {
        if (init?.method === "PATCH") {
          const { title } = JSON.parse(String(init.body)) as { title: string };
          return Promise.resolve(jsonResponse(chat("c1", title)));
        }
        if (busy) {
          return Promise.resolve(
            jsonResponse({ error: { code: "CONFLICT", message: "Stop the active run" } }, 409),
          );
        }
        chats = chats.filter((c) => c.id !== "c1");
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      if (!url.searchParams.get("conversation_id")) unfiltered.push(url.pathname);
      const rows = url.pathname.endsWith("/messages")
        ? [{ id: "m1", agent_id: "ag-1", run_id: null, role: "assistant", content: "Plant roses" }]
        : [];
      return Promise.resolve(jsonResponse(rows));
    });

    render(
      <ToastProvider>
        <ConsolePage />
      </ToastProvider>,
    );
    expect(await screen.findByText("Plant roses")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Rename chat" }));
    const field = screen.getByLabelText("Chat name");
    fireEvent.change(field, { target: { value: "  " } });
    expect(screen.getByRole("button", { name: "Save name" })).toBeDisabled();
    fireEvent.change(field, { target: { value: "Roses" } });
    fireEvent.click(screen.getByRole("button", { name: "Save name" }));
    expect(await screen.findByRole("option", { name: "Roses" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Delete chat" }));
    const confirm = () => within(screen.getByRole("dialog")).getByRole("button", { name: "Delete chat" });
    fireEvent.click(confirm());
    expect(await screen.findByText("Stop the active run")).toBeInTheDocument();
    expect(screen.getByText("Plant roses")).toBeInTheDocument();

    busy = false;
    await waitFor(() => expect(confirm()).toBeEnabled());
    fireEvent.click(confirm());
    await waitFor(() => expect(screen.queryByText("Plant roses")).not.toBeInTheDocument());
    expect((screen.getByLabelText("Chat") as HTMLSelectElement).value).toBe("");
    expect(screen.getByRole("button", { name: "Delete chat" })).toBeDisabled();
    expect(unfiltered).toEqual([]);
  });
});

describe("ToolActivityGroup", () => {
  it("collapses multiple tool and sub-agent calls into one expandable pill", () => {
    render(
      <ToolActivityGroup
        items={[
          { id: "t1", type: "result", name: "web_search", summary: '{"hits":2}' },
          {
            id: "t2",
            type: "call",
            name: "agent_delegate",
            summary: JSON.stringify({ agent: "qh-orchestrator", task: "plan" }),
          },
        ]}
      />,
    );

    const toggle = screen.getByRole("button", { name: /Used 1 tool · 1 sub-agent/i });
    expect(screen.queryByText("qh-orchestrator")).not.toBeInTheDocument();

    fireEvent.click(toggle);
    expect(screen.getByText("web_search")).toBeInTheDocument();
    expect(screen.getByText("qh-orchestrator")).toBeInTheDocument();
    expect(screen.getByText("Sub-agent")).toBeInTheDocument();
  });

  it("renders live sub-agent status badge and duration", () => {
    render(
      <ToolActivityGroup
        items={[
          {
            id: "subagent:r1",
            type: "result",
            name: "agent_delegate",
            summary: JSON.stringify({ agent: "qh-engineering-lead" }),
            status: "completed",
            durationMs: 420,
          },
        ]}
      />,
    );

    expect(screen.getByText("qh-engineering-lead")).toBeInTheDocument();
    expect(screen.getByText("Sub-agent · completed")).toBeInTheDocument();
    expect(screen.getByText("420 ms")).toBeInTheDocument();
  });

  it("opens HTML blocks in a sandboxed ArtifactViewer with source toggle", () => {
    render(<ChatMarkdown content={"```html\n<h1>Hello</h1>\n```"} />);
    fireEvent.click(screen.getByRole("button", { name: "Open artifact viewer" }));
    const frame = screen.getByTitle("Sandboxed artifact preview");
    expect(frame).toHaveAttribute("sandbox", "");
    fireEvent.click(screen.getByRole("button", { name: "View Source" }));
    expect(screen.queryByTitle("Sandboxed artifact preview")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Preview" })).toBeInTheDocument();
  });

  it("renders nested blockquotes, hr inside quotes, and nested task lists", () => {
    const md = [
      "> Outer quote",
      "> > Inner quote",
      "> ---",
      "- [x] Parent task",
      "  - Nested child",
    ].join("\n");
    const { container } = render(<ChatMarkdown content={md} />);
    expect(container.querySelectorAll("blockquote").length).toBe(2);
    expect(container.querySelector("blockquote hr")).not.toBeNull();
    expect(screen.getByText("Nested child")).toBeInTheDocument();
  });

  it("renders safe inline images, blocks unsafe image schemes, and renders inline math", () => {
    const md = [
      "![Chart](https://example.com/chart.png)",
      "![Bad](javascript:alert(1))",
      "Formula: $E=mc^2$ and price $499/month.",
    ].join("\n\n");
    render(<ChatMarkdown content={md} />);
    const img = screen.getByRole("img", { name: "Chart" });
    expect(img).toHaveAttribute("src", "https://example.com/chart.png");
    expect(screen.queryByRole("img", { name: "Bad" })).not.toBeInTheDocument();
    expect(screen.getByText("E=mc^2")).toBeInTheDocument();
    expect(screen.getByText(/\$499\/month/)).toBeInTheDocument();
  });
});
