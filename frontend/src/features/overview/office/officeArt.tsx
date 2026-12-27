/** Drawings for the AI office: plain SVG in one isometric room of 10 × 10 units. */
import type { ReactNode } from "react";
import type { DepartmentId, OfficeActivity } from "./officeModel";

const UX = 12;
const UY = 6;
export const ROOM_HALF = 10 * UX;
export const ROOM_DEPTH = 20 * UY;

type Point = readonly [number, number, number];

function pts(points: readonly Point[]): string {
  return points.map(([x, y, z]) => `${(x - y) * UX},${(x + y) * UY - z}`).join(" ");
}

interface BoxProps {
  x: number;
  y: number;
  w: number;
  d: number;
  z?: number;
  h: number;
  top: string;
  left: string;
  right: string;
}

function Box({ x, y, w, d, z = 0, h, top, left, right }: BoxProps) {
  const u = z + h;
  return (
    <>
      <polygon points={pts([[x, y + d, u], [x + w, y + d, u], [x + w, y + d, z], [x, y + d, z]])} fill={left} />
      <polygon points={pts([[x + w, y, u], [x + w, y + d, u], [x + w, y + d, z], [x + w, y, z]])} fill={right} />
      <polygon points={pts([[x, y, u], [x + w, y, u], [x + w, y + d, u], [x, y + d, u]])} fill={top} />
    </>
  );
}

/** Flat drawing on the right-hand back side; the local origin is its top left corner. */
function onRight(x: number, y: number, z: number): string {
  return `matrix(1 0.5 0 1 ${(x - y) * UX} ${(x + y) * UY - z})`;
}

/** The same for the left-hand back side. */
function onLeft(x: number, y: number, z: number): string {
  return `matrix(1 -0.5 0 1 ${(x - y) * UX} ${(x + y) * UY - z})`;
}

/* ── People ──────────────────────────────────────────────────────────────── */

const SKIN = ["#f3c9a5", "#dba578", "#b97d50", "#8b5836", "#613c26"];
const HAIR = ["#23190f", "#53331b", "#8f5226", "#c79a4e", "#7d828b"];
const HAIR_STYLES = 6;

function hash(value: string): number {
  let h = 2166136261;
  for (let i = 0; i < value.length; i++) h = Math.imul(h ^ value.charCodeAt(i), 16777619);
  return h >>> 0;
}

function Hair({ style, color }: { style: number; color: string }) {
  switch (style) {
    case 0:
      return <path d="M-10-37c-1-9 5-13 10-13s11 4 10 13c-3-5-6-6-10-6s-7 1-10 6z" fill={color} />;
    case 1:
      return <path d="M-11-22v-14c0-9 5-14 11-14s11 5 11 14v14h-4v-14c-3-1-5-3-6-5-2 3-5 5-8 5v14z" fill={color} />;
    case 2:
      return (
        <g fill={color}>
          <circle cx="0" cy="-52" r="5" />
          <path d="M-10-36c-1-9 4-13 10-13s11 4 10 13c-2-5-5-7-10-7s-8 2-10 7z" />
        </g>
      );
    case 3:
      return (
        <g fill={color}>
          <circle cx="-7" cy="-43" r="5.5" />
          <circle cx="0" cy="-47" r="6" />
          <circle cx="7" cy="-43" r="5.5" />
          <circle cx="-10" cy="-37" r="3.5" />
          <circle cx="10" cy="-37" r="3.5" />
        </g>
      );
    case 4:
      return <path d="M-10-38c0-8 4-12 11-12 6 0 9 4 9 11-4 0-9-2-12-5-1 3-4 5-8 6z" fill={color} />;
    default:
      return <path d="M-10-38c1-7 4-9 10-9s9 2 10 9c-2-3-5-4-10-4s-8 1-10 4z" fill={color} />;
  }
}

function RoleDetails({ department }: { department: DepartmentId }) {
  const glasses = (
    <g fill="none" stroke="#23262d" strokeWidth="1.2">
      <circle cx="-4" cy="-35" r="3" />
      <circle cx="4" cy="-35" r="3" />
      <path d="M-1-35h2" />
    </g>
  );
  const tie = (
    <>
      <path d="M-5-25L0-17l5-8z" fill="#ffffff" />
      <path d="M-1.6-23h3.2l1 11-2.6 3-2.6-3z" fill="#1f2937" />
    </>
  );
  switch (department) {
    case "orchestration":
      return (
        <>
          {tie}
          <path d="M-10-36a10 10 0 0 1 20 0M-10-35v4M10-35v4c0 4-4 6-7 6" fill="none" stroke="#23262d" strokeWidth="2" />
        </>
      );
    case "research":
      return (
        <>
          {glasses}
          <path d="M-6-25l6 7 6-7" fill="none" stroke="#ffffff" strokeWidth="2" />
        </>
      );
    case "engineering":
      return (
        <>
          <path d="M-8-24c3 5 13 5 16 0M-3-20v7M3-20v7" fill="none" stroke="#ffffff" strokeWidth="1.5" />
          <path d="M-11-36a11 11 0 0 1 22 0" fill="none" stroke="#23262d" strokeWidth="2.4" />
          <rect x="-13" y="-38" width="4" height="8" rx="2" fill="#23262d" />
          <rect x="9" y="-38" width="4" height="8" rx="2" fill="#23262d" />
        </>
      );
    case "architecture":
      return (
        <>
          <rect x="-5" y="-28" width="10" height="5" rx="2" fill="#23262d" />
          <path d="M8-43l7 7" stroke="#e2a72e" strokeWidth="2.4" strokeLinecap="round" />
        </>
      );
    case "quality":
      return (
        <>
          <path d="M-12-2v-15c0-4 3-7 7-8l5 9 5-9c4 1 7 4 7 8v15h-8l-4-13-4 13z" fill="#f4f6f9" />
          {glasses}
        </>
      );
    case "business":
      return (
        <>
          {tie}
          <path d="M-5-25l3 14M5-25L2-11" stroke="#1f2937" strokeWidth="1.4" />
        </>
      );
    default:
      return <path d="M-5-25L0-11l5-14M-3-11h6v6h-6z" fill="none" stroke="#ffffff" strokeWidth="1.4" />;
  }
}

interface PersonProps {
  id: string;
  department: DepartmentId;
  color: string;
  standing?: boolean;
}

/** A recognisable colleague: the id fixes hair and skin, the department fixes the outfit. */
export function Person({ id, department, color, standing = false }: PersonProps) {
  const h = hash(id);
  const skin = SKIN[h % SKIN.length]!;
  const hair = HAIR[(h >>> 5) % HAIR.length]!;
  return (
    <g>
      {standing ? (
        <path d="M-9-4h18l-2 26H1.5L0 6l-1.5 16H-7z" fill="#374151" />
      ) : null}
      <path d="M-13 0v-15c0-6 4-10 9-10h8c5 0 9 4 9 10V0z" fill={color} />
      <rect x="-3.5" y="-29" width="7" height="7" rx="3" fill={skin} />
      <g className="office-head">
        <circle cx="0" cy="-36" r="9.5" fill={skin} />
        <circle cx="-3.6" cy="-35" r="1.2" fill="#23262d" />
        <circle cx="3.6" cy="-35" r="1.2" fill="#23262d" />
        <path d="M-2.5-31q2.5 1.8 5 0" fill="none" stroke="#23262d" strokeWidth="1" strokeLinecap="round" />
        <Hair style={(h >>> 9) % HAIR_STYLES} color={hair} />
      </g>
      <RoleDetails department={department} />
      <g className="office-hands">
        <path d="M-11-14c-3 5-2 10 3 12M11-14c3 5 2 10-3 12" fill="none" stroke={color} strokeWidth="6" strokeLinecap="round" />
        <circle cx="-7" cy="-1" r="3" fill={skin} />
        <circle cx="7" cy="-1" r="3" fill={skin} />
      </g>
    </g>
  );
}

/* ── Screens ─────────────────────────────────────────────────────────────── */

const INK = "#dce6f5";
const DIM = "#8ea3c0";

function Lines({ rows, color = DIM }: { rows: ReadonlyArray<readonly [number, number, number]>; color?: string }) {
  return (
    <>
      {rows.map(([x, y, w]) => (
        <rect key={`${x}-${y}`} x={x} y={y} width={w} height="2.6" rx="1.3" fill={color} />
      ))}
    </>
  );
}

const Tick = ({ x, y, color = "#5ee27f" }: { x: number; y: number; color?: string }) => (
  <path d={`M${x} ${y}l2.5 2.5 5-5`} fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
);

/** What the big screen shows for each activity, in a 76 × 42 area. */
function activityScreen(activity: OfficeActivity): ReactNode {
  switch (activity) {
    case "searching":
      return (
        <>
          <rect x="7" y="6" width="52" height="8" rx="4" fill="#ffffff" />
          <circle cx="66" cy="9.5" r="3.4" fill="none" stroke={INK} strokeWidth="1.8" />
          <path d="M68.5 12l3 3" stroke={INK} strokeWidth="1.8" />
          <Lines rows={[[7, 19, 34]]} color="#7db8ff" />
          <Lines rows={[[7, 24, 54], [7, 35, 48]]} />
          <Lines rows={[[7, 30, 28]]} color="#7db8ff" />
        </>
      );
    case "reading":
      return (
        <>
          <rect x="20" y="4" width="36" height="36" rx="2" fill="#f6f8fb" />
          <Lines rows={[[25, 9, 18]]} color="#334155" />
          <Lines rows={[[25, 15, 26], [25, 20, 26], [25, 25, 22], [25, 30, 26]]} color="#94a3b8" />
        </>
      );
    case "coding":
      return (
        <>
          <Lines rows={[[7, 6, 18], [13, 24, 16]]} color="#ff9e7a" />
          <Lines rows={[[13, 12, 30], [19, 18, 24], [7, 36, 10]]} color="#7db8ff" />
          <Lines rows={[[46, 12, 14], [32, 24, 26], [13, 30, 34]]} color="#8fe3a5" />
        </>
      );
    case "testing":
      return (
        <>
          <Tick x={8} y={9} />
          <Tick x={8} y={20} />
          <circle cx="11.5" cy="31" r="3.4" fill="none" stroke="#ffd059" strokeWidth="2" strokeDasharray="6 4" />
          <Lines rows={[[21, 7.5, 46], [21, 18.5, 38], [21, 29.5, 42]]} />
        </>
      );
    case "remembering":
      return (
        <>
          {[6, 17, 28].map((y) => (
            <g key={y}>
              <rect x="16" y={y} width="44" height="9" rx="2" fill="#31557f" stroke={DIM} />
              <rect x="33" y={y + 3} width="10" height="3" rx="1.5" fill={INK} />
            </g>
          ))}
        </>
      );
    case "delegating":
      return (
        <>
          <path d="M22 21h14M42 21l12-11M42 21l12 11" stroke={DIM} strokeWidth="2" />
          <circle cx="17" cy="21" r="6" fill="#7db8ff" />
          <circle cx="39" cy="21" r="4" fill={INK} />
          <circle cx="59" cy="9" r="5" fill="#8fe3a5" />
          <circle cx="59" cy="33" r="5" fill="#8fe3a5" />
        </>
      );
    case "tool":
      return (
        <>
          <circle cx="38" cy="21" r="10" fill="none" stroke={INK} strokeWidth="4" strokeDasharray="5 3" />
          <circle cx="38" cy="21" r="4" fill="#7db8ff" />
        </>
      );
    case "planning":
      return (
        <>
          {[8, 19, 30].map((y, i) => (
            <rect key={y} x="8" y={y - 2} width="7" height="7" rx="1.5" fill={i === 0 ? "#7db8ff" : "none"} stroke={DIM} />
          ))}
          <Lines rows={[[21, 8, 44], [21, 19, 34], [21, 30, 40]]} />
        </>
      );
    case "approval":
      return (
        <>
          <path d="M38 5l13 5v9c0 9-6 15-13 18-7-3-13-9-13-18v-9z" fill="#ffd059" />
          <path d="M38 13v10M38 28v1" stroke="#3b2a00" strokeWidth="3.4" strokeLinecap="round" />
        </>
      );
    case "completed":
      return <path d="M24 21l10 10 19-20" fill="none" stroke="#5ee27f" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round" />;
    case "failed":
      return <path d="M28 11l20 20M48 11L28 31" stroke="#ff7b72" strokeWidth="5" strokeLinecap="round" />;
    case "queued":
      return (
        <>
          <circle cx="38" cy="21" r="12" fill="none" stroke={INK} strokeWidth="2.6" />
          <path d="M38 14v7l5 4" fill="none" stroke={INK} strokeWidth="2.6" strokeLinecap="round" />
        </>
      );
    case "preparing":
    case "thinking":
    case "processing":
      return (
        <>
          <rect x="8" y="6" width="42" height="13" rx="5" fill="#31557f" />
          <Lines rows={[[14, 11, 28]]} color={INK} />
          <rect x="26" y="24" width="42" height="13" rx="5" fill="#2b6cb0" />
          <g fill="#ffffff">
            <circle cx="39" cy="30.5" r="2" />
            <circle cx="47" cy="30.5" r="2" />
            <circle cx="55" cy="30.5" r="2" />
          </g>
        </>
      );
    default:
      return null;
  }
}

/** The quiet screen of a department while nobody works there. */
function restingScreen(department: DepartmentId): ReactNode {
  const s = { fill: "none", stroke: DIM, strokeWidth: 2.4, strokeLinecap: "round" as const };
  switch (department) {
    case "orchestration":
      return <path d="M10 8h16v10H10zM50 8h16v10H50zM30 25h16v10H30zM18 18v12h12M58 18v12H46" {...s} />;
    case "research":
      return <path d="M44 20a9 9 0 1 1-18 0 9 9 0 0 1 18 0zM42 27l8 8" {...s} />;
    case "engineering":
      return <path d="M28 12l-10 9 10 9M48 12l10 9-10 9M42 9l-8 24" {...s} />;
    case "architecture":
      return <path d="M38 8L16 34h44zM38 8v26M27 21h22" {...s} />;
    case "quality":
      return <path d="M18 21l7 7 12-13M42 28l5 5 12-15" {...s} />;
    case "business":
      return <path d="M14 34h48M20 34V22M32 34V12M44 34V18M56 34V8" {...s} />;
    default:
      return <path d="M20 14h36M20 22h28M20 30h32" {...s} />;
  }
}

function BigScreen({ children, live }: { children: ReactNode; live: boolean }) {
  return (
    <g>
      <polygon points={pts([[2.4, 0.6, 20], [2.7, 0.6, 20], [2.7, 0.6, 0], [2.4, 0.6, 0]])} fill="var(--office-metal)" />
      <polygon points={pts([[7.3, 0.6, 20], [7.6, 0.6, 20], [7.6, 0.6, 0], [7.3, 0.6, 0]])} fill="var(--office-metal)" />
      <g transform={onRight(1.8, 0.6, 62)}>
        <rect x="-3" y="-3" width="82" height="48" rx="3" fill="#10151d" />
        <rect width="76" height="42" rx="1" fill={live ? "#17406f" : "#1b2636"} />
        <g className={live ? "office-screen-live" : undefined}>{children}</g>
      </g>
    </g>
  );
}

/* ── Department furniture ────────────────────────────────────────────────── */

function SidePiece({ department, color }: { department: DepartmentId; color: string }) {
  const board = (children: ReactNode, fill = "var(--office-paper)") => (
    <>
      <rect x="-2" y="-2" width="74" height="48" rx="2" fill="var(--office-metal)" />
      <rect width="70" height="44" fill={fill} />
      {children}
    </>
  );
  let art: ReactNode;
  switch (department) {
    case "research":
      art = (
        <>
          <rect x="-2" y="-2" width="74" height="60" rx="1" fill="var(--office-wood-dark)" />
          {[2, 21, 40].map((y, row) => (
            <g key={y}>
              <rect x="1" y={y} width="68" height="16" fill="var(--office-wood)" />
              {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
                <rect
                  key={i}
                  x={3 + i * 8}
                  y={y + 2 + ((i + row) % 3)}
                  width="6"
                  height={14 - ((i + row) % 3)}
                  fill={[color, "#c95f4a", "#3f7fb5", "#d9a93f"][(i + row * 3) % 4]}
                />
              ))}
            </g>
          ))}
        </>
      );
      break;
    case "engineering":
      art = board(
        <>
          <rect x="3" y="3" width="64" height="38" fill="#141a24" />
          <path d="M8 10l5 4-5 4" fill="none" stroke="#8fe3a5" strokeWidth="2" />
          <Lines rows={[[18, 13, 26], [8, 24, 40], [8, 31, 30]]} color="#8fe3a5" />
        </>,
        "#10151d",
      );
      break;
    case "architecture":
      art = board(
        <g fill="none" stroke={color} strokeWidth="2">
          <rect x="26" y="5" width="18" height="9" />
          <rect x="6" y="28" width="16" height="9" />
          <rect x="28" y="28" width="16" height="9" />
          <rect x="50" y="28" width="16" height="9" />
          <path d="M35 14v14M14 28v-7h44v7" />
        </g>,
      );
      break;
    case "quality":
      art = board(
        <>
          {[6, 28, 50].map((x, i) => (
            <g key={x}>
              <rect x={x} y="6" width={i === 1 ? 14 : 16} height="30" rx="2" fill="#1b2636" />
              <Tick x={x + 4} y={20} />
            </g>
          ))}
        </>,
      );
      break;
    case "business":
      art = board(
        <>
          {[[8, 14], [20, 22], [32, 17], [44, 28], [56, 33]].map(([x, h]) => (
            <rect key={x} x={x} y={40 - h!} width="8" height={h} fill={color} />
          ))}
          <path d="M8 22l14-6 12 3 12-10 16-4" fill="none" stroke="#c95f4a" strokeWidth="2" />
        </>,
      );
      break;
    case "orchestration":
      art = board(
        <>
          {[4, 27, 50].map((x, i) => (
            <g key={x}>
              <rect x={x} y="4" width="17" height="4" fill={color} />
              {Array.from({ length: 3 - i }, (_, n) => (
                <rect key={n} x={x} y={11 + n * 10} width="17" height="7" rx="1" fill={["#f4c95d", "#8ec5f0", "#a8dba8"][(n + i) % 3]} />
              ))}
            </g>
          ))}
        </>,
      );
      break;
    default:
      art = board(<Lines rows={[[8, 8, 40], [8, 16, 50], [8, 24, 34], [8, 32, 46]]} color="#94a3b8" />);
  }
  return <g transform={onLeft(0.6, 8.3, 60)}>{art}</g>;
}

function Plant({ x, y }: { x: number; y: number }) {
  return (
    <g transform={`translate(${(x - y) * UX} ${(x + y) * UY})`}>
      <path d="M-6-9H6L4 1h-8z" fill="var(--office-wood)" />
      <path d="M0-9c-9-3-11-11-9-17 6 2 9 8 9 17zM0-9c9-3 11-11 9-17-6 2-9 8-9 17zM0-9c-4-8-3-17 0-22 3 5 4 14 0 22z" fill="var(--office-plant)" />
    </g>
  );
}

function RoomShell({ color, selected }: { color: string; selected: boolean }) {
  return (
    <>
      <polygon points={pts([[0, 10, 0], [10, 10, 0], [10, 10, -5], [0, 10, -5]])} fill="var(--office-edge)" />
      <polygon points={pts([[10, 0, 0], [10, 10, 0], [10, 10, -5], [10, 0, -5]])} fill="var(--office-edge-2)" />
      <polygon
        className="office-floor"
        points={pts([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]])}
        fill="var(--office-floor)"
        stroke={selected ? "var(--accent)" : "none"}
        strokeWidth="3"
      />
      <polygon points={pts([[1.4, 2, 0], [8.8, 2, 0], [8.8, 8.6, 0], [1.4, 8.6, 0]])} fill={color} opacity="0.2" />
      <polygon points={pts([[0, 10, 15], [0, 0, 15], [0, 0, 0], [0, 10, 0]])} fill="var(--office-glass)" />
      <polygon points={pts([[0, 0, 15], [10, 0, 15], [10, 0, 0], [0, 0, 0]])} fill="var(--office-glass)" />
      <polyline points={pts([[0, 10, 15], [0, 0, 15], [10, 0, 15]])} fill="none" stroke="var(--office-metal)" strokeWidth="1.6" />
    </>
  );
}

const DESK = {
  top: "var(--office-desk)",
  left: "var(--office-desk-2)",
  right: "var(--office-desk-3)",
};

interface WorkstationProps {
  id: string;
  department: DepartmentId;
  color: string;
  activity: OfficeActivity;
  busy: boolean;
  /** False while the colleague waits at the approval desk. */
  present: boolean;
  selected: boolean;
}

export function Workstation({ id, department, color, activity, busy, present, selected }: WorkstationProps) {
  return (
    <>
      <RoomShell color={color} selected={selected} />
      <SidePiece department={department} color={color} />
      <BigScreen live={busy}>{activityScreen(activity) ?? restingScreen(department)}</BigScreen>
      <rect x="-9" y="12" width="30" height="34" rx="8" fill="#2b3340" />
      {present ? (
        <g transform="translate(6 45)" className={busy ? `office-person office-act-${activity}` : undefined}>
          <Person id={id} department={department} color={color} />
        </g>
      ) : null}
      <Box x={2.4} y={4.6} w={5.4} d={2.1} z={13} h={3} {...DESK} />
      <Box x={2.6} y={4.8} w={0.4} d={1.7} h={13} {...DESK} />
      <Box x={7.2} y={4.8} w={0.4} d={1.7} h={13} {...DESK} />
      <polygon points={pts([[2.9, 5.1, 16.2], [4, 5.1, 16.2], [4, 6.3, 16.2], [2.9, 6.3, 16.2]])} fill="var(--office-paper)" />
      <g transform={onRight(4.6, 5.9, 31)}>
        <rect width="25" height="15" rx="2" fill="#39424f" />
        <circle cx="12.5" cy="7.5" r="2.4" fill={color} />
      </g>
      <Plant x={9.1} y={3} />
    </>
  );
}

/* ── Shared rooms ────────────────────────────────────────────────────────── */

export interface Waiting {
  id: string;
  department: DepartmentId;
  color: string;
}

export function ApprovalRoom({ waiting, selected }: { waiting: readonly Waiting[]; selected: boolean }) {
  const spots = [
    [-36, 62],
    [-6, 77],
    [-66, 47],
  ] as const;
  return (
    <>
      <RoomShell color="#64748b" selected={selected} />
      <SidePiece department="general" color="#64748b" />
      <BigScreen live={waiting.length > 0}>
        {waiting.length > 0 ? activityScreen("approval") : activityScreen("completed")}
      </BigScreen>
      <Box x={3.4} y={3} w={5} d={1.8} h={18} {...DESK} />
      <Box x={3.2} y={2.8} w={5.4} d={2.2} z={18} h={3} {...DESK} />
      <Box x={6.6} y={3.3} w={1.2} d={1.1} z={21} h={3} top="var(--office-paper)" left="#c4ccd6" right="#d8dee6" />
      {waiting.slice(0, spots.length).map((who, i) => (
        <g key={who.id} transform={`translate(${spots[i]![0]} ${spots[i]![1]}) scale(0.82)`}>
          <Person {...who} standing />
        </g>
      ))}
      <Plant x={9.1} y={3} />
    </>
  );
}

const STEEL = { top: "var(--office-steel)", left: "var(--office-steel-2)", right: "var(--office-steel-3)" };

export function ToolRoom({ stations, selected }: { stations: ReadonlyArray<{ id: string; active: boolean }>; selected: boolean }) {
  const anyActive = stations.some((s) => s.active);
  return (
    <>
      <RoomShell color="#0d9488" selected={selected} />
      <SidePiece department="engineering" color="#0d9488" />
      <BigScreen live={anyActive}>
        {anyActive ? (
          activityScreen("tool")
        ) : (
          <path d="M46 10a8 8 0 0 0-10 10L24 32l4 4 12-12a8 8 0 0 0 10-10l-5 5-4-4z" fill="none" stroke={DIM} strokeWidth="2.4" />
        )}
      </BigScreen>
      {stations.slice(0, 7).map((station, i) => {
        const x = 1.7 + (i % 4) * 2;
        const y = 3.2 + Math.floor(i / 4) * 2.6;
        const [cx, cy] = [(x + 0.7 - (y + 1.4)) * UX, (x + 0.7 + y + 1.4) * UY - 14];
        return (
          <g key={station.id}>
            <Box x={x} y={y} w={1.5} d={1.4} h={22} {...STEEL} />
            <polygon
              className={station.active ? "office-screen-live" : undefined}
              points={pts([[x + 0.2, y + 0.2, 22.3], [x + 1.3, y + 0.2, 22.3], [x + 1.3, y + 1.2, 22.3], [x + 0.2, y + 1.2, 22.3]])}
              fill={station.active ? "#2dd4bf" : "#4b5a6b"}
            />
            <circle cx={cx} cy={cy} r="2.2" fill={station.active ? "#5ee27f" : "#4b5a6b"} />
          </g>
        );
      })}
    </>
  );
}

export type RackState = "active" | "ready" | "problem";

export function ProviderRoom({ racks, selected }: { racks: ReadonlyArray<{ id: string; state: RackState }>; selected: boolean }) {
  const active = racks.some((r) => r.state === "active");
  const light: Record<RackState, string> = { active: "#5ee27f", ready: "#7db8ff", problem: "#ff7b72" };
  return (
    <>
      <RoomShell color="#475569" selected={selected} />
      <SidePiece department="architecture" color="#475569" />
      <BigScreen live={active}>
        {active ? (
          activityScreen("thinking")
        ) : (
          <path d="M22 30a8 8 0 0 1 1-16 12 12 0 0 1 23-2 9 9 0 0 1 8 18z" fill="none" stroke={DIM} strokeWidth="2.4" />
        )}
      </BigScreen>
      {racks.slice(0, 6).map((rack, i) => {
        const x = 1.8 + (i % 3) * 2.4;
        const y = 3.4 + Math.floor(i / 3) * 2.9;
        return (
          <g key={rack.id}>
            <Box x={x} y={y} w={1.7} d={1.6} h={36} top="#4b5668" left="#1f2733" right="#2d3746" />
            <g transform={onRight(x, y + 1.6, 34)} className={rack.state === "active" ? "office-screen-live" : undefined}>
              {[2, 10, 18].map((row) => (
                <g key={row}>
                  <rect x="2" y={row} width="16" height="5" rx="1" fill="#11161e" />
                  <circle cx="5" cy={row + 2.5} r="1.4" fill={light[rack.state]} />
                  <rect x="9" y={row + 1.8} width="7" height="1.6" fill={light[rack.state]} opacity="0.7" />
                </g>
              ))}
            </g>
          </g>
        );
      })}
    </>
  );
}
