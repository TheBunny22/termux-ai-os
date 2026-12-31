import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "../components/ui/ToastProvider";
import { AgentSkillsSection } from "../features/agents/AgentSkillsSection";
import { SkillsPage } from "../features/skills/SkillsPage";
import { parseRoute } from "../hooks/useRouter";

const HASH = "a".repeat(64);
const poet = {
  id: "poet",
  description: "Writes poems.",
  source: "user",
  content_hash: HASH,
  enabled: false,
  last_error: null,
  created_at: "2026-12-24T00:00:00Z",
  updated_at: "2026-12-24T00:00:00Z",
};

function mockApi(routes: Record<string, (body: unknown) => unknown>) {
  return vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const key = `${init?.method ?? "GET"} ${String(input)}`;
    const handler = routes[key];
    if (!handler) return Promise.reject(new Error(`Unexpected fetch: ${key}`));
    const body: unknown = init?.body ? JSON.parse(String(init.body)) : undefined;
    return Promise.resolve(
      new Response(JSON.stringify(handler(body)), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
  });
}

describe("Skills", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("requires a review before approving and sends the reviewed hash", async () => {
    const approve = vi.fn<(body: unknown) => unknown>(() => ({ ...poet, enabled: true }));
    mockApi({
      "GET /api/v1/skills": () => [poet],
      "GET /api/v1/skills/poet": () => ({
        ...poet,
        instructions: "Always answer in haiku.",
        files: ["SKILL.md"],
      }),
      "POST /api/v1/skills/poet/enable": approve,
    });
    render(
      <ToastProvider>
        <SkillsPage />
      </ToastProvider>,
    );

    expect(await screen.findByText("not approved")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /approve/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Review poet" }));
    expect(await screen.findByText("Always answer in haiku.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Approve & Enable" }));

    expect(await screen.findByText("approved")).toBeInTheDocument();
    expect(approve).toHaveBeenCalledWith({ content_hash: HASH });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("shows empty and error states", async () => {
    const fetchSpy = mockApi({ "GET /api/v1/skills": () => [] });
    const { unmount } = render(
      <ToastProvider>
        <SkillsPage />
      </ToastProvider>,
    );
    expect(await screen.findByText("No skills found")).toBeInTheDocument();
    unmount();

    fetchSpy.mockRejectedValue(new Error("Backend offline"));
    render(
      <ToastProvider>
        <SkillsPage />
      </ToastProvider>,
    );
    expect(await screen.findByText("Backend offline")).toBeInTheDocument();
  });

  it("assigns approved skills to an agent", async () => {
    const save = vi.fn<(body: unknown) => unknown>(() => [{ ...poet, enabled: true }]);
    const onAssigned = vi.fn();
    mockApi({
      "GET /api/v1/skills": () => [
        { ...poet, enabled: true },
        { ...poet, id: "unapproved" },
      ],
      "GET /api/v1/agents/a1/skills": () => [],
      "PUT /api/v1/agents/a1/skills": save,
    });
    render(
      <ToastProvider>
        <AgentSkillsSection agentId="a1" onAssigned={onAssigned} />
      </ToastProvider>,
    );

    const toggle = await screen.findByRole("switch", { name: "poet" });
    expect(screen.queryByRole("switch", { name: "unapproved" })).not.toBeInTheDocument();
    fireEvent.click(toggle);

    await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
    expect(save).toHaveBeenCalledWith({ skill_ids: ["poet"] });
    expect(onAssigned).toHaveBeenCalledOnce();
  });

  it("routes /skills to the Skills page", () => {
    expect(parseRoute("/skills")).toEqual({ page: "skills" });
  });

  it("shows bulk approve with confirmation when more than 5 skills exist", async () => {
    const many = Array.from({ length: 6 }, (_, i) => ({ ...poet, id: `skill-${i}` }));
    const routes: Record<string, (body: unknown) => unknown> = {
      "GET /api/v1/skills": () => many,
    };
    const enableSpy = vi.fn<(body: unknown) => unknown>();
    for (const s of many) {
      routes[`POST /api/v1/skills/${s.id}/enable`] = (body) => {
        enableSpy(body);
        return { ...s, enabled: true };
      };
    }
    mockApi(routes);
    render(
      <ToastProvider>
        <SkillsPage />
      </ToastProvider>,
    );

    fireEvent.click(await screen.findByRole("button", { name: "Approve All Pending (6)" }));
    expect(enableSpy).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Approve All" }));

    await waitFor(() => expect(enableSpy).toHaveBeenCalledTimes(6));
    expect(enableSpy).toHaveBeenCalledWith({ content_hash: HASH });
  });
});
