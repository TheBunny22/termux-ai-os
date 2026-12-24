import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../components/ui/ToastProvider";
import { AgentFormPage } from "../features/agents/AgentFormPage";
import { ProvidersPage } from "../features/providers/ProvidersPage";

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const baseProviders = [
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
    secret_updated_at: "2026-12-21T00:00:00Z",
    last_test_status: "ok",
    last_test_at: "2026-12-21T00:00:00Z",
    last_test_error: null,
    created_at: "2026-12-21T00:00:00Z",
    updated_at: "2026-12-21T00:00:00Z",
  },
  {
    id: "p-oc",
    name: "Local OpenCode",
    provider_type: "opencode",
    base_url: "http://127.0.0.1:4096",
    default_model: "anthropic/claude-sonnet",
    enabled: false,
    options: { auth_mode: "basic", username: "opencode", allow_loopback_http: true },
    has_secret: false,
    masked_hint: null,
    secret_updated_at: null,
    last_test_status: "untested",
    last_test_at: null,
    last_test_error: null,
    created_at: "2026-12-21T00:00:00Z",
    updated_at: "2026-12-21T00:00:00Z",
  },
];

describe("ProvidersPage OpenCode & Custom management", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("filters by tab, toggles enable/disable, and calls verify_inference", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.endsWith("/api/v1/providers") && (!init?.method || init.method === "GET")) {
        return Promise.resolve(jsonResponse(baseProviders));
      }
      if (url.endsWith("/api/v1/providers/p-oc") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body || "{}")) as { enabled?: boolean };
        return Promise.resolve(
          jsonResponse({ ...baseProviders[1], enabled: body.enabled ?? true }),
        );
      }
      if (url.endsWith("/api/v1/providers/p-gem/test") && init?.method === "POST") {
        const body = JSON.parse(String(init.body || "{}")) as { verify_inference?: boolean };
        return Promise.resolve(
          jsonResponse({
            provider_id: "p-gem",
            status: "ok",
            latency_ms: 120,
            message: body.verify_inference
              ? "Connection & inference verified on 'gemini-3.5-flash-lite'."
              : "Connection verified.",
            model_count: 1,
            inference_verified: Boolean(body.verify_inference),
          }),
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
      expect(screen.getByText("Gemini")).toBeInTheDocument();
      expect(screen.getByText("Local OpenCode")).toBeInTheDocument();
    });

    fireEvent.click(screen.getAllByRole("button", { name: "Verify Inference" })[0]!);
    await waitFor(() => {
      const testCall = fetchSpy.mock.calls.find(
        ([u, i]) => String(u).endsWith("/api/v1/providers/p-gem/test") && i?.method === "POST",
      );
      expect(testCall).toBeTruthy();
      expect(JSON.parse(String(testCall?.[1]?.body))).toMatchObject({ verify_inference: true });
    });

    // Switch to OpenCode tab and enable it
    fireEvent.click(screen.getByRole("tab", { name: "OpenCode" }));
    expect(screen.queryByText("Gemini")).not.toBeInTheDocument();
    expect(screen.getByText("Local OpenCode")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Enable" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Disable" })).toBeInTheDocument();
    });

    // Custom tab shows empty state
    fireEvent.click(screen.getByRole("tab", { name: "Custom" }));
    expect(screen.getByText("No custom providers yet")).toBeInTheDocument();
  });

  it("creates a custom provider with a manual model and loopback opt-in", async () => {
    let createdPayload: Record<string, unknown> | null = null;
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.endsWith("/api/v1/providers") && (!init?.method || init.method === "GET")) {
        return Promise.resolve(jsonResponse([]));
      }
      if (url.endsWith("/api/v1/providers") && init?.method === "POST") {
        createdPayload = JSON.parse(String(init.body || "{}")) as Record<string, unknown>;
        return Promise.resolve(
          jsonResponse(
            {
              id: "p-custom-1",
              name: createdPayload.name,
              provider_type: "custom",
              base_url: createdPayload.base_url,
              default_model: createdPayload.default_model,
              enabled: true,
              options: createdPayload.options,
              has_secret: false,
              masked_hint: null,
              secret_updated_at: null,
              last_test_status: "untested",
              last_test_at: null,
              last_test_error: null,
              created_at: "2026-12-21T00:00:00Z",
              updated_at: "2026-12-21T00:00:00Z",
            },
            201,
          ),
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
      expect(screen.getByText("No providers configured")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("tab", { name: "All" }));
    fireEvent.click(screen.getAllByRole("button", { name: "Add Provider" })[0]!);

    fireEvent.change(screen.getByLabelText(/Display Name/i), {
      target: { value: "My Ollama" },
    });
    fireEvent.change(screen.getByLabelText(/Adapter Type/i), {
      target: { value: "nvidia" },
    });
    expect(screen.getByLabelText(/Base URL/i)).toHaveValue("https://integrate.api.nvidia.com/v1");
    fireEvent.change(screen.getByLabelText(/Adapter Type/i), {
      target: { value: "custom" },
    });
    fireEvent.change(screen.getByLabelText(/Base URL/i), {
      target: { value: "http://127.0.0.1:11434/v1" },
    });
    fireEvent.click(screen.getByRole("switch", { name: /Allow loopback http/i }));
    fireEvent.change(screen.getByPlaceholderText("Model ID"), {
      target: { value: "llama3.2:3b" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    const addBtns = screen.getAllByRole("button", { name: "Add Provider" });
    fireEvent.click(addBtns[addBtns.length - 1]!);

    await waitFor(() => {
      expect(screen.getByText("My Ollama")).toBeInTheDocument();
    });
    expect(createdPayload).toMatchObject({
      name: "My Ollama",
      provider_type: "custom",
      base_url: "http://127.0.0.1:11434/v1",
      default_model: "llama3.2:3b",
      options: {
        protocol: "openai_compatible",
        allow_loopback_http: true,
        manual_models: [{ id: "llama3.2:3b", name: "llama3.2:3b" }],
      },
    });
  });

  it("labels disabled providers in AgentFormPage selector", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/providers")) {
        return Promise.resolve(jsonResponse(baseProviders));
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(
      <ToastProvider>
        <AgentFormPage onNavigate={vi.fn()} />
      </ToastProvider>,
    );

    await waitFor(() => {
      expect(screen.getByRole("option", { name: /Local OpenCode.*disabled/i })).toBeInTheDocument();
    });
  });
});
