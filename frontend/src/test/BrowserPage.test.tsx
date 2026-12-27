import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BrowserPage } from "../features/browser/BrowserPage";

describe("BrowserPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("supports search, opening a page, and creating a new tab", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url === "/api/v1/browser/search") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              results: [{ title: "Example Site", url: "https://example.com", snippet: "Demo" }],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url === "/api/v1/browser/fetch") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              url: "https://example.com",
              title: "Example Domain",
              content: "Plain safe page text",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected fetch: ${url}`));
    });

    render(<BrowserPage />);
    expect(screen.getByText("Start browsing or searching")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("URL or search query"), {
      target: { value: "example query" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Go" }));

    const resultLink = await screen.findByRole("button", { name: "Example Site" });
    fireEvent.click(resultLink);

    expect(await screen.findByText("Plain safe page text")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "New tab" }));
    await waitFor(() =>
      expect(screen.getByText("Start browsing or searching")).toBeInTheDocument(),
    );
  });
});
