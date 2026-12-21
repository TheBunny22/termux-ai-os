import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OverviewPage } from "../features/overview/OverviewPage";

describe("OverviewPage health status states", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  function mockFetch(healthImpl: () => Promise<Response>) {
    return vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/api/v1/health")) {
        return healthImpl();
      }
      if (url.includes("/api/v1/system/overview")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              agents_total: 2,
              agents_running: 0,
              agents_error: 0,
              providers_total: 1,
              providers_configured: 1,
              plugins_total: 0,
              plugins_enabled: 0,
              mcp_servers_total: 0,
              mcp_servers_connected: 0,
              tools_total: 0,
              recent_logs: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
  }

  it("renders loading state then success state when backend responds ok", async () => {
    mockFetch(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({
            status: "ok",
            service: "termux-ai-os",
            environment: "test",
            timestamp: "2026-12-21T00:00:00.000Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    render(<OverviewPage />);

    expect(screen.getByText("Checking FastAPI health endpoint…")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("Online")).toBeInTheDocument();
    });
    expect(screen.getByText("termux-ai-os")).toBeInTheDocument();
    expect(screen.getByText("SQLite Registry Summary (Live)")).toBeInTheDocument();
  });

  it("renders empty state when response lacks status payload", async () => {
    mockFetch(() =>
      Promise.resolve(
        new Response(JSON.stringify({}), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    render(<OverviewPage />);

    await waitFor(() => {
      expect(screen.getByText("No health data returned")).toBeInTheDocument();
    });
  });

  it("renders error state and allows retry when backend fails", async () => {
    let calls = 0;
    mockFetch(() => {
      calls += 1;
      if (calls === 1) {
        return Promise.reject(new Error("Network unavailable"));
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            status: "ok",
            service: "termux-ai-os",
            environment: "development",
            timestamp: "2026-12-21T00:00:00.000Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    });

    render(<OverviewPage />);

    await waitFor(() => {
      expect(screen.getByText("Network unavailable")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await waitFor(() => {
      expect(screen.getByText("Online")).toBeInTheDocument();
    });
  });
});
