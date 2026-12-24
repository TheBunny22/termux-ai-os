import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "../components/layout/AppShell";
import { ToastProvider } from "../components/ui/ToastProvider";
import { ControlPage } from "../features/control/ControlPage";
import { parseRoute } from "../hooks/useRouter";

const auth = vi.hoisted(() => ({ role: "admin" }));

vi.mock("../features/auth/AuthContext", () => ({
  useAuth: () => ({ user: { role: auth.role } }),
}));
vi.mock("../hooks/useWebSocket", () => ({
  useWebSocketEvents: () => undefined,
  useWebSocketReconnect: () => undefined,
  useWebSocketStatus: () => "connected",
}));

const agent = {
  id: "sys-1",
  slug: "termux-system-admin",
  name: "System Control Center",
  description: "",
  provider_id: "p1",
  model: "smart-model",
  system_prompt: "",
  lifecycle_state: "running",
  desired_state: "running",
  restart_policy: "never",
  max_restarts: 0,
  heartbeat_interval_sec: 10,
  max_concurrent_runs: 1,
  workspace_dir: "w",
  parameters: { temperature: 0.2, max_tokens: 2048 },
  last_error: null,
  active_process: null,
  created_at: "t",
  updated_at: "t",
};
const provider = {
  id: "p1",
  name: "My Provider",
  provider_type: "openai",
  base_url: "https://api.openai.com/v1",
  default_model: "small-model",
  enabled: true,
  has_secret: true,
  masked_hint: null,
  last_test_status: "ok",
  last_test_error: null,
  updated_at: "t",
};
const off = {
  enabled: false,
  agent: null,
  provider_name: null,
  skill_id: "termux-ai-os-system",
  skill_approved: false,
};
const on = { ...off, enabled: true, agent, provider_name: "My Provider" };

let status: object;
let providers: object[];
let calls: { method: string; url: string; body: unknown }[];
let failing: boolean;
let actions: Record<string, unknown>[];
let decided: Record<string, unknown>;

function answer(data: unknown, code = 200): Response {
  return new Response(JSON.stringify(data), {
    status: code,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  auth.role = "admin";
  status = off;
  providers = [provider];
  calls = [];
  failing = false;
  actions = [];
  decided = {};
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input instanceof Request ? input.url : input);
    const method = init?.method ?? "GET";
    const body = init?.body ? (JSON.parse(String(init.body)) as unknown) : null;
    calls.push({ method, url, body });
    if (failing) return answer({ error: { code: "X", message: "Server is busy." } }, 503);
    if (url.includes("/control/actions")) {
      if (method === "POST") actions = actions.map((a) => ({ ...a, ...decided }));
      return answer(method === "POST" ? actions[0] : actions);
    }
    if (url.includes("/control")) {
      if (method === "PUT") status = (body as { enabled: boolean }).enabled ? on : { ...on, enabled: false };
      return answer(status);
    }
    if (url.includes("/models")) return answer([]);
    if (url.includes("/providers")) return answer(providers);
    return answer(url.includes("/execution") ? {} : []);
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

function open(onNavigate = vi.fn()) {
  render(
    <ToastProvider>
      <ControlPage onNavigate={onNavigate} />
    </ToastProvider>,
  );
  return onNavigate;
}

const puts = () => calls.filter((c) => c.method === "PUT").map((c) => c.body);

describe("Control Center page", () => {
  it("tells other people it is for administrators, and asks the server nothing", () => {
    auth.role = "operator";
    open();
    expect(screen.getByText("Only for administrators")).toBeInTheDocument();
    expect(calls).toEqual([]);
  });

  it("is turned on with a chosen model, after saying where the data goes", async () => {
    open();
    expect(screen.getByText("Opening the Control Center…")).toBeInTheDocument();
    const button = await screen.findByRole("button", { name: "Turn On" });
    expect(screen.getByText(/are sent to this provider/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Turn Off" })).toBeNull();

    fireEvent.click(button);
    expect(await screen.findByRole("log")).toBeInTheDocument();
    expect(puts()).toEqual([{ provider_id: "p1", model: "small-model", enabled: true }]);
    expect(screen.getByText(/Nothing changes until you approve/)).toBeInTheDocument();
    // The list of ordinary agents is never requested.
    expect(calls.some((c) => /\/agents(\?|$)/.test(c.url))).toBe(false);
  });

  it("asks for a model instead of sending an empty one", async () => {
    providers = [{ ...provider, default_model: null }];
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Turn On" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose a model.");
    expect(puts()).toEqual([]);
  });

  it("changes the model and turns off, keeping the saved model", async () => {
    status = on;
    open();
    fireEvent.click(await screen.findByRole("button", { name: /Change model, currently smart-model/ }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(await screen.findByRole("button", { name: /Change model/ }));
    fireEvent.click(screen.getByRole("button", { name: "Turn Off" }));
    expect(await screen.findByRole("button", { name: "Turn On" })).toBeInTheDocument();
    expect(puts()).toEqual([{ provider_id: "p1", model: "smart-model", enabled: false }]);
  });

  it("asks for a new provider when the old one is gone", async () => {
    status = { ...on, agent: { ...agent, provider_id: null } };
    open();
    expect(await screen.findByLabelText("Provider")).toHaveValue("p1");
    expect(screen.queryByRole("log")).toBeNull();
  });

  it("links to the guide until it is approved", async () => {
    status = on;
    const onNavigate = open();
    fireEvent.click(await screen.findByRole("button", { name: "Review" }));
    expect(onNavigate).toHaveBeenCalledWith("/skills");
  });

  it("shows no such link once the guide is approved", async () => {
    status = { ...on, skill_approved: true };
    open();
    await screen.findByRole("log");
    expect(screen.queryByRole("button", { name: "Review" })).toBeNull();
  });

  it("leads to Providers when none is turned on", async () => {
    providers = [{ ...provider, enabled: false }];
    const onNavigate = open();
    fireEvent.click(await screen.findByRole("button", { name: "Open Providers" }));
    expect(onNavigate).toHaveBeenCalledWith("/providers");
  });

  it("shows an error and loads again on retry", async () => {
    failing = true;
    open();
    expect(await screen.findByRole("alert")).toHaveTextContent("Server is busy.");
    failing = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("button", { name: "Turn On" })).toBeInTheDocument();
  });

  it("keeps the form when saving fails", async () => {
    open();
    const button = await screen.findByRole("button", { name: "Turn On" });
    failing = true;
    fireEvent.click(button);
    await waitFor(() => expect(screen.getByText("Server is busy.")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Turn On" })).toBeEnabled();
  });
});

const change = {
  id: "a1",
  tool_name: "system.update_agent",
  target_type: "agent",
  target_id: "x",
  title: "Change the agent 'Writer'",
  notes: ["New access: web_fetch (medium risk)."],
  changes: [
    { field: "tools", before: ["time.now"], after: ["time.now", "web_fetch"] },
    { field: "system_prompt", before: "", after: "<b>Write</b>" },
    { field: "memory.enabled", before: true, after: false },
    { field: "loop.max_tokens_per_day", before: 0, after: 500 },
    { field: "loop.ask_before", before: "never", after: "medium" },
  ],
  status: "pending",
  undoable: false,
  error: null,
  created_at: "2026-01-01T00:00:00Z",
  decided_at: null,
  expires_at: "2026-01-02T00:00:00Z",
};
const posts = () => calls.filter((c) => c.method === "POST" && c.url.includes("/actions"));

describe("Proposed changes", () => {
  beforeEach(() => {
    status = { ...on, skill_approved: true };
  });

  it("shows the exact values and what to look at first, then sends one answer", async () => {
    actions = [change];
    decided = { status: "applied", undoable: true };
    open();
    const card = await screen.findByRole("article", { name: change.title });
    expect(within(card).getByRole("listitem")).toHaveTextContent("New access: web_fetch");
    expect(card).toHaveTextContent("ToolsNowtime.nowNewtime.now, web_fetch");
    expect(card).toHaveTextContent("InstructionsNowNoneNew<b>Write</b>");
    expect(card).toHaveTextContent("Memory: enabledNowOnNewOff");
    expect(card).toHaveTextContent("NowNo limitNew500");
    expect(card).toHaveTextContent("NowNeverNewBefore medium- and high-risk tools");
    expect(card).toHaveTextContent("Nothing has changed yet.");

    const approve = within(card).getByRole("button", { name: `Approve: ${change.title}` });
    fireEvent.click(approve);
    fireEvent.click(approve);
    expect(await screen.findByText(`${change.title}: done.`)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("article")).toBeNull());
    expect(posts().map((c) => [c.url, c.body])).toEqual([
      ["/api/v1/control/actions/a1", { approve: true }],
    ]);
  });

  it("can be refused", async () => {
    actions = [change];
    decided = { status: "refused" };
    open();
    fireEvent.click(await screen.findByRole("button", { name: /^Refuse:/ }));
    expect(await screen.findByText(`${change.title}: refused.`)).toBeInTheDocument();
    expect(posts()[0]?.body).toEqual({ approve: false });
  });

  it("says why an approved change was not made", async () => {
    actions = [change];
    decided = { status: "failed", error: "It was changed in the meantime." };
    open();
    fireEvent.click(await screen.findByRole("button", { name: /^Approve:/ }));
    expect(await screen.findByText(/It was changed in the meantime/)).toBeInTheDocument();
    expect(screen.queryByText(/: done\./)).toBeNull();
  });

  it("keeps the card when the answer cannot be sent", async () => {
    actions = [change];
    open();
    const approve = await screen.findByRole("button", { name: /^Approve:/ });
    failing = true;
    fireEvent.click(approve);
    expect((await screen.findAllByText("Server is busy.")).length).toBeGreaterThan(0);
    await waitFor(() => expect(approve).toBeEnabled());
  });

  it("lists earlier changes and can undo one", async () => {
    actions = [
      {
        ...change,
        title: "Create the agent 'News'",
        changes: [{ field: "slug", before: null, after: "news" }],
        status: "applied",
        undoable: true,
      },
    ];
    decided = { status: "undone", undoable: false };
    open();
    await screen.findByRole("log");
    expect(screen.queryByText("Create the agent 'News'")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Changes" }));
    fireEvent.click(await screen.findByText("Create the agent 'News'"));
    expect(screen.getByText("Done")).toBeInTheDocument();
    expect(screen.queryByText("Now")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Undo:/ }));
    expect(await screen.findByText("Undone")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Undo:/ })).toBeNull();
    expect(posts()[0]?.url).toBe("/api/v1/control/actions/a1/undo");
    fireEvent.click(screen.getByRole("button", { name: "Back to Chat" }));
    expect(await screen.findByRole("log")).toBeInTheDocument();
  });

  it("explains an empty list, and an error with a retry", async () => {
    open();
    await screen.findByRole("log");
    failing = true;
    fireEvent.click(screen.getByRole("button", { name: "Changes" }));
    expect(await screen.findByText("Could not load the proposed changes")).toBeInTheDocument();
    failing = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No changes yet")).toBeInTheDocument();
  });
});

describe("Control in the navigation", () => {
  it("has its own address and a place in the phone's bottom bar", () => {
    expect(parseRoute("/control").page).toBe("control");
    render(
      <AppShell title="x" activeNavId="control">
        <div />
      </AppShell>,
    );
    const bar = screen.getByLabelText("Mobile navigation");
    const labels = within(bar).getAllByRole("link").map((link) => link.textContent);
    expect(labels).toEqual(["Overview", "Agents", "Control", "Console"]);
    fireEvent.click(within(bar).getByRole("button", { name: "More pages" }));
    expect(within(screen.getByRole("dialog")).getByText("Workflows")).toBeInTheDocument();
  });
});
