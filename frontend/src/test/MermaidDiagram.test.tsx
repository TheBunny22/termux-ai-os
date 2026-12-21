import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChatMarkdown } from "../features/console/ChatMarkdown";

const mockRender = vi.fn();
const mockInitialize = vi.fn();

vi.mock("mermaid", () => ({
  default: {
    initialize: (...args: unknown[]) => mockInitialize(...args),
    render: (...args: unknown[]) => mockRender(...args),
  },
}));

describe("MermaidDiagram viewer & mobile overflow", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    mockRender.mockReset();
    mockInitialize.mockReset();
  });

  it("keeps unclosed streaming mermaid fences as code blocks until closed", () => {
    const md = "```mermaid\nflowchart TD\n  A[Start] --> B[Next]";
    render(<ChatMarkdown content={md} />);
    expect(screen.getByText(/mermaid · streaming…/)).toBeInTheDocument();
    expect(mockRender).not.toHaveBeenCalled();
  });

  it("renders interactive Mermaid controls, fullscreen, source toggle, and SVG export", async () => {
    const fakeSvg =
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200"><g><text>Flow</text></g></svg>';
    mockRender.mockResolvedValue({ svg: fakeSvg });

    const createObjectURL = vi.fn<(blob: Blob) => string>(() => "blob:fake-svg");
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", { value: createObjectURL, configurable: true });
    Object.defineProperty(URL, "revokeObjectURL", { value: revokeObjectURL, configurable: true });

    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    const md = ["```mermaid", "flowchart LR", "  A[Start] --> B[Done]", "```"].join("\n");
    render(<ChatMarkdown content={md} />);

    await waitFor(() => {
      expect(mockInitialize).toHaveBeenCalledWith(
        expect.objectContaining({ securityLevel: "strict", startOnLoad: false }),
      );
      expect(screen.getByRole("button", { name: "Export SVG" })).not.toBeDisabled();
    });

    // Zoom controls
    const zoomIn = screen.getByRole("button", { name: "Zoom in" });
    const resetBtn = screen.getByRole("button", { name: "Reset zoom" });
    fireEvent.click(resetBtn);
    expect(screen.getByLabelText("Zoom 100 percent")).toBeInTheDocument();
    fireEvent.click(zoomIn);
    expect(screen.getByLabelText("Zoom 125 percent")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Zoom out" }));
    expect(screen.getByLabelText("Zoom 100 percent")).toBeInTheDocument();

    // SVG export creates an image/svg+xml Blob for the complete diagram
    fireEvent.click(screen.getByRole("button", { name: "Export SVG" }));
    expect(createObjectURL).toHaveBeenCalledTimes(1);
    const blobArg = createObjectURL.mock.calls[0]?.[0];
    expect(blobArg).toBeInstanceOf(Blob);
    expect(blobArg?.type).toContain("image/svg+xml");
    expect(clickSpy).toHaveBeenCalledTimes(1);

    // Fullscreen dialog opens and closes on Escape
    fireEvent.click(screen.getByRole("button", { name: "View full screen" }));
    expect(screen.getByRole("dialog", { name: "Full-screen Mermaid diagram viewer" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    // Source toggle displays raw Mermaid syntax
    fireEvent.click(screen.getByRole("button", { name: "Show source" }));
    expect(screen.getByText(/flowchart LR/)).toBeInTheDocument();
  });

  it("shows a safe error fallback and source code for invalid Mermaid syntax", async () => {
    mockRender.mockRejectedValue(new Error("Syntax error in text"));
    const md = ["```mermaid", "invalid >>> syntax", "```"].join("\n");
    render(<ChatMarkdown content={md} />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Syntax error in text");
    });
    expect(screen.getByText(/invalid >>> syntax/)).toBeInTheDocument();
  });

  it("wraps wide tables and long JSON blocks in independent scrollable containers", () => {
    const md = [
      "| Col1 | Col2 | Col3 | Col4 | Col5 | Col6 |",
      "| :--- | :--- | :--- | :--- | :--- | :--- |",
      "| verylongvalueone | verylongvaluetwo | verylongvaluethree | four | five | six |",
      "",
      "```json",
      JSON.stringify({ longKey: "x".repeat(200), nested: { a: 1, b: 2 } }, null, 2),
      "```",
    ].join("\n");
    const { container } = render(<ChatMarkdown content={md} />);
    expect(container.querySelector(".chat-md-table-wrap table")).toBeInTheDocument();
    expect(container.querySelector(".chat-codeblock-pre code")).toBeInTheDocument();
  });
});
