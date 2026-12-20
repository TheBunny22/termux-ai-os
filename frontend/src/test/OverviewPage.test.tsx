import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OverviewPage } from "../features/overview/OverviewPage";

describe("OverviewPage health status states", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders loading state then success state when backend responds ok", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: "ok",
          service: "termux-ai-os",
          environment: "test",
          timestamp: "2026-12-21T00:00:00.000Z",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    render(<OverviewPage />);

    expect(screen.getByText("Checking FastAPI health endpoint…")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("Online")).toBeInTheDocument();
    });

    expect(screen.getByText("termux-ai-os")).toBeInTheDocument();
    expect(screen.getByText("test")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/health",
      expect.objectContaining({ method: "GET" }),
    );
  });

  it("renders empty state when response lacks status payload", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({}), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    render(<OverviewPage />);

    await waitFor(() => {
      expect(screen.getByText("No health data returned")).toBeInTheDocument();
    });
  });

  it("renders error state and allows retry when backend fails", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockRejectedValueOnce(new Error("Network unavailable"))
      .mockResolvedValueOnce(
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

    render(<OverviewPage />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Network unavailable");
    });

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await waitFor(() => {
      expect(screen.getByText("Online")).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
