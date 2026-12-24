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
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input instanceof Request ? input.url : input);
    const method = init?.method ?? "GET";
    const body = init?.body ? (JSON.parse(String(init.body)) as unknown) : null;
    calls.push({ method, url, body });
    if (failing) return answer({ error: { code: "X", message: "Server is busy." } }, 503);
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
    expect(screen.getByText("Reading only")).toBeInTheDocument();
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
