import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../components/ui/ToastProvider";
import { AgentWizardPage } from "../features/agents/AgentWizardPage";
import { MemoryContextPage } from "../features/memory/MemoryContextPage";
import { WorkforceOffice } from "../features/overview/WorkforceOffice";
import { WorkflowsPage } from "../features/workflows/WorkflowsPage";
import { LiveWorkflowCanvas } from "../features/workflows/LiveWorkflowCanvas";
import { parseRoute } from "../hooks/useRouter";
import { assistantTemplate } from "./fixtures";

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("AI Agent Control Center UI", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("parses workflows and memory routes", () => {
    expect(parseRoute("/workflows").page).toBe("workflows");
    expect(parseRoute("/memory").page).toBe("memory");
  });

  it("renders WorkforceOffice desks and updates inspector on click", () => {
    render(
      <WorkforceOffice
        agents={[
          {
            agent_id: "a1",
            slug: "research-01",
            name: "Global AI Research Agent",
            description: "Research",
            lifecycle_state: "created",
            provider_id: "p1",
            provider_name: "Gemini",
            provider_status: "ok",
            model: "gemini-3.5-flash-lite",
            latest_run_id: "r1",
            latest_run_status: "running",
            current_phase: "tool_running",
            current_task: "Research frameworks",
            context_window: 32000,
            estimated_input_tokens: 1200,
            memory_count: 3,
            tool_count: 2,
            tools: ["web_search", "research_search"],
            profile_id: "research-agent",
          },
        ]}
        memoriesTotal={3}
        toolsEnabled={6}
        onNavigate={vi.fn()}
      />,
    );

    expect(screen.getByText("Using Tools")).toBeInTheDocument();
    expect(screen.getByText("Research frameworks")).toBeInTheDocument();
    expect(screen.getByText("1,200 / 32,000")).toBeInTheDocument();
  });

  it("renders LiveWorkflowCanvas zoom/pan/fullscreen and node details", () => {
    render(
      <LiveWorkflowCanvas
        agent={{
          agent_id: "a1",
          slug: "research-01",
          name: "Research Agent",
          description: "",
          lifecycle_state: "created",
          provider_id: "p1",
          provider_name: "Gemini",
          provider_status: "ok",
          model: "gemini-3.5-flash-lite",
          latest_run_id: "r1",
          latest_run_status: "completed",
          current_phase: "completed",
          current_task: "Test",
          context_window: 32000,
          estimated_input_tokens: 800,
          memory_count: 1,
          tool_count: 1,
          tools: ["web_search"],
          profile_id: "research-agent",
        }}
        execState={null}
        liveStage="completed"
      />,
    );

    expect(screen.getByText("100%")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Zoom in workflow" }));
    expect(screen.getByText("120%")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Fullscreen workflow" }));
    expect(screen.getByRole("button", { name: "Exit fullscreen" })).toBeInTheDocument();
  });

  it("renders MemoryContextPage segmented context bar and memory center", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/agents")) {
        return Promise.resolve(
          jsonResponse([
            {
              id: "a1",
              slug: "research",
              name: "Research Agent",
              description: "",
              provider_id: "p1",
              model: "gemini-3.5-flash-lite",
              system_prompt: "",
              lifecycle_state: "created",
              desired_state: "stopped",
              restart_policy: "on_failure",
              max_restarts: 5,
              heartbeat_interval_sec: 10,
              max_concurrent_runs: 1,
              workspace_dir: "ws",
              parameters: { temperature: 0.2, max_tokens: 1024 },
              last_error: null,
              active_process: null,
              created_at: "2026-12-21T00:00:00Z",
              updated_at: "2026-12-21T00:00:00Z",
            },
          ]),
        );
      }
      if (url.endsWith("/api/v1/agents/a1/intelligence")) {
        return Promise.resolve(
          jsonResponse({
            agent_id: "a1",
            profile_id: "research-agent",
            config: {
              memory: {
                enabled: true,
                types: ["working", "long_term"],
                max_entries: 300,
                retrieval_limit: 6,
                importance_threshold: 0.25,
                auto_extract: true,
                retention_days: 60,
                embedding_model: "",
                embedding_min_similarity: 0.3,
              },
              context: {
                context_window: 32000,
                max_output_tokens: 2048,
                tool_reserve: 2000,
                memory_reserve: 2500,
                history_budget: 8000,
                safety_margin: 1500,
                auto_compact: true,
                summary_model: "",
              },
              loop: {
                max_iterations: 6,
                max_tool_calls: 6,
                max_repeated_calls: 2,
                max_consecutive_failures: 2,
                max_retries: 1,
                no_progress_threshold: 2,
                timeout_sec: 120,
                parallel_tools: false,
      ask_before: "never",
      max_tokens_per_run: 0,
      max_tokens_per_day: 0,
              },
              planning: { enabled: true, max_steps: 6 },
            },
            updated_at: null,
          }),
        );
      }
      if (url.endsWith("/api/v1/agents/a1/memory")) {
        return Promise.resolve(jsonResponse([]));
      }
      if (url.endsWith("/api/v1/agents/a1/memory/summary")) {
        return Promise.resolve(
          jsonResponse({
            agent_id: "a1",
            total_entries: 0,
            by_type: {},
            summary_text: "No stored memories.",
          }),
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(
      <ToastProvider>
        <MemoryContextPage />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("Context Window Budget (Estimated)")).toBeInTheDocument();
      expect(screen.getByText("Memory Center (0)")).toBeInTheDocument();
    });
  });

  it("steps through AgentWizardPage prioritizing Gemini", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/providers")) {
        return Promise.resolve(
          jsonResponse([
            {
              id: "p-gem",
              name: "Gemini",
              provider_type: "gemini",
              base_url: "https://generativelanguage.googleapis.com",
              default_model: "gemini-3.5-flash-lite",
              enabled: true,
              options: {},
              has_secret: true,
              masked_hint: "AIza...1234",
              secret_updated_at: null,
              last_test_status: "ok",
              last_test_at: null,
              last_test_error: null,
              created_at: "2026-12-21T00:00:00Z",
              updated_at: "2026-12-21T00:00:00Z",
            },
          ]),
        );
      }
      if (url.endsWith("/api/v1/tools")) {
        return Promise.resolve(
          jsonResponse([
            {
              id: "t1",
              source_type: "builtin",
              source_id: null,
              name: "web_search",
              description: "Search public web",
              permission_scope: "read_only",
              risk_level: "low",
              enabled: true,
              timeout_sec: 20,
              max_output_bytes: 65536,
              input_schema: {},
            },
          ]),
        );
      }
      if (url.endsWith("/api/v1/agent-templates")) {
        return Promise.resolve(jsonResponse([assistantTemplate]));
      }
      if (url.endsWith("/api/v1/skills")) return Promise.resolve(jsonResponse([]));
      if (url.endsWith("/api/v1/execution-profiles")) {
        return Promise.resolve(jsonResponse([]));
      }
      if (url.endsWith("/api/v1/providers/p-gem/models")) {
        return Promise.resolve(
          jsonResponse([
            {
              id: "gemini-3.5-flash-lite",
              name: "Gemini 3.5 Flash Lite",
              provider_type: "gemini",
              context_window: 1000000,
              source: "discovered",
              supports_streaming: true,
              supports_tools: true,
            },
          ]),
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(
      <ToastProvider>
        <AgentWizardPage onNavigate={vi.fn()} />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("1. Agent Identity & Purpose")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "Next Step" }));
    await waitFor(() => {
      expect(screen.getByText("2. Choose AI Provider & Model")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "Next Step" }));
    await waitFor(() => {
      expect(screen.getByText("3. Tools & Skills")).toBeInTheDocument();
      expect(screen.getByText("web_search")).toBeInTheDocument();
    });
  });

  it("connects and disconnects tools in WorkflowsPage via backend permissions API", async () => {
    let savedPerms: unknown[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.endsWith("/api/v1/system/workforce-stats")) {
        return Promise.resolve(
          jsonResponse({
            agents_total: 1,
            agents_active: 0,
            agents_idle: 1,
            agents_queued: 0,
            agents_failed: 0,
            runs_active: 0,
            runs_completed: 0,
            runs_failed: 0,
            avg_duration_ms: null,
            total_prompt_tokens: 0,
            total_completion_tokens: 0,
            total_tokens: 0,
            tool_calls_total: 0,
            tool_failures_total: 0,
            memories_total: 0,
            tools_registered: 1,
            tools_enabled: 1,
            agents: [
              {
                agent_id: "a1",
                slug: "research-01",
                name: "Research Agent",
                description: "",
                lifecycle_state: "created",
                provider_id: null,
                provider_name: null,
                provider_status: null,
                model: "gemini-3.5-flash-lite",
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
              },
            ],
          }),
        );
      }
      if (url.endsWith("/api/v1/providers")) return Promise.resolve(jsonResponse([]));
      if (url.endsWith("/api/v1/mcp/servers")) return Promise.resolve(jsonResponse([]));
      if (url.endsWith("/api/v1/tools")) {
        return Promise.resolve(
          jsonResponse([
            {
              id: "t1",
              source_type: "builtin",
              source_id: null,
              name: "web_search",
              description: "Search",
              permission_scope: "read_only",
              risk_level: "low",
              enabled: true,
              timeout_sec: 20,
              max_output_bytes: 65536,
              input_schema: {},
            },
          ]),
        );
      }
      if (url.endsWith("/api/v1/agents/a1/permissions") && init?.method !== "PUT") {
        return Promise.resolve(jsonResponse([]));
      }
      if (url.endsWith("/api/v1/agents/a1/permissions") && init?.method === "PUT") {
        savedPerms = JSON.parse(String(init.body || "[]")) as unknown[];
        return Promise.resolve(jsonResponse(savedPerms));
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(
      <ToastProvider>
        <WorkflowsPage onNavigate={vi.fn()} />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("Connect / Disconnect Nodes")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    await waitFor(() => {
      expect(savedPerms).toEqual([
        { scope_type: "tool", resource_id: "web_search", action: "invoke", allowed: true },
      ]);
    });
  });
});
