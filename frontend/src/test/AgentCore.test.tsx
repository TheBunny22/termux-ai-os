import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../components/ui/ToastProvider";
import { AgentIntelligenceSection } from "../features/agents/AgentIntelligenceSection";
import { RunDetails } from "../features/console/RunDetails";

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const sampleProfile = {
  id: "research-agent",
  name: "Research Agent",
  description: "Structured planning",
  is_builtin: true,
  config: {
    memory: {
      enabled: true,
      types: ["working", "short_term", "long_term", "episodic"],
      max_entries: 500,
      retrieval_limit: 8,
      importance_threshold: 0.3,
      auto_extract: true,
      retention_days: 90,
      embedding_model: "",
      embedding_min_similarity: 0.3,
    },
    context: {
      context_window: 32000,
      max_output_tokens: 2048,
      tool_reserve: 2500,
      memory_reserve: 3500,
      history_budget: 10000,
      safety_margin: 2000,
      auto_compact: true,
      summary_model: "",
    },
    loop: {
      max_iterations: 8,
      max_tool_calls: 8,
      max_repeated_calls: 2,
      max_consecutive_failures: 2,
      max_retries: 1,
      no_progress_threshold: 2,
      timeout_sec: 180,
      parallel_tools: false,
      ask_before: "never",
      max_tokens_per_run: 0,
      max_tokens_per_day: 0,
    },
    planning: { enabled: true, max_steps: 7 },
  },
  created_at: "2026-12-21T00:00:00Z",
  updated_at: "2026-12-21T00:00:00Z",
};

describe("Agent Core UI", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("loads intelligence config, switches to Advanced, and manages memories", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.endsWith("/api/v1/execution-profiles")) {
        return Promise.resolve(jsonResponse([sampleProfile]));
      }
      if (url.endsWith("/api/v1/agents/a1/intelligence")) {
        return Promise.resolve(
          jsonResponse({
            agent_id: "a1",
            profile_id: "research-agent",
            config: sampleProfile.config,
            updated_at: "2026-12-21T00:00:00Z",
          }),
        );
      }
      if (url.endsWith("/api/v1/agents/a1/memory") && (!init?.method || init.method === "GET")) {
        return Promise.resolve(jsonResponse([]));
      }
      if (url.endsWith("/api/v1/agents/a1/memory") && init?.method === "POST") {
        const body = JSON.parse(String(init.body || "{}")) as {
          memory_type: string;
          content: string;
        };
        return Promise.resolve(
          jsonResponse(
            {
              id: "mem-1",
              agent_id: "a1",
              run_id: null,
              user_id: "u1",
              memory_type: body.memory_type,
              content: body.content,
              summary: null,
              source_ref: null,
              metadata: {},
              importance: 0.7,
              version: 1,
              access_count: 0,
              expires_at: null,
              created_at: "2026-12-21T00:00:00Z",
              updated_at: "2026-12-21T00:00:00Z",
              score: null,
            },
            201,
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(
      <ToastProvider>
        <AgentIntelligenceSection agentId="a1" />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("Agent Intelligence (Core Engine)")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Advanced View" }));
    expect(screen.getByLabelText("Max Iterations")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("New memory content"), {
      target: { value: "Prefer concise reports" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));

    await waitFor(() => {
      expect(screen.getByText("Prefer concise reports")).toBeInTheDocument();
    });
  });

  it("displays context metrics, memories, and task plan in RunDetails", () => {
    render(
      <RunDetails
        agent={undefined}
        run={{
          id: "run-1234567890",
          agent_id: "a1",
          conversation_id: null,
          status: "completed",
          input_text: "Research",
          output_text: "Done",
          provider_type: "gemini",
          model: "gemini-3.5-flash-lite",
          prompt_tokens: 100,
          completion_tokens: 50,
          total_tokens: 150,
          latency_ms: 1200,
          error_code: null,
          error_message: null,
          cancel_requested: false,
          created_at: "2026-12-21T00:00:00Z",
          started_at: "2026-12-21T00:00:00Z",
          completed_at: "2026-12-21T00:00:01Z",
        }}
        executionState={{
          run_id: "run-1234567890",
          agent_id: "a1",
          current_phase: "completed",
          current_task: "Research",
          plan: [{ id: "step_1", title: "Review request & context", status: "completed", note: null }],
          completed_steps: ["Review request & context"],
          pending_steps: [],
          memory_refs: ["m1", "m2"],
          saved_memory_refs: ["m3"],
          context_summary: null,
          context_metrics: {
            context_window: 32000,
            estimated_input_tokens: 1400,
            memory_tokens: 240,
            compactions: 1,
          },
          iteration_count: 2,
          tool_call_count: 1,
          retry_count: 0,
          no_progress_count: 0,
          resumable: false,
          last_successful_op: "completed",
          completion_reason: "completed",
          error_info: null,
          created_at: "2026-12-21T00:00:00Z",
          updated_at: "2026-12-21T00:00:01Z",
        }}
        durationMs={1200}
        totalTokens={150}
        toolCount={1}
        errorCode={null}
        errorMessage={null}
      />,
    );

    expect(screen.getByText(/1,400 \/ 32,000/)).toBeInTheDocument();
    expect(screen.getByText("2 read · 1 saved")).toBeInTheDocument();
    expect(screen.getByText("Review request & context")).toBeInTheDocument();
  });
});
