import { useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import {
  BoxGeometry, type BufferGeometry, Color, DoubleSide, type Group, Matrix4, PlaneGeometry, RepeatWrapping, Shape,
  ShapeGeometry, type Texture,
} from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { DOOR_WIDTH, type OfficePlan, type Zone } from "./layout";
import { paintFloorName, paintGround, paintOutside, paintPlanks, paintWeave, picture } from "./screens";

type Box = [w: number, h: number, d: number, x: number, y: number, z: number];

function boxes(list: readonly Box[]): BufferGeometry {
  return mergeGeometries(list.map(([w, h, d, x, y, z]) => new BoxGeometry(w, h, d).applyMatrix4(new Matrix4().makeTranslation(x, y, z))));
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

interface WallProps {
  length: number;
  x: number;
  z: number;
  rot: number;
  outside: Texture;
  night: boolean;
  /** Somebody walks here: walls stay visible and the windows are real glass. */
  walk: boolean;
}

/** One outer wall with a band of windows. It hides itself when the camera looks from behind it. */
function Wall({ length, x, z, rot, outside, night, walk }: WallProps) {
  const group = useRef<Group>(null);
  const [solid, frame, view] = useMemo(() => {
    const bays = Math.max(3, Math.round(length / 2.7));
    const step = length / bays;
    const posts: Box[] = [];
    const bars: Box[] = [[length, 0.05, 0.1, 0, SILL + 0.025, 0.06], [length, 0.04, 0.08, 0, HEAD - 0.02, 0.05]];
    for (let i = 0; i <= bays; i++) posts.push([0.34, HEAD - SILL, 0.16, -length / 2 + i * step, (HEAD + SILL) / 2, 0]);
    for (let i = 0; i < bays; i++) bars.push([0.045, HEAD - SILL, 0.07, -length / 2 + (i + 0.5) * step, (HEAD + SILL) / 2, 0.02]);
    return [
      boxes([[length + 0.16, SILL, 0.16, 0, SILL / 2, 0], [length + 0.16, WALL - HEAD, 0.16, 0, (WALL + HEAD) / 2, 0], ...posts]),
      boxes([...bars, [length, 0.1, 0.03, 0, 0.05, 0.09]]),
      new PlaneGeometry(length, HEAD - SILL).translate(0, (HEAD + SILL) / 2, -0.06),
    ];
  }, [length]);
  useDispose(solid, frame, view);
  const nx = Math.sin(rot);
  const nz = Math.cos(rot);
  useFrame(({ camera }) => {
    if (group.current) group.current.visible = walk || (camera.position.x - x) * nx + (camera.position.z - z) * nz > 0;
  });
  return (
    <group ref={group} position={[x, 0, z]} rotation={[0, rot, 0]}>
      <mesh geometry={solid} receiveShadow>
        <meshStandardMaterial color={night ? "#8d93a6" : "#f1ede6"} roughness={0.92} />
      </mesh>
      <mesh geometry={frame}>
        <meshStandardMaterial color={night ? "#2c3140" : "#4b5260"} roughness={0.5} metalness={0.3} />
      </mesh>
      <mesh geometry={view}>
        {walk ? (
          <meshStandardMaterial key="glass" color="#cfe8f2" transparent opacity={0.16} roughness={0.05} depthWrite={false} side={DoubleSide} />
        ) : (
          <meshBasicMaterial key="picture" map={outside} toneMapped={false} />
        )}
      </mesh>
    </group>
  );
}

/** Frame and sign of the front door. */
function Doorway({ x, z, night, walk }: { x: number; z: number; night: boolean; walk: boolean }) {
  const group = useRef<Group>(null);
  const [frame, name] = useMemo(() => {
    const w = DOOR_WIDTH;
    const p = picture(1024, 160);
    p.draw((c, pw, ph) => paintFloorName(c, pw, ph, "AI Office HQ", "#ffffff"));
    return [
      boxes([[0.14, WALL, 0.3, -w / 2, WALL / 2, 0], [0.14, WALL, 0.3, w / 2, WALL / 2, 0], [w + 1.6, 0.62, 0.34, 0, WALL + 0.1, 0]]),
      p.texture,
    ];
  }, []);
  useDispose(frame, name);
  useFrame(({ camera }) => {
    if (group.current) group.current.visible = walk || camera.position.z < z;
  });
  return (
    <group ref={group} position={[x, 0, z]}>
      <mesh geometry={frame} castShadow>
        <meshStandardMaterial color={night ? "#20283a" : "#2b3950"} roughness={0.45} metalness={0.2} />
      </mesh>
      <mesh position={[0, WALL + 0.1, 0.175]}>
        <planeGeometry args={[3.2, 0.5]} />
        <meshBasicMaterial map={name} transparent toneMapped={false} />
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

function Carpet({ zone, weave, night, lit }: { zone: Zone; weave: Texture; night: boolean; lit: boolean }) {
  const [area, rim] = useMemo(() => [rounded(zone.w, zone.d, 0.35), rounded(zone.w + 0.1, zone.d + 0.1, 0.4)], [zone.w, zone.d]);
  const name = useMemo(() => {
    const p = picture(768, 96);
    p.draw((c, w, h) => paintFloorName(c, w, h, zone.name, "#ffffff"));
    return p.texture;
  }, [zone.name]);
  useDispose(area, rim, name);
  const base = new Color(zone.color);
  const tone = zone.id === "infrastructure"
    ? new Color("#3c4757")
    : base.clone().lerp(new Color(night ? "#444c5e" : "#a4a9b3"), 0.46);
  const wide = Math.min(zone.w - 0.4, 4.4);
  return (
    <group position={[zone.x, 0, zone.z]} rotation={[-Math.PI / 2, 0, 0]}>
      <mesh geometry={rim} position={[0, 0, 0.004]}>
        <meshStandardMaterial color={base} roughness={0.9} emissive={base} emissiveIntensity={lit ? 0.7 : 0.08} />
      </mesh>
      <mesh geometry={area} position={[0, 0, 0.008]} receiveShadow>
        <meshStandardMaterial color={tone} map={weave} roughness={0.98} />
      </mesh>
      <mesh position={[0, -zone.d / 2 + 0.33, 0.014]}>
        <planeGeometry args={[wide, wide / 8]} />
        <meshBasicMaterial map={name} transparent opacity={0.85} depthWrite={false} />
      </mesh>
    </group>
  );
}

function GlassRoom({ zone }: { zone: Zone }) {
  const [frames, glass] = useMemo(() => {
    const w = zone.w;
    const d = zone.d;
    const h = 2.2;
    const door = 1.1;
    const f: Box[] = [];
    for (const x of [-w / 2, 0, w / 2]) for (const z of [-d / 2, d / 2]) f.push([0.05, h, 0.05, x, h / 2, z]);
    for (const y of [0.03, h]) {
      for (const z of [-d / 2, d / 2]) f.push([w, 0.05, 0.05, 0, y, z]);
      f.push([0.05, 0.05, d, -w / 2, y, 0], [0.05, 0.05, d, w / 2, y, 0]);
    }
    f.push([0.05, h, 0.05, w / 2, h / 2, d / 2 - door]);
    return [
      boxes(f),
      boxes([
        [w, h, 0.02, 0, h / 2, -d / 2], [w, h, 0.02, 0, h / 2, d / 2],
        [0.02, h, d, -w / 2, h / 2, 0], [0.02, h, d - door, w / 2, h / 2, -door / 2],
      ]),
    ];
  }, [zone.w, zone.d]);
  useDispose(frames, glass);
  return (
    <group position={[zone.x, 0, zone.z]}>
      <mesh geometry={frames} castShadow>
        <meshStandardMaterial color="#343a46" roughness={0.4} metalness={0.5} />
      </mesh>
      <mesh geometry={glass} renderOrder={2}>
        <meshStandardMaterial color="#bfe3ee" transparent opacity={0.17} roughness={0.05} metalness={0.2} envMapIntensity={2} depthWrite={false} side={DoubleSide} />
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
}

export function Building({ plan, night, lit, walk }: BuildingProps) {
  const { width, depth, door } = plan;
  const left = door.x - DOOR_WIDTH / 2 + width / 2;
  const right = width - left - DOOR_WIDTH;
  const [planks, weave] = useMemo(() => {
    const p = picture(1024, 1024);
    p.draw(paintPlanks);
    const w = picture(256, 256);
    w.draw(paintWeave);
    p.texture.wrapS = p.texture.wrapT = w.texture.wrapS = w.texture.wrapT = RepeatWrapping;
    // Shape coordinates are metres, so this is the size of the pattern in metres.
    w.texture.repeat.set(1.1, 1.1);
    return [p.texture, w.texture];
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
  useDispose(planks, weave, ground);
  useDispose(outside);
  useDispose(floor);
  return (
    <group>
      <mesh position={[0, -0.16, 0]}>
        <boxGeometry args={[width + 0.34, 0.31, depth + 0.34]} />
        <meshStandardMaterial color={night ? "#343a49" : "#cfcac1"} roughness={0.9} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.33, 0]} visible={!walk}>
        <planeGeometry args={[width * 1.45, depth * 1.45]} />
        <meshBasicMaterial map={ground} transparent opacity={night ? 0.7 : 0.42} depthWrite={false} />
      </mesh>
      <mesh geometry={floor} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <meshStandardMaterial map={planks} color={night ? "#9a96a0" : "#ffffff"} roughness={0.62} envMapIntensity={0.6} />
      </mesh>
      {plan.zones.map((zone) => (
        <Carpet key={zone.id} zone={zone} weave={weave} night={night} lit={lit === zone.id} />
      ))}
      <GlassRoom zone={plan.meeting} />
      <Wall length={width} x={0} z={-depth / 2 - 0.08} rot={0} outside={outside} night={night} walk={walk} />
      <Wall length={left} x={(left - width) / 2} z={depth / 2 + 0.08} rot={Math.PI} outside={outside} night={night} walk={walk} />
      <Wall length={right} x={(width - right) / 2} z={depth / 2 + 0.08} rot={Math.PI} outside={outside} night={night} walk={walk} />
      <Doorway x={door.x} z={depth / 2 + 0.08} night={night} walk={walk} />
      <Wall length={depth} x={-width / 2 - 0.08} z={0} rot={Math.PI / 2} outside={outside} night={night} walk={walk} />
      <Wall length={depth} x={width / 2 + 0.08} z={0} rot={-Math.PI / 2} outside={outside} night={night} walk={walk} />
    </group>
  );
}
