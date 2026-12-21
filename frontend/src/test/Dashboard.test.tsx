import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../components/ui/ToastProvider";
import { AgentFormPage } from "../features/agents/AgentFormPage";
import { AgentsPage } from "../features/agents/AgentsPage";
import { McpPage } from "../features/mcp/McpPage";
import { ProvidersPage } from "../features/providers/ProvidersPage";
import { parseRoute } from "../hooks/useRouter";

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Phase 3 live-API frontend workflows & validation", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("parses all dashboard routes cleanly", () => {
    expect(parseRoute("/").page).toBe("overview");
    expect(parseRoute("/agents").page).toBe("agents");
    expect(parseRoute("/agents/new").page).toBe("agent-new");
    expect(parseRoute("/agents/a1")).toEqual({ page: "agent-details", agentId: "a1" });
    expect(parseRoute("/agents/a1/edit")).toEqual({ page: "agent-edit", agentId: "a1" });
    expect(parseRoute("/agents/a1/console")).toEqual({ page: "console", agentId: "a1" });
    expect(parseRoute("/providers").page).toBe("providers");
    expect(parseRoute("/plugins").page).toBe("plugins");
    expect(parseRoute("/mcp").page).toBe("mcp");
    expect(parseRoute("/console").page).toBe("console");
    expect(parseRoute("/logs").page).toBe("logs");
    expect(parseRoute("/system").page).toBe("system");
    expect(parseRoute("/settings").page).toBe("settings");
  });

  it("renders SQLite agents and supports real start/stop actions", async () => {
    const sample = {
      id: "ag-1",
      slug: "notes-agent",
      name: "Notes Agent",
      description: "Reads notes",
      provider_id: null,
      model: "gpt-4o-mini",
      system_prompt: "",
      lifecycle_state: "created",
      desired_state: "stopped",
      restart_policy: "on_failure",
      max_restarts: 5,
      heartbeat_interval_sec: 10,
      max_concurrent_runs: 1,
      workspace_dir: "workspaces/agents/ag-1",
      parameters: { temperature: 0.2, max_tokens: 1024, max_tool_steps: 6 },
      last_error: null,
      active_process: null,
      created_at: "2026-12-21T00:00:00.000Z",
      updated_at: "2026-12-21T00:00:00.000Z",
    };

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.endsWith("/api/v1/agents") && (!init?.method || init.method === "GET")) {
        return Promise.resolve(jsonResponse([sample]));
      }
      if (url.endsWith("/api/v1/agents/ag-1/start") && init?.method === "POST") {
        return Promise.resolve(
          jsonResponse({
            ...sample,
            lifecycle_state: "running",
            desired_state: "running",
            active_process: {
              id: "proc-1",
              agent_id: "ag-1",
              pid: 4242,
              status: "running",
              started_at: "2026-12-21T00:00:00.000Z",
              exited_at: null,
              exit_code: null,
              stop_reason: null,
              restart_attempt: 0,
              last_heartbeat_at: "2026-12-21T00:00:00.000Z",
              rss_bytes: 32_000_000,
              cpu_percent: null,
            },
          }),
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(
      <ToastProvider>
        <AgentsPage onNavigate={vi.fn()} />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("Notes Agent")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Start Notes Agent" }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Stop Notes Agent" })).toBeInTheDocument();
    });
    expect(screen.getAllByText(/PID 4242/).length).toBeGreaterThanOrEqual(1);
  });

  it("validates AgentFormPage before posting", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse([]));

    const onNavigate = vi.fn();
    render(
      <ToastProvider>
        <AgentFormPage onNavigate={onNavigate} />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByLabelText("Agent Name")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Create Agent" }));

    await waitFor(() => {
      expect(screen.getByText("Enter at least 2 characters.")).toBeInTheDocument();
    });
    expect(onNavigate).not.toHaveBeenCalled();
  });

  it("sends write-only provider secret rotation and never displays plaintext", async () => {
    const prov = {
      id: "prov-1",
      name: "Primary OpenAI",
      provider_type: "openai",
      base_url: "https://api.openai.com/v1",
      default_model: "gpt-4o-mini",
      enabled: true,
      has_secret: false,
      masked_hint: null,
      last_test_status: "untested",
      last_test_error: null,
      updated_at: "2026-12-21T00:00:00.000Z",
    };

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.endsWith("/api/v1/providers") && (!init?.method || init.method === "GET")) {
        return Promise.resolve(jsonResponse([prov]));
      }
      if (url.endsWith("/api/v1/providers/prov-1/secret") && init?.method === "PUT") {
        return Promise.resolve(
          jsonResponse({ ...prov, has_secret: true, masked_hint: "••••9999" }),
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(
      <ToastProvider>
        <ProvidersPage />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("Primary OpenAI")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Set Key" }));
    const keyInput = screen.getByLabelText("API Key (write-only)") as HTMLInputElement;
    expect(keyInput.type).toBe("password");
    fireEvent.change(keyInput, { target: { value: "sk-test-secret-9999" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Key" }));

    await waitFor(() => {
      expect(screen.getByText(/Hint: ••••9999/)).toBeInTheDocument();
    });
    expect(screen.queryByText(/sk-test-secret-9999/)).not.toBeInTheDocument();
  });

  it("blocks non-allowlisted stdio executables in McpPage", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse([]));

    render(
      <ToastProvider>
        <McpPage />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("No MCP servers registered")).toBeInTheDocument();
    });

    fireEvent.click(screen.getAllByRole("button", { name: "Add MCP Server" })[0]!);
    fireEvent.change(screen.getByLabelText("Server Name"), { target: { value: "Bad Server" } });
    fireEvent.change(screen.getByLabelText("Executable"), { target: { value: "bash" } });
    fireEvent.click(screen.getByRole("button", { name: "Add Server" }));

    await waitFor(() => {
      expect(
        screen.getByText("Allowlisted commands only: python, python3, node."),
      ).toBeInTheDocument();
    });
  });
});
