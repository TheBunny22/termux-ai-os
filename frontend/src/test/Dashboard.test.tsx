import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../components/ui/ToastProvider";
import { AgentFormPage } from "../features/agents/AgentFormPage";
import { AgentsPage } from "../features/agents/AgentsPage";
import { McpPage } from "../features/mcp/McpPage";
import { ProvidersPage } from "../features/providers/ProvidersPage";
import { parseRoute } from "../hooks/useRouter";
import { mockApi } from "../mocks/mockApi";

describe("Phase 2 dashboard routing, validation, and mock workflows", () => {
  beforeEach(async () => {
    await mockApi.resetPreviewData();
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

  it("filters agents and toggles lifecycle state in AgentsPage", async () => {
    const onNavigate = vi.fn();
    render(
      <ToastProvider>
        <AgentsPage onNavigate={onNavigate} />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("Research Assistant")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("tab", { name: "Errors" }));
    expect(screen.getByText("Daily Digest")).toBeInTheDocument();
    expect(screen.queryByText("Research Assistant")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "All" }));
    fireEvent.click(screen.getByRole("button", { name: "Stop Research Assistant" }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Start Research Assistant" })).toBeInTheDocument();
    });
  });

  it("validates AgentFormPage inputs before creating", async () => {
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

  it("enforces write-only key rotation on ProvidersPage", async () => {
    render(
      <ToastProvider>
        <ProvidersPage />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("Primary OpenAI")).toBeInTheDocument();
    });

    const rotateButtons = screen.getAllByRole("button", { name: "Rotate Key" });
    fireEvent.click(rotateButtons[0]!);

    const keyInput = screen.getByLabelText("API Key (write-only)") as HTMLInputElement;
    expect(keyInput.type).toBe("password");
    fireEvent.change(keyInput, { target: { value: "sk-test-secret-9999" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Key" }));

    await waitFor(() => {
      expect(screen.getByText(/Key: ••••9999/)).toBeInTheDocument();
    });
    expect(screen.queryByText(/sk-test-secret-9999/)).not.toBeInTheDocument();
  });

  it("rejects non-allowlisted stdio executables in McpPage", async () => {
    render(
      <ToastProvider>
        <McpPage />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("Local Notes Index")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Add MCP Server" }));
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
