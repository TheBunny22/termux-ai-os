import { useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import {
  BoxGeometry, type BufferGeometry, Color, type Group, type Material, Matrix4, PlaneGeometry, RepeatWrapping, Shape, ShapeGeometry, type Texture,
} from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { DOOR_WIDTH, type OfficePlan, type Zone } from "./layout";
import { paintFloorName, paintGround, paintOutside, paintPlankRelief, paintPlanks, paintTiles, paintWeave, picture } from "./screens";
import { dress, type Finish, makeGlass } from "./surface";

type Box = [w: number, h: number, d: number, x: number, y: number, z: number];

function boxes(list: readonly Box[], color: string, finish: Finish): BufferGeometry {
  return dress(mergeGeometries(list.map(([w, h, d, x, y, z]) => new BoxGeometry(w, h, d).applyMatrix4(new Matrix4().makeTranslation(x, y, z)))), color, finish);
}

function useDispose(...things: Array<{ dispose: () => void } | null>) {
  useEffect(
    () => () => things.forEach((t) => t?.dispose()),
    // The array is new on every render; its members are what matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    things,
  );
}

const WALL = 2.75;
const SILL = 0.75;
const HEAD = 2.35;
const PLASTER: Finish = [0.92, 0, "plaster"];
const STONE: Finish = [0.45, 0, "plaster"];
const STEEL: Finish = [0.36, 0.55, "coat"];

interface WallProps {
  length: number;
  x: number;
  z: number;
  rot: number;
  outside: Texture;
  night: boolean;
  /** Somebody walks here: walls stay visible and the windows are real glass. */
  walk: boolean;
  surface: Material;
}

/** One outer wall with a band of windows. It hides itself when the camera looks from behind it. */
function Wall({ length, x, z, rot, outside, night, walk, surface }: WallProps) {
  const group = useRef<Group>(null);
  const [body, view, glass] = useMemo(() => {
    const bays = Math.max(1, Math.round(length / 2.7));
    const step = length / bays;
    const open = HEAD - SILL;
    const mid = (HEAD + SILL) / 2;
    const half = length / 2;
    const posts: Box[] = [];
    const frame: Box[] = [];
    for (let i = 0; i <= bays; i++) {
      // The outermost posts end flush with the wall, so nothing sticks out into the doorway.
      const at = Math.max(-half + 0.17, Math.min(half - 0.17, -half + i * step));
      posts.push([0.34, open, 0.2, at, mid, 0]);
    }
    for (let i = 0; i < bays; i++) {
      const from = -half + i * step + (i === 0 ? 0.34 : 0.17);
      const to = -half + (i + 1) * step - (i === bays - 1 ? 0.34 : 0.17);
      const c = (from + to) / 2;
      const w = to - from;
      // A frame of its own for each window, with one upright bar.
      frame.push([w, 0.06, 0.08, c, SILL + 0.06, 0], [w, 0.06, 0.08, c, HEAD - 0.03, 0]);
      frame.push([0.05, open, 0.08, from + 0.025, mid, 0], [0.05, open, 0.08, to - 0.025, mid, 0], [0.045, open, 0.07, c, mid, 0]);
    }
    const wall = night ? "#7d8394" : "#d9d5cd";
    return [
      mergeGeometries([
        boxes([[length, SILL, 0.2, 0, SILL / 2, 0], [length, WALL - HEAD - 0.05, 0.2, 0, (WALL + HEAD) / 2 - 0.025, 0], ...posts], wall, PLASTER),
        // Sill, cap and skirting give the wall its thickness.
        boxes([[length, 0.035, 0.3, 0, SILL + 0.0175, 0.04]], night ? "#8b8f9a" : "#c9c5bd", STONE),
        boxes([...frame, [length, 0.05, 0.26, 0, WALL - 0.025, 0], [length, 0.11, 0.022, 0, 0.055, 0.111]], night ? "#262b36" : "#3a404a", STEEL),
      ]),
      new PlaneGeometry(length, open).translate(0, mid, -0.03),
      makeGlass("#c4dbe4", 0.08),
    ];
  }, [length, night]);
  useDispose(body, view, glass);
  const nx = Math.sin(rot);
  const nz = Math.cos(rot);
  useFrame(({ camera }) => {
    if (group.current) group.current.visible = walk || (camera.position.x - x) * nx + (camera.position.z - z) * nz > 0;
  });
  return (
    <group ref={group} position={[x, 0, z]} rotation={[0, rot, 0]}>
      <mesh geometry={body} material={surface} castShadow receiveShadow />
      {walk ? <mesh geometry={view} material={glass} renderOrder={2} /> : (
        <mesh geometry={view}>
          <meshBasicMaterial map={outside} />
        </mesh>
      )}
    </group>
  );
}

/** Frame and sign of the front door. */
function Doorway({ x, z, night, walk, surface }: { x: number; z: number; night: boolean; walk: boolean; surface: Material }) {
  const group = useRef<Group>(null);
  const [frame, name] = useMemo(() => {
    const w = DOOR_WIDTH;
    const p = picture(1024, 160);
    p.draw((c, pw, ph) => paintFloorName(c, pw, ph, "AI Office HQ", "#f2f4f7"));
    return [
      mergeGeometries([
        boxes([[0.14, WALL, 0.34, -w / 2 + 0.07, WALL / 2, 0], [0.14, WALL, 0.34, w / 2 - 0.07, WALL / 2, 0], [w + 1.6, 0.62, 0.4, 0, WALL + 0.26, 0]], night ? "#1d2431" : "#2a3240", STEEL),
        boxes([[w + 1.66, 0.03, 0.46, 0, WALL + 0.58, 0], [w + 1.66, 0.03, 0.46, 0, WALL - 0.06, 0]], "#9aa1aa", [0.32, 0.7, "metal"]),
        boxes([[w - 0.28, 0.02, 0.9, 0, 0.012, 0]], "#30353d", [0.95, 0, "fabric"]),
      ]),
      p.texture,
    ];
  }, [night]);
  useDispose(frame, name);
  useFrame(({ camera }) => {
    if (group.current) group.current.visible = walk || camera.position.z < z;
  });
  return (
    <group ref={group} position={[x, 0, z]}>
      <mesh geometry={frame} material={surface} castShadow receiveShadow />
      <mesh position={[0, WALL + 0.26, 0.206]}>
        <planeGeometry args={[3.0, 0.47]} />
        <meshBasicMaterial map={name} transparent />
      </mesh>
    </group>
  );
}

function rounded(w: number, d: number, r: number): ShapeGeometry {
  const s = new Shape();
  const x = w / 2;
  const y = d / 2;
  s.moveTo(-x + r, -y);
  s.lineTo(x - r, -y);
  s.quadraticCurveTo(x, -y, x, -y + r);
  s.lineTo(x, y - r);
  s.quadraticCurveTo(x, y, x - r, y);
  s.lineTo(-x + r, y);
  s.quadraticCurveTo(-x, y, -x, y - r);
  s.lineTo(-x, -y + r);
  s.quadraticCurveTo(-x, -y, -x + r, -y);
  return new ShapeGeometry(s, 6);
}

function Carpet({ zone, cloth, night, lit }: { zone: Zone; cloth: Texture; night: boolean; lit: boolean }) {
  const [area, rim] = useMemo(() => [rounded(zone.w, zone.d, 0.35), rounded(zone.w + 0.1, zone.d + 0.1, 0.4)], [zone.w, zone.d]);
  const name = useMemo(() => {
    const p = picture(768, 96);
    p.draw((c, w, h) => paintFloorName(c, w, h, zone.name, "#ffffff"));
    return p.texture;
  }, [zone.name]);
  useDispose(area, rim, name);
  const base = new Color(zone.color);
  const technical = zone.id === "infrastructure";
  // Dyed carpet: the department colour stays recognisable but does not outshine the people on it.
  const tone = technical ? new Color(night ? "#4a5260" : "#6d7580") : base.clone().lerp(new Color(night ? "#5a5f6b" : "#808389"), 0.66);
  const rim2 = base.clone().lerp(new Color("#5d626b"), 0.5);
  const wide = Math.min(zone.w - 0.4, 4.4);
  return (
    <group position={[zone.x, 0, zone.z]} rotation={[-Math.PI / 2, 0, 0]}>
      <mesh geometry={rim} position={[0, 0, 0.004]}>
        <meshStandardMaterial color={rim2} roughness={0.6} emissive={base} emissiveIntensity={lit ? 0.7 : 0.03} />
      </mesh>
      <mesh geometry={area} position={[0, 0, 0.008]} receiveShadow>
        <meshStandardMaterial color={tone} map={cloth} bumpMap={cloth} bumpScale={technical ? 0.6 : 1.4} roughness={technical ? 0.55 : 0.96} metalness={technical ? 0.15 : 0} />
      </mesh>
      <mesh position={[0, -zone.d / 2 + 0.33, 0.014]}>
        <planeGeometry args={[wide, wide / 8]} />
        <meshBasicMaterial map={name} transparent opacity={0.72} depthWrite={false} />
      </mesh>
    </group>
  );
}

function GlassRoom({ zone, surface }: { zone: Zone; surface: Material }) {
  const [frames, panes, band, glass] = useMemo(() => {
    const w = zone.w;
    const d = zone.d;
    const h = 2.3;
    const door = 1.1;
    const steel: Box[] = [];
    const pane: Box[] = [];
    const dots: Box[] = [];
    const across = (z: number) => {
      for (const x of [-w / 2, -w / 4, 0, w / 4, w / 2]) steel.push([0.045, h, 0.07, x, h / 2, z]);
      steel.push([w, 0.08, 0.09, 0, 0.04, z], [w, 0.07, 0.09, 0, h - 0.035, z]);
      pane.push([w, h - 0.15, 0.014, 0, h / 2, z]);
      dots.push([w, 0.16, 0.017, 0, 1.18, z]);
    };
    across(-d / 2);
    across(d / 2);
    for (const x of [-w / 2, w / 2]) {
      const long = x > 0 ? d - door : d;
      const mid = x > 0 ? -door / 2 : 0;
      for (const z of [mid - long / 2, mid, mid + long / 2]) steel.push([0.07, h, 0.045, x, h / 2, z]);
      steel.push([0.09, 0.08, long, x, 0.04, mid], [0.09, 0.07, d, x, h - 0.035, 0]);
      pane.push([0.014, h - 0.15, long, x, h / 2, mid]);
      dots.push([0.017, 0.16, long, x, 1.18, mid]);
    }
    return [
      boxes(steel, "#2f353f", STEEL),
      boxes(pane, "#ffffff", PLASTER),
      boxes(dots, "#ffffff", PLASTER),
      makeGlass("#c9e0e6", 0.07),
    ];
  }, [zone.w, zone.d]);
  useDispose(frames, panes, band, glass);
  return (
    <group position={[zone.x, 0, zone.z]}>
      <mesh geometry={frames} material={surface} castShadow receiveShadow />
      <mesh geometry={panes} material={glass} renderOrder={2} />
      {/* The frosted strip that keeps people from walking into glass. */}
      <mesh geometry={band} renderOrder={3}>
        <meshStandardMaterial color="#eef3f5" transparent opacity={0.3} roughness={0.9} depthWrite={false} />
      </mesh>
    </group>
  );
}

interface BuildingProps {
  plan: OfficePlan;
  night: boolean;
  /** Zone that the filter points out. */
  lit: string;
  walk: boolean;
  surface: Material;
}

export function Building({ plan, night, lit, walk, surface }: BuildingProps) {
  const { width, depth, door } = plan;
  const left = door.x - DOOR_WIDTH / 2 + width / 2;
  const right = width - left - DOOR_WIDTH;
  const maps = useMemo(() => {
    const make = (size: number, paint: (c: CanvasRenderingContext2D, w: number, h: number) => void, repeat: number) => {
      const p = picture(size, size);
      p.draw(paint);
      p.texture.wrapS = p.texture.wrapT = RepeatWrapping;
      // Shape coordinates are metres, so this is the size of the pattern in metres.
      p.texture.repeat.set(repeat, repeat);
      p.texture.anisotropy = 8;
      return p.texture;
    };
    return { planks: make(1024, paintPlanks, 1), relief: make(1024, paintPlankRelief, 1), weave: make(256, paintWeave, 1), tiles: make(256, paintTiles, 1 / 0.6) };
  }, []);
  const outside = useMemo(() => {
    const p = picture(1024, 160);
    p.draw((c, w, h) => paintOutside(c, w, h, night));
    return p.texture;
  }, [night]);
  const floor = useMemo(() => {
    const g = new PlaneGeometry(width, depth);
    const uv = g.getAttribute("uv");
    for (let i = 0; i < uv.count; i++) uv.setXY(i, (uv.getX(i) * width) / 3.2, (uv.getY(i) * depth) / 3.2);
    return g;
  }, [width, depth]);
  const ground = useMemo(() => {
    const p = picture(256, 256);
    p.draw(paintGround);
    return p.texture;
  }, []);
  useDispose(maps.planks, maps.relief, maps.weave, maps.tiles, ground);
  useDispose(outside);
  useDispose(floor);
  return (
    <group>
      <mesh position={[0, -0.16, 0]}>
        <boxGeometry args={[width + 0.34, 0.31, depth + 0.34]} />
        <meshStandardMaterial color={night ? "#2b303b" : "#8f8b84"} roughness={0.9} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.33, 0]} visible={!walk}>
        <planeGeometry args={[width * 1.45, depth * 1.45]} />
        <meshBasicMaterial map={ground} transparent opacity={night ? 0.7 : 0.42} depthWrite={false} />
      </mesh>
      <mesh geometry={floor} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <meshStandardMaterial map={maps.planks} roughnessMap={maps.relief} bumpMap={maps.relief} bumpScale={0.8} color={night ? "#a5a2aa" : "#ffffff"} roughness={0.78} envMapIntensity={0.7} />
      </mesh>
      {plan.zones.map((zone) => (
        <Carpet key={zone.id} zone={zone} cloth={zone.id === "infrastructure" ? maps.tiles : maps.weave} night={night} lit={lit === zone.id} />
      ))}
      <GlassRoom zone={plan.meeting} surface={surface} />
      <Wall length={width} x={0} z={-depth / 2 - 0.08} rot={0} outside={outside} night={night} walk={walk} surface={surface} />
      <Wall length={left} x={(left - width) / 2} z={depth / 2 + 0.08} rot={Math.PI} outside={outside} night={night} walk={walk} surface={surface} />
      <Wall length={right} x={(width - right) / 2} z={depth / 2 + 0.08} rot={Math.PI} outside={outside} night={night} walk={walk} surface={surface} />
      <Doorway x={door.x} z={depth / 2 + 0.08} night={night} walk={walk} surface={surface} />
      <Wall length={depth} x={-width / 2 - 0.08} z={0} rot={Math.PI / 2} outside={outside} night={night} walk={walk} surface={surface} />
      <Wall length={depth} x={width / 2 + 0.08} z={0} rot={-Math.PI / 2} outside={outside} night={night} walk={walk} surface={surface} />
    </group>
  );
}
