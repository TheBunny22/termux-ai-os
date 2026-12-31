/** Floor plan of the 3D office. It follows from the agents, tools and providers that exist. */
import { DEPARTMENTS, type DepartmentId, type StationId } from "../officeModel";

export interface Spot {
  x: number;
  z: number;
  /** Turn around the vertical axis. At 0 a person looks towards +z. */
  rot: number;
}

export interface Placement extends Spot {
  asset: string;
  y?: number;
  scale?: number;
  accent?: string;
}

export interface Seat extends Spot {
  department: DepartmentId;
  /** Free floor next to the chair, where walks begin and end. */
  aside: Spot;
  /** Where a visiting colleague stands. */
  visit: Spot;
  wide: boolean;
}

export interface Zone extends Spot {
  id: string;
  name: string;
  color: string;
  /** Size along world x and z. */
  w: number;
  d: number;
}

/** A box on the floor: centre and half sizes. */
export interface Solid {
  x: number;
  z: number;
  hw: number;
  hd: number;
  /** Too high to look over. */
  tall?: boolean;
  /** The meeting room as a whole. Staff walk around it; a visitor can go in. */
  room?: boolean;
}

export const DOOR_WIDTH = 2;

export interface OfficePlan {
  width: number;
  depth: number;
  zones: Zone[];
  seats: Map<string, Seat>;
  placements: Placement[];
  kiosks: Array<Spot & { id: StationId }>;
  racks: Array<Spot & { id: string }>;
  approval: Spot & { slots: Spot[] };
  board: Spot & { y: number };
  meeting: Zone;
  /** Floor that nobody walks on. */
  blocked: Solid[];
  /** Middle of the front door. */
  door: { x: number; z: number };
}

export interface PlanInput {
  agents: ReadonlyArray<{ id: string; department: DepartmentId }>;
  stations: readonly StationId[];
  providers: readonly string[];
  /** Two columns instead of three, for upright phones. */
  narrow?: boolean;
}

const CELL_W = 2.75;
const CELL_D = 2.5;
const GAP = 1.35;
const EDGE = 0.9;

/** Half sizes (width, depth) of furniture that people walk around. */
const FOOTPRINT: Record<string, [number, number]> = {
  shelf: [0.65, 0.2], shelf_low: [0.75, 0.2], archive: [0.48, 0.24], whiteboard: [0.88, 0.28],
  sticky_board: [0.78, 0.25], plant_big: [0.3, 0.3], plant_tall: [0.26, 0.26], plant_snake: [0.2, 0.2],
  rack: [0.36, 0.43], kiosk: [0.42, 0.28], printer: [0.28, 0.26], coffee_bar: [0.88, 0.34],
  sofa: [1, 0.45], armchair: [0.5, 0.45], table_low: [0.42, 0.42], floor_lamp: [0.16, 0.16],
  display_stand: [1.2, 0.3], partition: [0.8, 0.12], table_meeting: [1.25, 0.62],
};

const TALL = new Set(["shelf", "archive", "rack", "display_stand", "whiteboard", "sticky_board", "plant_tall", "plant_big"]);

interface ZoneKind {
  /** Which way the staff look. */
  rot: number;
  /** Tall furniture stands behind the staff or in front of them, away from the camera. */
  decorBehind: boolean;
}

const KIND: Record<DepartmentId, ZoneKind> = {
  orchestration: { rot: 0, decorBehind: true },
  research: { rot: Math.PI / 2, decorBehind: true },
  business: { rot: Math.PI / 2, decorBehind: true },
  general: { rot: Math.PI / 2, decorBehind: true },
  engineering: { rot: -Math.PI / 2, decorBehind: false },
  architecture: { rot: -Math.PI / 2, decorBehind: false },
  quality: { rot: Math.PI, decorBehind: false },
};

const DECOR: Record<DepartmentId, readonly string[]> = {
  orchestration: ["plant_tall", "plant_tall"],
  research: ["shelf", "shelf", "plant_snake"],
  business: ["shelf_low", "plant_big", "archive"],
  general: ["shelf_low", "plant_big"],
  engineering: ["whiteboard", "plant_snake", "shelf_low"],
  architecture: ["sticky_board", "plant_big", "whiteboard"],
  quality: ["shelf_low", "plant_snake", "archive"],
};

/** Turn a point of a zone's own space into office space. */
export function turned(origin: Spot, x: number, z: number, rot = 0): Spot {
  const c = Math.cos(origin.rot);
  const s = Math.sin(origin.rot);
  return { x: origin.x + x * c + z * s, z: origin.z - x * s + z * c, rot: origin.rot + rot };
}

interface Block {
  w: number;
  d: number;
  build: (x: number, z: number, w: number) => void;
}

export function planOffice(input: PlanInput): OfficePlan {
  const zones: Zone[] = [];
  const seats = new Map<string, Seat>();
  const placements: Placement[] = [];
  const kiosks: OfficePlan["kiosks"] = [];
  const racks: OfficePlan["racks"] = [];
  const blocked: OfficePlan["blocked"] = [];
  let approval: OfficePlan["approval"] = { x: 0, z: 0, rot: 0, slots: [] };
  let board: OfficePlan["board"] = { x: 0, y: 0, z: 0, rot: 0 };
  let meeting: Zone = { id: "meeting", name: "Meeting Room", color: "#5f7f8f", x: 0, z: 0, rot: 0, w: 0, d: 0 };

  const block = (spot: Spot, hw: number, hd: number, tall = false) => {
    const swap = Math.abs(Math.sin(spot.rot)) > 0.7;
    blocked.push({ x: spot.x, z: spot.z, hw: swap ? hd : hw, hd: swap ? hw : hd, tall });
  };
  const put = (asset: string, spot: Spot, more: Partial<Placement> = {}) => {
    placements.push({ asset, ...spot, ...more });
    const foot = FOOTPRINT[asset];
    if (foot) block(spot, foot[0], foot[1], TALL.has(asset));
  };

  const department = (id: DepartmentId): Block | null => {
    const staff = input.agents.filter((a) => a.department === id);
    if (staff.length === 0) return null;
    const { rot, decorBehind } = KIND[id];
    const color = DEPARTMENTS[id].color;
    const lead = id === "orchestration";
    const cols = Math.min(staff.length, lead ? 2 : staff.length > 4 ? 3 : 2);
    const rows = Math.ceil(staff.length / cols);
    const long = Math.max(cols * CELL_W + 0.9, lead ? 5.6 : 4.1);
    const deep = rows * CELL_D + 1.7;
    const sideways = Math.abs(Math.sin(rot)) > 0.7;
    return {
      w: sideways ? deep : long,
      d: sideways ? long : deep,
      build: (x, z, w) => {
        const d = sideways ? long : deep;
        zones.push({ id, name: DEPARTMENTS[id].name, color, x, z, rot: 0, w, d });
        const origin: Spot = { x, z, rot };
        const depth = sideways ? w : d;
        const length = sideways ? d : w;
        staff.forEach((agent, i) => {
          const row = Math.floor(i / cols);
          const inRow = Math.min(cols, staff.length - row * cols);
          const lx = ((i % cols) - (inRow - 1) / 2) * CELL_W;
          const lz = -depth / 2 + (decorBehind ? 1.5 : 0.75) + row * CELL_D;
          const seat = turned(origin, lx, lz);
          const wide = lead || id === "architecture";
          seats.set(agent.id, {
            ...seat, department: id, wide,
            aside: turned(origin, lx + 1.2, lz),
            visit: turned(origin, lx + 1.3, lz + 0.35, -Math.PI / 2),
          });
          workstation(id, seat, i, wide, color);
          const desk = turned(origin, lx, lz + 0.72);
          block(desk, wide ? 1.05 : 0.88, 0.42);
          block(seat, 0.3, 0.3);
        });
        const edge = decorBehind ? -depth / 2 + 0.32 : depth / 2 - 0.42;
        const items = lead ? DECOR[id] : DECOR[id].slice(0, length > 5 ? 3 : 2);
        items.forEach((asset, i) => {
          const at = items.length === 1 ? 0 : (i / (items.length - 1) - 0.5) * (length - 1.6);
          put(asset, turned(origin, at, edge, decorBehind ? 0 : Math.PI), { accent: color });
        });
        if (lead) {
          const stand = turned(origin, 0, -depth / 2 + 0.3);
          put("display_stand", stand);
          board = { ...stand, y: 1.72 };
          placements.push({ asset: "wall_display", ...stand, y: 1.72 });
        }
      },
    };
  };

  const workstation = (id: DepartmentId, seat: Spot, n: number, wide: boolean, accent: string) => {
    const on = (asset: string, x: number, z: number, y = 0.743, rot = 0) =>
      placements.push({ asset, ...turned(seat, x, z, rot), y, accent });
    on(wide ? "desk_wide" : "desk", 0, 0, 0);
    on("chair", 0, 0, 0);
    if (wide) on("monitor_wide", 0, 0.92, 0.743, Math.PI);
    else {
      on("monitor", -0.32, 0.9, 0.743, Math.PI + 0.16);
      on("monitor", 0.32, 0.9, 0.743, Math.PI - 0.16);
    }
    on("mat", 0.03, 0.5, 0.743);
    on("keyboard", 0, 0.47, 0.747, Math.PI);
    on("mouse", -0.31, 0.47, 0.747, Math.PI);
    on("mug", 0.56, 0.52, 0.743, n);
    const extra: Record<DepartmentId, Array<[string, number, number, number?]>> = {
      orchestration: [["laptop", 0.72, 0.62, Math.PI - 0.5], ["notebook", -0.72, 0.5], ["plant_small", -0.88, 0.95]],
      research: [["books", 0.7, 0.86], ["papers", -0.62, 0.5, 0.3], ["desk_lamp", -0.72, 0.9]],
      business: [["papers", 0.66, 0.78, 0.2], ["notebook", -0.62, 0.52], ["plant_small", 0.74, 0.96]],
      general: [["notebook", -0.62, 0.52], ["plant_small", 0.7, 0.92]],
      engineering: [["desk_lamp", -0.72, 0.92], ["plant_small", 0.74, 0.94], ["notebook", 0.66, 0.74]],
      architecture: [["papers", 0.74, 0.7, 0.2], ["papers", -0.72, 0.62, -0.5], ["desk_lamp", -0.9, 0.95], ["books", 0.9, 0.98]],
      quality: [["laptop", 0.66, 0.66, Math.PI - 0.4], ["papers", -0.62, 0.52, -0.2], ["inbox", -0.68, 0.92]],
    };
    for (const [asset, x, z, rot] of extra[id]) on(asset, x, z, 0.743, rot ?? 0);
    if (id === "engineering" || id === "quality") on("tower", 0.62, 0.74, 0, Math.PI);
    else on("drawers", 0.56, 0.68, 0, Math.PI);
  };

  const infrastructure = (): Block => {
    const perRow = 4;
    const kioskRows = Math.ceil(input.stations.length / perRow);
    const rackRows = Math.max(1, Math.ceil(input.providers.length / 5));
    const w = 5.4;
    const d = 1.2 + rackRows * 1.5 + kioskRows * 1.75;
    return {
      w,
      d,
      build: (x, z, width) => {
        zones.push({ id: "infrastructure", name: "Tools & Models", color: "#2e8f86", x, z, rot: 0, w: width, d });
        const top = z - d / 2;
        input.providers.forEach((id, i) => {
          const row = Math.floor(i / 5);
          const inRow = Math.min(5, input.providers.length - row * 5);
          const spot = { x: x + ((i % 5) - (inRow - 1) / 2) * 1.02, z: top + 0.65 + row * 1.5, rot: 0 };
          racks.push({ id, ...spot });
          put("rack", spot);
        });
        input.stations.forEach((id, i) => {
          const row = Math.floor(i / perRow);
          const inRow = Math.min(perRow, input.stations.length - row * perRow);
          const spot = {
            x: x + ((i % perRow) - (inRow - 1) / 2) * 1.24,
            z: top + 0.6 + rackRows * 1.5 + 0.75 + row * 1.75,
            rot: 0,
          };
          kiosks.push({ id, ...spot });
          put("kiosk", spot);
        });
      },
    };
  };

  const meetingRoom = (): Block => ({
    w: 4.8,
    d: 3.9,
    build: (x, z) => {
      meeting = { ...meeting, x, z, w: 4.8, d: 3.9 };
      zones.push(meeting);
      const mid = { x, z, rot: 0 };
      put("table_meeting", mid);
      for (const [cx, cz, rot] of [[-0.6, -1.05, 0], [0.6, -1.05, 0], [-0.6, 1.05, Math.PI], [0.6, 1.05, Math.PI], [-1.7, 0, Math.PI / 2], [1.7, 0, -Math.PI / 2]] as const) {
        placements.push({ asset: "chair_meeting", ...turned(mid, cx, cz, rot) });
      }
      placements.push({ asset: "pendant", ...mid, y: 1.75, accent: "#d98a00" });
      placements.push({ asset: "papers", ...turned(mid, -0.55, 0.3), y: 0.765 }, { asset: "mug", ...turned(mid, 0.5, -0.25), y: 0.765, accent: "#d98a00" });
      blocked.push({ x, z, hw: 2.4, hd: 1.95, room: true });
    },
  });

  const approvals = (): Block => ({
    w: 6.4,
    d: 4.4,
    build: (x, z, w) => {
      zones.push({ id: "approval", name: "Approvals", color: "#c98a1b", x, z, rot: 0, w, d: 4.4 });
      const desk = { x, z: z + 1.25, rot: 0 };
      approval = {
        ...desk,
        slots: [0, -0.62, 0.62, -1.3, 1.3, -2.1, 2.1].map((sx, i) => ({
          x: x + sx, z: desk.z - 0.72 - (i > 2 ? 0.45 : 0) - (i > 4 ? 0.3 : 0), rot: 0,
        })),
      };
      placements.push({ asset: "counter", ...desk });
      placements.push({ asset: "inbox", x: x - 0.55, z: desk.z - 0.02, rot: 0.3, y: 1.075 });
      for (const k of [-0.9, -0.45, 0, 0.45, 0.9]) blocked.push({ x: x + k * 1.45, z: desk.z - (1 - Math.cos(k)) * 1.5, hw: 0.36, hd: 0.22 });
      const side = w / 2 - 0.75;
      put("sofa", { x: x - side + 0.25, z: z - 0.5, rot: Math.PI / 2 }, { accent: "#c98a1b" });
      put("table_low", { x: x - side + 1.45, z: z - 0.75, rot: 0 });
      put("plant_big", { x: x - side, z: z + 1.3, rot: 0 });
      put("armchair", { x: x + side, z: z - 0.2, rot: -Math.PI / 2 }, { accent: "#c98a1b" });
      put("floor_lamp", { x: x + side + 0.2, z: z - 1.2, rot: 0 });
      put("plant_tall", { x: x + side, z: z + 1.3, rot: 0 });
    },
  });

  const kitchen = (): Block => ({
    w: 4.4,
    d: 1.7,
    build: (x, z) => {
      put("coffee_bar", { x: x - 0.8, z: z - 0.3, rot: 0 });
      put("printer", { x: x + 0.75, z: z - 0.35, rot: 0 });
      put("plant_snake", { x: x + 1.55, z: z - 0.35, rot: 0 });
    },
  });

  const columns: Block[][] = (input.narrow
    ? [
        [meetingRoom(), department("research"), department("quality"), department("business"), department("general"), kitchen()],
        [infrastructure(), department("engineering"), department("orchestration"), department("architecture"), approvals()],
      ]
    : [
        [meetingRoom(), department("research"), department("business"), department("general"), kitchen()],
        [department("quality"), department("orchestration"), approvals()],
        [infrastructure(), department("engineering"), department("architecture")],
      ]
  ).map((c) => c.filter((b): b is Block => b !== null));

  const widths = columns.map((c) => Math.max(...c.map((b) => b.w)));
  const heights = columns.map((c) => c.reduce((sum, b) => sum + b.d, 0) + (c.length - 1) * GAP);
  const width = widths.reduce((a, b) => a + b, 0) + (widths.length - 1) * GAP + 2 * EDGE;
  const depth = Math.max(...heights) + 2 * EDGE;

  let left = -width / 2 + EDGE;
  columns.forEach((column, c) => {
    const w = widths[c]!;
    // Spread a short column over the full depth instead of leaving one large hole.
    const spare = (depth - 2 * EDGE - heights[c]!) / Math.max(1, column.length - 1);
    let top = -depth / 2 + EDGE;
    for (const b of column) {
      b.build(left + w / 2, top + b.d / 2, w);
      top += b.d + GAP + spare;
    }
    left += w + GAP;
  });

  // The first aisle between two columns leads straight in.
  const door = { x: -width / 2 + EDGE + widths[0]! + GAP / 2, z: depth / 2 };

  return { door, width, depth, zones, seats, placements, kiosks, racks, approval, board, meeting, blocked };
}

/* ── Walking ─────────────────────────────────────────────────────────────── */

const STEP = 0.3;
const BODY = 0.2;

export type Route = Array<{ x: number; z: number }>;

/** Shortest walk around the furniture. Without a free way it is the straight line. */
export function findRoute(plan: OfficePlan, from: { x: number; z: number }, to: { x: number; z: number }): Route {
  const cols = Math.ceil(plan.width / STEP);
  const rows = Math.ceil(plan.depth / STEP);
  const px = (c: number) => -plan.width / 2 + (c + 0.5) * STEP;
  const pz = (r: number) => -plan.depth / 2 + (r + 0.5) * STEP;
  const free = (x: number, z: number) =>
    !plan.blocked.some((b) => Math.abs(x - b.x) < b.hw + BODY && Math.abs(z - b.z) < b.hd + BODY);
  const cell = (p: { x: number; z: number }) => {
    const c = Math.max(0, Math.min(cols - 1, Math.floor((p.x + plan.width / 2) / STEP)));
    const r = Math.max(0, Math.min(rows - 1, Math.floor((p.z + plan.depth / 2) / STEP)));
    return r * cols + c;
  };
  const start = cell(from);
  const goal = cell(to);
  const cost = new Map<number, number>([[start, 0]]);
  const back = new Map<number, number>();
  const open = new Map<number, number>([[start, 0]]);
  const away = (i: number) => Math.hypot((i % cols) - (goal % cols), Math.floor(i / cols) - Math.floor(goal / cols));
  while (open.size > 0) {
    let at = -1;
    let best = Infinity;
    for (const [i, f] of open) if (f < best) [at, best] = [i, f];
    if (at === goal) break;
    open.delete(at);
    const c = at % cols;
    const r = Math.floor(at / cols);
    for (let dr = -1; dr <= 1; dr++) {
      for (let dc = -1; dc <= 1; dc++) {
        const nc = c + dc;
        const nr = r + dr;
        if ((!dc && !dr) || nc < 0 || nr < 0 || nc >= cols || nr >= rows) continue;
        const next = nr * cols + nc;
        if (next !== goal && !free(px(nc), pz(nr))) continue;
        if (dc && dr && (!free(px(nc), pz(r)) || !free(px(c), pz(nr)))) continue;
        const total = cost.get(at)! + Math.hypot(dc, dr);
        if (total >= (cost.get(next) ?? Infinity)) continue;
        cost.set(next, total);
        back.set(next, at);
        open.set(next, total + away(next));
      }
    }
  }
  if (!cost.has(goal)) return [{ ...from }, { ...to }];
  const cells: Route = [];
  for (let i = goal; i !== start; i = back.get(i)!) cells.unshift({ x: px(i % cols), z: pz(Math.floor(i / cols)) });
  const points: Route = [{ x: from.x, z: from.z }, ...cells.slice(0, -1), { x: to.x, z: to.z }];

  const clear = (a: { x: number; z: number }, b: { x: number; z: number }) => {
    const n = Math.ceil(Math.hypot(b.x - a.x, b.z - a.z) / 0.12);
    for (let i = 1; i < n; i++) if (!free(a.x + ((b.x - a.x) * i) / n, a.z + ((b.z - a.z) * i) / n)) return false;
    return true;
  };
  const route: Route = [points[0]!];
  let i = 0;
  while (i < points.length - 1) {
    let j = points.length - 1;
    while (j > i + 1 && !clear(points[i]!, points[j]!)) j--;
    route.push(points[j]!);
    i = j;
  }
  return route;
}

/* ── Walking by hand ─────────────────────────────────────────────────────── */

/** Everything a visitor bumps into, the outer walls and the glass of the meeting room included. */
export function solidsOf(plan: OfficePlan): Solid[] {
  const { width, depth, door, meeting } = plan;
  const w = width / 2 + 0.08;
  const d = depth / 2 + 0.08;
  const left = door.x - DOOR_WIDTH / 2;
  const right = door.x + DOOR_WIDTH / 2;
  const thin = 0.1;
  const gap = 1.1;
  const { x, z, w: mw, d: md } = meeting;
  return [
    ...plan.blocked.filter((b) => !b.room),
    { x: 0, z: -d, hw: w, hd: thin, tall: true },
    { x: -w, z: 0, hw: thin, hd: d, tall: true },
    { x: w, z: 0, hw: thin, hd: d, tall: true },
    { x: (left - w) / 2, z: d, hw: (left + w) / 2, hd: thin, tall: true },
    { x: (right + w) / 2, z: d, hw: (w - right) / 2, hd: thin, tall: true },
    { x, z: z - md / 2, hw: mw / 2, hd: 0.04 },
    { x, z: z + md / 2, hw: mw / 2, hd: 0.04 },
    { x: x - mw / 2, z, hw: 0.04, hd: md / 2 },
    { x: x + mw / 2, z: z - gap / 2, hw: 0.04, hd: (md - gap) / 2 },
  ];
}

/** How far the grounds reach beyond the building. */
export const GROUNDS = 15;

/** Move a round body out of everything it overlaps, so that it slides along walls and desks. */
export function pushOut(solids: readonly Solid[], x: number, z: number, radius: number): { x: number; z: number } {
  for (let round = 0; round < 3; round++) {
    let moved = false;
    for (const s of solids) {
      const dx = x - s.x;
      const dz = z - s.z;
      const nx = Math.max(-s.hw, Math.min(s.hw, dx));
      const nz = Math.max(-s.hd, Math.min(s.hd, dz));
      const far = Math.hypot(dx - nx, dz - nz);
      if (far >= radius) continue;
      moved = true;
      if (far > 1e-6) {
        x = s.x + nx + ((dx - nx) / far) * radius;
        z = s.z + nz + ((dz - nz) / far) * radius;
      } else if (s.hw - Math.abs(dx) < s.hd - Math.abs(dz)) x = s.x + (Math.sign(dx) || 1) * (s.hw + radius);
      else z = s.z + (Math.sign(dz) || 1) * (s.hd + radius);
    }
    if (!moved) break;
  }
  return { x, z };
}

/** A visitor's way to a place inside, through the front door when they are outside. */
export function visitorRoute(plan: OfficePlan, from: { x: number; z: number }, to: { x: number; z: number }): Route {
  const w = plan.width / 2;
  const d = plan.depth / 2;
  if (Math.abs(from.x) < w && Math.abs(from.z) < d) return findRoute(plan, from, to);
  const inside = { x: plan.door.x, z: d - 0.6 };
  const way: Route = [{ x: from.x, z: from.z }];
  if (from.z < d) {
    const side = Math.sign(from.x) || 1;
    if (Math.abs(from.x) < w) way.push({ x: side * (w + 1.5), z: -d - 1.5 });
    way.push({ x: side * (w + 1.5), z: d + 1.5 });
  }
  way.push({ x: plan.door.x, z: d + 1 });
  return [...way, ...findRoute(plan, inside, to)];
}
