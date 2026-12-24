import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AgentBlueprint } from "../api/modules/agentSetup";
import { AppShell } from "../components/layout/AppShell";
import { ToastProvider } from "../components/ui/ToastProvider";
import { parseAgentFile } from "../features/agents/agentFile";
import { applyMemoryPreset, applyProfile, NUMBER_SETTINGS } from "../features/agents/agentSettings";
import { AgentFilesSection } from "../features/agents/AgentFilesSection";
import { AgentIntelligenceSection } from "../features/agents/AgentIntelligenceSection";
import { AgentSchedulesSection } from "../features/agents/AgentSchedulesSection";
import { AgentWizardPage } from "../features/agents/AgentWizardPage";
import { ConsolePage } from "../features/console/ConsolePage";
import { McpPage } from "../features/mcp/McpPage";
import { MemoryContextPage } from "../features/memory/MemoryContextPage";
import { SettingsPage } from "../features/settings/SettingsPage";
import { WorkflowsPage } from "../features/workflows/WorkflowsPage";
import { parseRoute } from "../hooks/useRouter";
import { withToolGrant } from "../utils/permissions";
import {
  agent,
  assistantTemplate,
  blueprint,
  codingProfile,
  intelligence,
  provider,
  tool,
} from "./fixtures";

interface Call {
  method: string;
  path: string;
  body: unknown;
}

let calls: Call[];
let routes: Record<string, unknown>;

/** A small fake server: "METHOD /path" → answer. A function gets the request body. */
function serve(table: Record<string, unknown>) {
  routes = table;
}

function sent(method: string, path: string): unknown {
  return calls.find((c) => c.method === method && c.path === path)?.body;
}

function show(ui: ReactNode) {
  return render(<ToastProvider>{ui}</ToastProvider>);
}

beforeEach(() => {
  calls = [];
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const method = init?.method ?? "GET";
    const path = String(input).replace(/^https?:\/\/[^/]+/, "").replace("/api/v1", "");
    const raw = init?.body;
    const body: unknown = typeof raw === "string" ? JSON.parse(raw) : raw;
    calls.push({ method, path, body });
    const key = `${method} ${path}`;
    if (!(key in routes)) {
      return Promise.resolve(
        new Response(JSON.stringify({ error: { code: "NOT_FOUND", message: `No ${key}` } }), {
          status: 404,
          headers: { "Content-Type": "application/json" },
        }),
      );
    }
    const answer = routes[key];
    const data: unknown =
      typeof answer === "function" ? (answer as (b: unknown) => unknown)(body) : answer;
    return Promise.resolve(
      data === undefined
        ? new Response(null, { status: 204 })
        : new Response(JSON.stringify(data), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
    );
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

const next = () => fireEvent.click(screen.getByRole("button", { name: "Next Step" }));

describe("Create Agent wizard", () => {
  const wizardRoutes = {
    "GET /providers": [provider],
    "GET /providers/p1/models": [],
    "GET /tools": [
      tool("time.now"),
      tool("notes.add", { source_type: "plugin", source_id: "notes", risk_level: "medium" }),
    ],
    "GET /execution-profiles": [codingProfile],
    "GET /agent-templates": [
      { id: "t1", is_builtin: false, blueprint: { ...blueprint, name: "Mine", tools: [] } },
      assistantTemplate,
    ],
    "GET /skills": [],
    "POST /agents/import": { agent, warnings: [] },
    "POST /agents/a1/start": { ...agent, desired_state: "running" },
  };
  const imported = () =>
    sent("POST", "/agents/import") as {
      slug: string;
      provider_id: string;
      blueprint: AgentBlueprint;
    };

  it("creates the agent in one step with every choice, then starts it", async () => {
    serve(wizardRoutes);
    const onNavigate = vi.fn();
    show(<AgentWizardPage onNavigate={onNavigate} />);

    fireEvent.change(await screen.findByLabelText("Agent Name"), { target: { value: "My Bot" } });
    next();
    next();
    fireEvent.click(screen.getByRole("button", { name: "Add notes.add" }));
    next();
    fireEvent.click(screen.getByRole("button", { name: /No Memory/ }));
    next();
    next();
    expect(screen.getByLabelText("Run Time Limit (seconds)")).toHaveValue(120);
    fireEvent.click(screen.getByRole("button", { name: /Coding Agent/ }));
    expect(screen.getByLabelText("Run Time Limit (seconds)")).toHaveValue(240);
    fireEvent.change(screen.getByLabelText("Ask Me Before Tools Run"), {
      target: { value: "medium" },
    });
    next();
    fireEvent.click(screen.getByRole("button", { name: "Create & Start" }));

    await waitFor(() => expect(onNavigate).toHaveBeenCalledWith("/agents/a1/console"));
    const { slug, provider_id, blueprint: bp } = imported();
    expect(slug).toBe("my-bot");
    expect(provider_id).toBe("p1");
    expect(bp.tools).toEqual(["time.now", "notes.add"]);
    expect(bp.restart_policy).toBeNull();
    expect(bp.intelligence.memory.enabled).toBe(false);
    expect(bp.intelligence.context.history_budget).toBe(0);
    expect(bp.intelligence.loop.timeout_sec).toBe(240);
    expect(bp.intelligence.loop.ask_before).toBe("medium");
    expect(calls.some((c) => c.path === "/agents/a1/start")).toBe(true);
  });

  it("does not start an agent that is only saved", async () => {
    serve(wizardRoutes);
    const onNavigate = vi.fn();
    show(<AgentWizardPage onNavigate={onNavigate} />);
    await screen.findByLabelText("Agent Name");
    fireEvent.click(screen.getByRole("button", { name: /Review/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save Without Starting" }));
    await waitFor(() => expect(onNavigate).toHaveBeenCalledWith("/agents/a1"));
    expect(calls.some((c) => c.path === "/agents/a1/start")).toBe(false);
  });

  it("opens with the settings of the agent that is copied", async () => {
    serve({
      ...wizardRoutes,
      "GET /agents/a9/export": {
        ...blueprint,
        name: "Research",
        provider: "Main",
        model: "special-model",
        tools: ["time.now", "gone.tool"],
      },
    });
    show(<AgentWizardPage copyFrom="a9" onNavigate={vi.fn()} />);
    expect(await screen.findByLabelText("Agent Name")).toHaveValue("Research (copy)");
    expect(screen.getByLabelText("Slug")).toHaveValue("research-copy");
    next();
    next();
    expect(screen.getByText(/left out when you create the agent: gone.tool/)).toBeInTheDocument();
    next();
    fireEvent.click(screen.getByRole("button", { name: /Review/ }));
    expect(screen.getByText("special-model")).toBeInTheDocument();
  });

  it("sends the user to the step with the wrong value and creates nothing", async () => {
    serve(wizardRoutes);
    show(<AgentWizardPage onNavigate={vi.fn()} />);
    await screen.findByLabelText("Agent Name");
    fireEvent.click(screen.getByRole("button", { name: /Behavior/ }));
    fireEvent.change(screen.getByLabelText("Max Iterations"), { target: { value: "99" } });
    next();
    fireEvent.click(screen.getByRole("button", { name: "Create & Start" }));
    expect(await screen.findByText("6. Behavior & Limits")).toBeInTheDocument();
    expect(screen.getAllByText(/whole number from 1 to 25/).length).toBeGreaterThan(0);
    expect(imported()).toBeUndefined();
  });

  it("loads the user's own template and can delete it after a question", async () => {
    serve({ ...wizardRoutes, "DELETE /agent-templates/t1": undefined });
    show(<AgentWizardPage onNavigate={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Mine (yours)" }));
    expect(screen.getByLabelText("Agent Name")).toHaveValue("Mine");
    fireEvent.click(screen.getByRole("button", { name: "Delete This Template" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Delete Template" }));
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Mine (yours)" })).not.toBeInTheDocument(),
    );
  });

  it("knows the address for a copy", () => {
    expect(parseRoute("/agents/a9/copy")).toEqual({ page: "agent-new", copyFrom: "a9" });
  });
});

describe("agent files for export and import", () => {
  it("reads back an exported agent unchanged", () => {
    expect(parseAgentFile(JSON.stringify(blueprint), blueprint)).toEqual(blueprint);
  });

  it("takes defaults for missing or wrong values", () => {
    const text = JSON.stringify({
      format: "termux-ai-os/agent",
      version: 1,
      name: 5,
      tools: ["a", 1, null],
      intelligence: { loop: { max_iterations: 9, timeout_sec: "long" } },
      restart_policy: "sometimes",
    });
    const parsed = parseAgentFile(text, blueprint);
    expect(parsed.name).toBe(blueprint.name);
    expect(parsed.tools).toEqual(["a"]);
    expect(parsed.intelligence.loop.max_iterations).toBe(9);
    expect(parsed.intelligence.loop.timeout_sec).toBe(120);
    expect(parsed.restart_policy).toBeNull();
  });

  it.each([
    ["{", "not valid JSON"],
    ["[]", "not an exported agent"],
    ['{"format":"other"}', "not an exported agent"],
    ['{"format":"termux-ai-os/agent","version":2}', "newer version"],
  ])("refuses %s", (text, reason) => {
    expect(() => parseAgentFile(text, blueprint)).toThrow(reason);
  });
});

describe("agent settings", () => {
  it("shows every setting that the server has", async () => {
    serve({
      "GET /execution-profiles": [codingProfile],
      "GET /agents/a1/intelligence": { agent_id: "a1", profile_id: null, config: intelligence, updated_at: null },
      "GET /agents/a1/memory": [],
    });
    show(<AgentIntelligenceSection agentId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Advanced View" }));

    for (const setting of NUMBER_SETTINGS) {
      expect(screen.getByLabelText(setting.label)).toBeInTheDocument();
    }
    // Fields with their own control. Together with the numbers this must be the whole config.
    const others = {
      "memory.enabled": "Enable persistent memory",
      "memory.types": "Enabled Memory Types",
      "memory.auto_extract": "Auto-save episodic run summaries",
      "memory.embedding_model": "Memory Embedding Model",
      "memory.embedding_min_similarity": "Minimum Similarity",
      "context.auto_compact": "Auto-compact older context",
      "context.summary_model": "Chat Summary Model",
      "loop.parallel_tools": "Run read-only tools at the same time",
      "loop.ask_before": "Ask Me Before Tools Run",
      "planning.enabled": "Enable task planning",
    };
    for (const label of Object.values(others)) {
      expect(screen.getByLabelText(label)).toBeInTheDocument();
    }
    const shown = [...NUMBER_SETTINGS.map((s) => `${s.part}.${s.key}`), ...Object.keys(others)];
    const all = Object.entries(intelligence).flatMap(([part, values]) =>
      Object.keys(values as object).map((key) => `${part}.${key}`),
    );
    expect(shown.sort()).toEqual(all.sort());
  });

  it("does not save a wrong number", async () => {
    serve({
      "GET /execution-profiles": [],
      "GET /agents/a1/intelligence": { agent_id: "a1", profile_id: null, config: intelligence, updated_at: null },
      "GET /agents/a1/memory": [],
    });
    show(<AgentIntelligenceSection agentId="a1" />);
    fireEvent.change(await screen.findByLabelText("Run Time Limit (seconds)"), {
      target: { value: "" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save Intelligence" }));
    expect(screen.getAllByText(/number from 5 to 1,800/).length).toBeGreaterThan(0);
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("asks before it deletes all memories", async () => {
    serve({
      "GET /execution-profiles": [],
      "GET /agents/a1/intelligence": { agent_id: "a1", profile_id: null, config: intelligence, updated_at: null },
      "GET /agents/a1/memory": [{ id: "m1", memory_type: "long_term", content: "Fact", summary: null }],
      "DELETE /agents/a1/memory": undefined,
    });
    show(<AgentIntelligenceSection agentId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Clear all" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Delete All" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  it("keeps approval and token limits when a profile is chosen", () => {
    const current = {
      ...intelligence,
      loop: { ...intelligence.loop, ask_before: "all" as const, max_tokens_per_day: 500 },
    };
    const result = applyProfile(current, codingProfile);
    expect(result.loop).toMatchObject({ ask_before: "all", max_tokens_per_day: 500, timeout_sec: 240 });
  });

  it("brings chat history back when memory is turned on again", () => {
    const none = applyMemoryPreset(intelligence, "none");
    expect(none.context.history_budget).toBe(0);
    expect(applyMemoryPreset(none, "persistent").context.history_budget).toBe(8000);
  });
});

describe("permissions", () => {
  const pluginGrant = {
    scope_type: "plugin" as const,
    resource_id: "notes",
    action: "invoke" as const,
    allowed: true,
  };

  it("adds the owner of a plugin or MCP tool", () => {
    const mcp = tool("mcp.gh.list", { source_type: "mcp", source_id: "srv" });
    expect(withToolGrant([], mcp, true).map((g) => [g.scope_type, g.resource_id])).toEqual([
      ["tool", "mcp.gh.list"],
      ["mcp_server", "srv"],
    ]);
  });

  it("turns a denied tool on and leaves one entry", () => {
    const denied = {
      scope_type: "tool" as const,
      resource_id: "time.now",
      action: "invoke" as const,
      allowed: false,
    };
    expect(withToolGrant([denied], tool("time.now"), true)).toEqual([{ ...denied, allowed: true }]);
  });

  it("keeps the plugin permission when Workflows connects another tool", async () => {
    serve({
      "GET /system/workforce-stats": {
        agents: [{ agent_id: "a1", name: "Helper", model: "m", provider_id: null, tools: [], tool_count: 0, latest_run_id: null, lifecycle_state: "stopped", memory_count: 0 }],
      },
      "GET /providers": [],
      "GET /mcp/servers": [],
      "GET /tools": [tool("time.now")],
      "GET /agents/a1/permissions": [{ id: "g1", agent_id: "a1", ...pluginGrant }],
      "PUT /agents/a1/permissions": (body: unknown) => body,
    });
    show(<WorkflowsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect" }));
    await waitFor(() => expect(sent("PUT", "/agents/a1/permissions")).toBeDefined());
    expect(sent("PUT", "/agents/a1/permissions")).toEqual([
      pluginGrant,
      { scope_type: "tool", resource_id: "time.now", action: "invoke", allowed: true },
    ]);
  });
});

describe("approvals", () => {
  const approval = {
    id: "ap1",
    agent_id: "a1",
    agent_name: "Helper",
    run_id: "r1",
    tool_name: "workspace.write_file",
    risk_level: "medium",
    arguments: { path: "notes.txt" },
    created_at: "2026-12-21T00:00:00Z",
    expires_at: "2026-12-21T00:10:00Z",
  };

  it.each([
    ["Approve", true],
    ["Deny", false],
  ])("%s answers the waiting tool from any page", async (label, approve) => {
    serve({ "GET /approvals": [approval], "POST /approvals/ap1": approval });
    show(
      <AppShell title="Overview" activeNavId="overview">
        <div>Content</div>
      </AppShell>,
    );
    const banner = await screen.findByRole("region", { name: "Waiting for your approval" });
    expect(within(banner).getByText(/notes\.txt/)).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: `${label} workspace.write_file for Helper` }),
    );
    await waitFor(() => expect(banner).not.toBeInTheDocument());
    expect(sent("POST", "/approvals/ap1")).toEqual({ approve });
  });
});

describe("files and schedules", () => {
  it("uploads the file itself and asks before it replaces one", async () => {
    serve({
      "GET /agents/a1/files": [{ path: "data.csv", size_bytes: 3, modified_at: "2026-12-21T00:00:00Z" }],
      "PUT /agents/a1/files/content?path=data.csv": { path: "data.csv" },
    });
    show(<AgentFilesSection agentId="a1" />);
    const link = await screen.findByRole("link", { name: "Download data.csv" });
    expect(link.getAttribute("href")).toContain("/agents/a1/files/content?path=data.csv");
    const file = new File(["a,b"], "data.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText("File to upload"), { target: { files: [file] } });
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Replace" }));
    await waitFor(() =>
      expect(sent("PUT", "/agents/a1/files/content?path=data.csv")).toBe(file),
    );
  });

  it("saves a schedule and refuses a wrong interval", async () => {
    serve({ "GET /agents/a1/schedules": [], "POST /agents/a1/schedules": {} });
    show(<AgentSchedulesSection agentId="a1" />);
    await screen.findByText("No schedules yet");
    fireEvent.click(screen.getByRole("button", { name: "Add Schedule" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "News" } });
    fireEvent.change(screen.getByLabelText("Task"), { target: { value: "Read the news" } });
    fireEvent.change(screen.getByLabelText("Repeat"), { target: { value: "minutes" } });
    fireEvent.change(screen.getByLabelText("Minutes"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Schedule" }));
    expect(screen.getByRole("alert")).toHaveTextContent("from 5 to 10,080");
    fireEvent.change(screen.getByLabelText("Minutes"), { target: { value: "30" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Schedule" }));
    await waitFor(() =>
      expect(sent("POST", "/agents/a1/schedules")).toEqual({
        name: "News",
        prompt: "Read the news",
        every_minutes: 30,
        daily_at: null,
        enabled: true,
      }),
    );
  });
});

describe("pages that had bugs", () => {
  it("pins a memory with PATCH", async () => {
    const memory = { id: "m1", memory_type: "long_term", content: "Fact", importance: 0.6, version: 1, source_ref: null };
    serve({
      "GET /agents": [agent],
      "GET /agents/a1/intelligence": { agent_id: "a1", profile_id: null, config: intelligence, updated_at: null },
      "GET /agents/a1/memory": [memory],
      "GET /agents/a1/memory/summary": { summary_text: "One" },
      "PATCH /agents/a1/memory/m1": { ...memory, importance: 1 },
    });
    show(<MemoryContextPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Pin" }));
    expect(await screen.findByRole("button", { name: "Unpin" })).toBeInTheDocument();
  });

  it("makes tokens that can start a run", async () => {
    serve({
      "GET /settings": {
        max_running_agents: 4,
        log_retention_days: 14,
        default_restart_policy: "on_failure",
        session_idle_minutes: 120,
        daily_token_limit: 0,
        web_search_provider: "",
        web_search_base_url: "",
      },
      "PATCH /settings": (body: unknown) => body,
      "GET /auth/tokens": [],
      "GET /system/backups": [],
      "GET /settings/secrets": [{ name: "tavily", hint: null }],
      "PUT /settings/secrets/tavily": { name: "tavily", hint: "tvly…9999" },
    });
    show(<SettingsPage />);
    fireEvent.change(await screen.findByLabelText("Daily Token Limit"), { target: { value: "5000" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Settings" }));
    await waitFor(() =>
      expect(sent("PATCH", "/settings")).toMatchObject({ daily_token_limit: 5000 }),
    );

    fireEvent.change(await screen.findByLabelText("Tavily API Key"), { target: { value: "tvly-test-9999" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Tavily API Key" }));
    expect(await screen.findByText("Saved: tvly…9999")).toBeInTheDocument();
    expect(screen.getByLabelText("Tavily API Key")).toHaveValue("");

    fireEvent.click(screen.getByRole("button", { name: "Create Token" }));
    fireEvent.change(screen.getByLabelText("Token Label"), { target: { value: "Script" } });
    fireEvent.click(screen.getByRole("button", { name: "Generate Token" }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({
        name: "Script",
        scopes: ["agents:read", "runs:execute"],
      }),
    );
  });

  it("offers Start in the console while the agent is stopped", async () => {
    serve({
      "GET /agents": [agent],
      "GET /agents/a1/conversations": [],
      "POST /agents/a1/start": { ...agent, desired_state: "running", lifecycle_state: "running" },
    });
    show(<ConsolePage initialAgentId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Start Agent" }));
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Start Agent" })).not.toBeInTheDocument(),
    );
  });

  it("sets a variable value of a stdio MCP server", async () => {
    serve({
      "GET /mcp/servers": [
        { id: "s1", name: "GitHub", transport: "stdio", endpoint: "node", args: [], env_keys: ["GITHUB_TOKEN"], secrets: {}, timeout_sec: 30, enabled: true, status: "disconnected", last_error: null },
      ],
      "PUT /mcp/servers/s1/secret": { hint: "abc…" },
    });
    show(<McpPage />);
    expect(await screen.findByText(/GITHUB_TOKEN: not set/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set Values" }));
    fireEvent.change(screen.getByLabelText("Value"), { target: { value: "test-value" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(sent("PUT", "/mcp/servers/s1/secret")).toEqual({
        token: "test-value",
        env_key: "GITHUB_TOKEN",
      }),
    );
  });
});
