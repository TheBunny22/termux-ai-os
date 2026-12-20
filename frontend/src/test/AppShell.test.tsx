import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "../components/layout/AppShell";

describe("AppShell navigation, collapse, and theme toggle", () => {
  beforeEach(() => {
    window.localStorage.clear();
    delete document.documentElement.dataset.theme;
  });

  it("toggles between dark and light theme and persists preference", () => {
    render(
      <AppShell title="Overview" activeNavId="overview">
        <div>Content</div>
      </AppShell>,
    );

    const button = screen.getByRole("button", { name: /switch to (light|dark) mode/i });
    const initialTheme = document.documentElement.dataset.theme;
    const expectedNext = initialTheme === "dark" ? "light" : "dark";

    fireEvent.click(button);

    expect(document.documentElement.dataset.theme).toBe(expectedNext);
    expect(window.localStorage.getItem("termux-ai-os-theme")).toBe(expectedNext);
  });

  it("collapses and expands sidebar and triggers navigation callbacks", () => {
    const onNavigate = vi.fn();
    render(
      <AppShell title="Overview" activeNavId="overview" onNavigate={onNavigate}>
        <div>Content</div>
      </AppShell>,
    );

    const collapseBtn = screen.getByRole("button", { name: "Collapse sidebar" });
    fireEvent.click(collapseBtn);
    expect(window.localStorage.getItem("termux-ai-os-sidebar-collapsed")).toBe("true");
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeInTheDocument();

    const sidebar = screen.getByLabelText("Primary navigation");
    fireEvent.click(within(sidebar).getByRole("link", { name: "Agents" }));
    expect(onNavigate).toHaveBeenCalledWith("/agents");
  });
});
