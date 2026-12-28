import { describe, expect, it } from "vitest";
import type { WorkforceAgentSnapshot } from "../api/modules/agentCore";
import { ACTIVITY_META, DEPARTMENTS, STATIONS, type DepartmentId, type Handoff, type OfficeActivity, type OfficeAgentView, type StationId } from "../features/overview/office/officeModel";
import { can3D, readDetail, saveDetail } from "../features/overview/office/officeSettings";
import { behaviourOf, displayName, lookOf } from "../features/overview/office/scene/behaviour";
import { findRoute, planOffice, type OfficePlan } from "../features/overview/office/scene/layout";

const ALL = Object.keys(DEPARTMENTS) as DepartmentId[];
const STATION_IDS = Object.keys(STATIONS) as StationId[];
const team = (n: number) => Array.from({ length: n }, (_, i) => ({ id: `a${i}`, department: ALL[i % ALL.length]! }));
const plan = (n = 6, providers = 3, narrow = false): OfficePlan =>
  planOffice({ agents: team(n), stations: STATION_IDS, providers: Array.from({ length: providers }, (_, i) => `p${i}`), narrow });

function view(id: string, department: DepartmentId, activity: OfficeActivity = "idle"): OfficeAgentView {
  return {
    agent: { agent_id: id, slug: `slug-${id}`, name: `Agent ${id}` } as WorkforceAgentSnapshot,
    department, activity, tool: null, model: "m", runId: null, tokens: null, usesProvider: false,
  };
}

describe("3D office floor plan", () => {
  it.each([[1, 1, false], [6, 3, false], [6, 3, true], [23, 9, false], [40, 12, true]])(
    "gives %i agents and %i providers their own place (narrow: %s)",
    (n, providers, narrow) => {
      const p = plan(n, providers, narrow);
      expect(p.seats.size).toBe(n);
      expect(p.racks).toHaveLength(providers);
      expect(p.kiosks.map((k) => k.id)).toEqual(STATION_IDS);
      const seats = [...p.seats.values()];
      seats.forEach((a, i) => seats.slice(i + 1).forEach((b) => expect(Math.hypot(a.x - b.x, a.z - b.z)).toBeGreaterThan(2)));
      for (const z of p.zones) {
        expect(Math.abs(z.x) + z.w / 2).toBeLessThanOrEqual(p.width / 2);
        expect(Math.abs(z.z) + z.d / 2).toBeLessThanOrEqual(p.depth / 2 + 1e-6);
        for (const o of p.zones) {
          if (o === z) continue;
          expect(Math.abs(z.x - o.x) >= (z.w + o.w) / 2 || Math.abs(z.z - o.z) >= (z.d + o.d) / 2).toBe(true);
        }
      }
    },
  );

  it("builds no department, kiosk or rack for something that does not exist", () => {
    const p = planOffice({ agents: [{ id: "x", department: "research" }], stations: [], providers: [] });
    expect(p.zones.map((z) => z.id).sort()).toEqual(["approval", "infrastructure", "meeting", "research"]);
    expect(p.kiosks).toEqual([]);
    expect(p.racks).toEqual([]);
  });

  it.each([false, true])("lets everybody walk to the approval desk and to each other (narrow: %s)", (narrow) => {
    const p = plan(9, 3, narrow);
    const inside = (x: number, z: number) => p.blocked.some((b) => Math.abs(x - b.x) < b.hw && Math.abs(z - b.z) < b.hd);
    for (const from of p.seats.values()) {
      for (const goal of [p.approval.slots[0]!, ...[...p.seats.values()].map((s) => s.visit)]) {
        const route = findRoute(p, from.aside, goal);
        expect(route.at(-1)).toMatchObject({ x: goal.x, z: goal.z });
        for (let i = 1; i < route.length; i++) {
          const [a, b] = [route[i - 1]!, route[i]!];
          for (let k = 0.1; k < 1; k += 0.1) expect(inside(a.x + (b.x - a.x) * k, a.z + (b.z - a.z) * k)).toBe(false);
        }
      }
    }
  });
});

describe("3D office staff", () => {
  const p = plan(7);
  const lead = view("a0", ALL[0]!);

  it("has a pose for every activity and shows work only while there is work", () => {
    for (const activity of Object.keys(ACTIVITY_META) as OfficeActivity[]) {
      expect(behaviourOf({ ...lead, activity }, [], [], p)?.clip).toBeTruthy();
    }
    for (const activity of ["idle", "queued", "cancelled", "completed"] as const) {
      expect(behaviourOf({ ...lead, activity }, [], [], p)).toMatchObject({ clip: "sit_idle", place: "desk" });
    }
  });

  it("lines up everybody who waits for an approval", () => {
    const waiting = [view("a0", "orchestration", "approval"), view("a1", "research", "approval")];
    const [a, b] = waiting.map((v) => behaviourOf(v, waiting, [], p)!);
    expect(a!.clip).toBe("wait");
    expect(a!.spot).not.toEqual(b!.spot);
  });

  it("walks to a colleague only for a hand-off that is really open", () => {
    const boss = view("a0", "orchestration", "delegating");
    const mate = view("a1", "research");
    const task: Handoff = { id: "h", leadRunId: "r", fromAgentId: "a0", toSlug: "slug-a1", status: "active" };
    expect(behaviourOf(boss, [boss, mate], [task], p)).toMatchObject({ clip: "handoff", spot: p.seats.get("a1")!.visit });
    expect(behaviourOf(boss, [boss, mate], [{ ...task, status: "completed" }], p)?.place).toBe("desk");
    expect(behaviourOf(boss, [boss, mate], [{ ...task, toSlug: "nobody" }], p)?.place).toBe("desk");
  });

  it("keeps the look of an agent and always finds every colour", () => {
    for (let i = 0; i < 60; i++) {
      const v = view(`agent-${i}`, ALL[i % ALL.length]!);
      const look = lookOf(v, i);
      expect(lookOf(v, i)).toEqual(look);
      expect(Object.values(look.colors).every((c) => /^#[0-9a-f]{6}$/.test(c))).toBe(true);
    }
  });

  it("turns technical names into readable ones", () => {
    expect(displayName("qh-engineering-lead")).toBe("Engineering Lead");
    expect(displayName("qa-bot")).toBe("Bot");
    expect(displayName("My Agent")).toBe("My Agent");
    expect(displayName("solo")).toBe("solo");
  });
});

describe("3D office settings", () => {
  it("falls back to the simple office without 3D graphics and remembers the quality", () => {
    expect(can3D()).toBe(false);
    window.localStorage.clear();
    expect(readDetail()).toBe("balanced");
    saveDetail("low");
    expect(readDetail()).toBe("low");
    window.localStorage.setItem("office-detail", "nonsense");
    expect(readDetail()).toBe("balanced");
  });
});
