import { useEffect, useRef, useState, type PointerEvent, type ReactNode, type WheelEvent } from "react";
import { ApprovalRoom, ProviderRoom, ROOM_DEPTH, ROOM_HALF, ToolRoom, Workstation, type RackState } from "./officeArt";
import { ACTIVITY_META, clampZoom, DEPARTMENTS, isBusy, type Handoff, type OfficeAgentView, type StationId } from "./officeModel";

export type RoomKey = string;
export const APPROVALS_ROOM = "room:approvals";
export const TOOLS_ROOM = "room:tools";
export const PROVIDERS_ROOM = "room:providers";

export interface OfficeSceneProps {
  views: readonly OfficeAgentView[];
  stations: ReadonlyArray<{ id: StationId; active: boolean }>;
  racks: ReadonlyArray<{ id: string; state: RackState }>;
  handoffs: readonly Handoff[];
  approvalCount: number;
  selected: RoomKey;
  onSelect: (key: RoomKey) => void;
  /** Rooms that the current filter does not match are faded. */
  dimmed: (key: RoomKey) => boolean;
  showLabels: boolean;
  showLinks: boolean;
  animate: boolean;
  fullscreen: boolean;
  zoom: number;
  onZoom: (next: number) => void;
  /** Changes when the view must return to its start position. */
  resetCount: number;
  /** Changes when the selected room must be brought to the middle. */
  focusCount: number;
}

const STEP_X = 144;
const STEP_Y = 97;
const MARGIN_X = ROOM_HALF + 8;
const TOP = 92;
const BOTTOM = 20;

const shorten = (value: string, max: number) =>
  value.length > max ? `${value.slice(0, max - 1).trimEnd()}…` : value;

function columnsFor(width: number, rooms: number): number {
  const wanted = width < 560 ? 2 : width < 960 ? 3 : 5;
  return Math.max(1, Math.min(wanted, rooms));
}

interface SignProps {
  name: string;
  status: string | null;
  lamp: string;
}

function Sign({ name, status, lamp }: SignProps) {
  const label = shorten(name, 18);
  const line = status ? shorten(status, 22) : null;
  const textWidth = label.length * 6.9 + 26;
  const width = Math.max(textWidth, line ? line.length * 6.3 + 16 : 0);
  return (
    <>
      <rect x={-width / 2} y="88" width={width} height={line ? 35 : 20} rx="6" fill="var(--bg-cell)" stroke="var(--office-sign-line)" />
      <circle cx={-textWidth / 2 + 11} cy="98" r="3.6" fill={lamp} />
      <text x={-textWidth / 2 + 19} y="102.3" fill="var(--label)" fontSize="12.5" fontWeight="600">
        {label}
      </text>
      {line ? (
        <text y="117.5" textAnchor="middle" fill="var(--label)" fontSize="11.5">
          {line}
        </text>
      ) : null}
    </>
  );
}

const LAMPS = {
  ok: "var(--ok-text)",
  warning: "var(--office-lamp)",
  error: "var(--error-text)",
  muted: "var(--office-steel-2)",
} as const;

function useNarrowness() {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      setSize({ width: el.clientWidth, height: el.clientHeight });
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return { ref, size };
}

export function OfficeScene(props: OfficeSceneProps) {
  const { views, stations, racks, handoffs, approvalCount, selected, onSelect, dimmed } = props;
  const { zoom, onZoom, fullscreen, resetCount, focusCount } = props;
  const { ref, size } = useNarrowness();
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const gesture = useRef({ moved: false, distance: 0, zoom: 1 });

  const keys: RoomKey[] = [
    ...views.map((v) => v.agent.agent_id),
    APPROVALS_ROOM,
    ...(stations.length > 0 ? [TOOLS_ROOM] : []),
    ...(racks.length > 0 ? [PROVIDERS_ROOM] : []),
  ];
  const columns = columnsFor(size.width, keys.length);
  const spots = new Map(
    keys.map((key, i) => {
      const column = i % columns;
      const row = Math.floor(i / columns);
      return [key, { x: column * STEP_X, y: (row * 2 + (column % 2)) * STEP_Y }] as const;
    }),
  );
  const lowest = Math.max(...[...spots.values()].map((s) => s.y));
  const box = {
    x: -MARGIN_X,
    y: -TOP,
    w: MARGIN_X * 2 + (columns - 1) * STEP_X,
    h: TOP + lowest + ROOM_DEPTH + BOTTOM,
  };
  // Outside fullscreen the office is as tall as it needs to be, so the page keeps scrolling.
  const scale = size.width > 0 ? Math.min(size.width / box.w, 1.5) : 1;

  const target = spots.get(selected);
  const side = Math.max(0, (size.width - box.w * scale) / 2);
  const focusRef = useRef({ target, scale, zoom, size, side, box });
  focusRef.current = { target, scale, zoom, size, side, box };

  // Fullscreen starts readable; asking for a reset there shows the whole office at once.
  useEffect(() => {
    const now = focusRef.current;
    const tall = now.box.h * now.scale;
    if (!fullscreen || resetCount === 0 || now.size.height === 0 || tall <= now.size.height) {
      setPan({ x: 0, y: 0 });
      return;
    }
    const fit = clampZoom(now.size.height / tall);
    setPan({ x: (now.box.w * now.scale * (1 - fit)) / 2, y: 0 });
    onZoom(fit);
  }, [resetCount, fullscreen, onZoom]);

  useEffect(() => {
    const now = focusRef.current;
    if (focusCount === 0 || !now.target) return;
    const k = now.scale * now.zoom;
    const midX = (now.target.x - box.x) * k;
    const midY = (now.target.y + ROOM_DEPTH / 2 - box.y) * k;
    setPan({ x: now.size.width / 2 - now.side - midX, y: now.size.height / 2 - midY });
    // Only a new request moves the view, not every change of the numbers behind it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusCount]);

  const pannable = fullscreen || zoom !== 1;
  const spread = () => {
    const [a, b] = [...pointers.current.values()];
    return a && b ? Math.hypot(a.x - b.x, a.y - b.y) : 0;
  };
  const handleDown = (e: PointerEvent) => {
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.current.size === 1) gesture.current.moved = false;
    gesture.current.distance = spread();
    gesture.current.zoom = zoom;
  };
  const handleMove = (e: PointerEvent) => {
    const last = pointers.current.get(e.pointerId);
    if (!last || (pointers.current.size === 1 && !pannable)) return;
    const dx = e.clientX - last.x;
    const dy = e.clientY - last.y;
    if (pointers.current.size === 1 && !gesture.current.moved && Math.hypot(dx, dy) < 6) return;
    gesture.current.moved = true;
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.current.size >= 2) {
      onZoom(clampZoom((gesture.current.zoom * spread()) / Math.max(1, gesture.current.distance)));
    } else setPan((p) => ({ x: p.x + dx, y: p.y + dy }));
  };
  const handleUp = (e: PointerEvent) => {
    pointers.current.delete(e.pointerId);
    gesture.current.distance = spread();
    gesture.current.zoom = zoom;
  };
  const handleWheel = (e: WheelEvent) => {
    if (fullscreen || e.ctrlKey || e.metaKey) onZoom(clampZoom(zoom + (e.deltaY < 0 ? 0.15 : -0.15)));
  };

  const signs: ReactNode[] = [];
  const room = (key: RoomKey, label: string, body: ReactNode, sign: SignProps) => {
    const spot = spots.get(key)!;
    const faded = dimmed(key) ? "office-room-dim" : "";
    const choose = () => {
      if (!gesture.current.moved) onSelect(key);
    };
    // Signs go on a layer of their own, so that no neighbouring room covers them.
    signs.push(
      <g key={key} aria-hidden="true" className={`office-room ${faded}`} transform={`translate(${spot.x} ${spot.y})`} onClick={choose}>
        <Sign {...sign} />
      </g>,
    );
    return (
      <g
        key={key}
        role="button"
        tabIndex={0}
        aria-label={label}
        aria-pressed={selected === key}
        className={`office-room ${faded}`}
        transform={`translate(${spot.x} ${spot.y})`}
        onClick={choose}
        onKeyDown={(e) => {
          if (e.key !== "Enter" && e.key !== " ") return;
          e.preventDefault();
          onSelect(key);
        }}
      >
        {body}
      </g>
    );
  };

  const waiting = views
    .filter((v) => v.activity === "approval")
    .map((v) => ({ id: v.agent.agent_id, department: v.department, color: DEPARTMENTS[v.department].color }));

  const rooms = new Map<RoomKey, ReactNode>();
  for (const view of views) {
    const { agent, department, activity, tool } = view;
    const meta = ACTIVITY_META[activity];
    const busy = isBusy(activity);
    const dept = DEPARTMENTS[department];
    rooms.set(
      agent.agent_id,
      room(
        agent.agent_id,
        `${agent.name}, ${dept.name}, ${meta.label}${tool ? `, ${tool}` : ""}`,
        <Workstation
          id={agent.agent_id}
          department={department}
          color={dept.color}
          activity={activity}
          busy={busy}
          present={activity !== "approval"}
          selected={selected === agent.agent_id}
        />,
        {
          name: agent.name,
          status: busy ? `${tool ?? meta.label}…` : null,
          lamp: LAMPS[meta.tone],
        },
      ),
    );
  }
  rooms.set(
    APPROVALS_ROOM,
    room(
      APPROVALS_ROOM,
      `Approval desk, ${approvalCount} waiting`,
      <ApprovalRoom waiting={waiting} selected={selected === APPROVALS_ROOM} />,
      {
        name: "Approval Desk",
        status: approvalCount > 0 ? `${approvalCount} waiting for you` : null,
        lamp: approvalCount > 0 ? LAMPS.warning : LAMPS.muted,
      },
    ),
  );
  if (stations.length > 0) {
    const active = stations.filter((s) => s.active).length;
    rooms.set(
      TOOLS_ROOM,
      room(
        TOOLS_ROOM,
        `Tool room, ${active} stations in use`,
        <ToolRoom stations={stations} selected={selected === TOOLS_ROOM} />,
        { name: "Tool Room", status: null, lamp: active > 0 ? LAMPS.warning : LAMPS.muted },
      ),
    );
  }
  if (racks.length > 0) {
    const active = racks.filter((r) => r.state === "active").length;
    rooms.set(
      PROVIDERS_ROOM,
      room(
        PROVIDERS_ROOM,
        `AI providers, ${active} in use`,
        <ProviderRoom racks={racks} selected={selected === PROVIDERS_ROOM} />,
        { name: "AI Providers", status: null, lamp: active > 0 ? LAMPS.warning : LAMPS.muted },
      ),
    );
  }

  const links: Array<{ id: string; from: RoomKey; to: RoomKey; kind: "model" | "tool" | "handoff"; done: boolean }> = [];
  for (const view of views) {
    const id = view.agent.agent_id;
    if (view.usesProvider) links.push({ id: `m-${id}`, from: id, to: PROVIDERS_ROOM, kind: "model", done: false });
    else if (view.tool && view.activity !== "approval" && view.activity !== "delegating") {
      links.push({ id: `t-${id}`, from: id, to: TOOLS_ROOM, kind: "tool", done: false });
    }
  }
  for (const h of handoffs) {
    const mate = views.find((v) => v.agent.slug === h.toSlug)?.agent.agent_id;
    if (!mate || (h.status !== "active" && h.status !== "completed")) continue;
    const back = h.status === "completed";
    links.push({ id: h.id, from: back ? mate : h.fromAgentId, to: back ? h.fromAgentId : mate, kind: "handoff", done: back });
  }

  // Rooms further back are drawn first, so nearer ones cover them.
  const order = [...rooms.keys()].sort((a, b) => spots.get(a)!.y - spots.get(b)!.y);
  const width = box.w * scale;
  const windows = Array.from({ length: Math.ceil(box.w / 48) }, (_, i) => box.x + i * 48);

  return (
    <div
      ref={ref}
      className={`office-viewport ${pannable ? "office-viewport-pan" : ""} ${fullscreen ? "office-viewport-full" : ""}`}
      onPointerDown={handleDown}
      onPointerMove={handleMove}
      onPointerUp={handleUp}
      onPointerCancel={handleUp}
      onPointerLeave={handleUp}
      onWheel={handleWheel}
    >
      <div
        className="office-stage"
        style={{ width: size.width > 0 ? width : "100%", transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` }}
      >
        <svg
          viewBox={`${box.x} ${box.y} ${box.w} ${box.h}`}
          className={`office-scene ${props.animate ? "office-animate" : ""}`}
          role="group"
          aria-label="AI office"
        >
          <rect x={box.x} y={box.y} width={box.w} height={box.h} fill="var(--office-ground)" />
          <rect x={box.x} y={box.y} width={box.w} height="30" fill="var(--office-metal)" />
          {windows.map((x) => (
            <g key={x}>
              <rect x={x + 3} y={box.y + 3} width="42" height="23" fill="var(--office-sky)" />
              <path d={`M${x + 3} ${box.y + 26}v-7h8v-5h9v8h7v-11h8v7h10v8z`} fill="var(--office-city)" />
            </g>
          ))}
          {order.map((key) => rooms.get(key))}
          {props.showLinks
            ? links.map((link) => {
                const a = spots.get(link.from);
                const b = spots.get(link.to);
                if (!a || !b) return null;
                const [x1, y1, x2, y2] = [a.x, a.y + 66, b.x, b.y + 66];
                const bend = x1 === x2 ? 60 : 0;
                const [mx, my] = [(x1 + x2) / 2 + bend, (y1 + y2) / 2 - 24];
                return (
                  <g key={link.id} className={`office-link office-link-${link.kind}`}>
                    <path d={`M${x1} ${y1}Q${mx} ${my} ${x2} ${y2}`} className={link.done ? undefined : "office-link-flow"} />
                    <circle cx={x2} cy={y2} r="4.5" />
                    {link.kind === "handoff" ? (
                      <g transform={`translate(${(x1 + 2 * mx + x2) / 4 - 7} ${(y1 + 2 * my + y2) / 4 - 9})`}>
                        <rect width="14" height="18" rx="2" className="office-doc" />
                        <path d="M3 6h8M3 10h8M3 14h5" className="office-doc-line" />
                      </g>
                    ) : null}
                  </g>
                );
              })
            : null}
          {props.showLabels ? signs : null}
        </svg>
      </div>
    </div>
  );
}
