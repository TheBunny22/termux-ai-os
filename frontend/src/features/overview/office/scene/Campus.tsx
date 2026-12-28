import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { BoxGeometry, type BufferGeometry, Color, CylinderGeometry, IcosahedronGeometry, type InstancedMesh, Matrix4, Quaternion, RepeatWrapping, type Texture, Vector3 } from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { GROUNDS, type OfficePlan } from "./layout";
import { paintFacade, paintGrass, paintPaving, picture } from "./screens";

interface Item {
  at: [number, number, number];
  scale: [number, number, number];
  turn: number;
  color: string;
}

/** Many copies of one shape in a single draw call. */
function Copies({ shape, items, glow = false, map }: { shape: BufferGeometry; items: Item[]; glow?: boolean; map?: Texture }) {
  const mesh = useRef<InstancedMesh>(null);
  useLayoutEffect(() => {
    const m = mesh.current;
    if (!m) return;
    const matrix = new Matrix4();
    const turn = new Quaternion();
    const up = new Vector3(0, 1, 0);
    items.forEach((item, i) => {
      m.setMatrixAt(i, matrix.compose(new Vector3(...item.at), turn.setFromAxisAngle(up, item.turn), new Vector3(...item.scale)));
      m.setColorAt(i, new Color(item.color));
    });
    m.instanceMatrix.needsUpdate = true;
    if (m.instanceColor) m.instanceColor.needsUpdate = true;
    m.computeBoundingSphere();
  }, [items]);
  return (
    <instancedMesh ref={mesh} args={[shape, undefined, items.length]}>
      {glow ? <meshBasicMaterial map={map ?? null} toneMapped={map !== undefined} /> : <meshStandardMaterial roughness={0.88} />}
    </instancedMesh>
  );
}

/** The grounds around the office: lawn, paths, trees, benches, lamps, a pond and the city behind. */
export function Campus({ plan, night }: { plan: OfficePlan; night: boolean }) {
  const { width, depth, door } = plan;
  const maps = useMemo(() => {
    const make = (paint: Parameters<ReturnType<typeof picture>["draw"]>[0], repeat: [number, number]) => {
      const p = picture(256, 256);
      p.draw(paint);
      p.texture.wrapS = p.texture.wrapT = RepeatWrapping;
      p.texture.repeat.set(...repeat);
      return p.texture;
    };
    return {
      grass: make(paintGrass, [44, 44]),
      ring: make(paintPaving, [width / 2, depth / 2]),
      path: make(paintPaving, [1.6, GROUNDS / 2]),
      facade: make((c, w, h) => paintFacade(c, w, h, night), [1, 1]),
    };
  }, [width, depth, night]);
  useEffect(() => () => Object.values(maps).forEach((t) => t.dispose()), [maps]);

  const shapes = useMemo(() => {
    const seat = mergeGeometries([
      new BoxGeometry(1.7, 0.07, 0.46).translate(0, 0.45, 0), new BoxGeometry(1.7, 0.36, 0.06).translate(0, 0.72, -0.22),
      new BoxGeometry(0.08, 0.45, 0.42).translate(-0.7, 0.22, 0), new BoxGeometry(0.08, 0.45, 0.42).translate(0.7, 0.22, 0),
    ]);
    return {
      trunk: new CylinderGeometry(0.09, 0.15, 1, 7).translate(0, 0.5, 0),
      crown: new IcosahedronGeometry(1, 2),
      block: new BoxGeometry(1, 1, 1).translate(0, 0.5, 0),
      seat,
      pole: new CylinderGeometry(0.035, 0.05, 1, 8).translate(0, 0.5, 0),
    };
  }, []);
  useEffect(() => () => Object.values(shapes).forEach((s) => s.dispose()), [shapes]);

  const things = useMemo(() => {
    let seed = 77;
    const next = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const w = width / 2;
    const d = depth / 2;
    const trunks: Item[] = [];
    const crowns: Item[] = [];
    const greens = night ? ["#24513a", "#1d4431", "#2c5c3b"] : ["#5fa653", "#4a9150", "#7bb85a", "#3f8549"];
    const plant = (x: number, z: number) => {
      const size = 0.85 + next() * 0.5;
      const tall = 1.5 * size;
      trunks.push({ at: [x, 0, z], scale: [size, tall + 0.5, size], turn: next() * 6, color: night ? "#40342c" : "#7a5b41" });
      for (let i = 0; i < 4; i++) {
        const r = (0.72 + next() * 0.35) * size;
        const a = next() * 6.3;
        const off = i === 0 ? 0 : 0.55 * size;
        crowns.push({ at: [x + Math.cos(a) * off, tall + 0.75 + (i === 0 ? 0.55 : next() * 0.4), z + Math.sin(a) * off], scale: [r, r * 0.88, r], turn: a, color: greens[Math.floor(next() * greens.length)]! });
      }
    };
    for (let i = 0; i < 54; i++) {
      const x = (next() * 2 - 1) * (w + GROUNDS - 1.5);
      const z = (next() * 2 - 1) * (d + GROUNDS - 1.5);
      const clear = Math.abs(x) > w + 3.6 || Math.abs(z) > d + 3.6;
      if (clear && !(z > d && Math.abs(x - door.x) < 3.4) && Math.hypot(x - door.x - 9, z - d - 8.5) > 4.6) plant(x, z);
    }
    const hedges: Item[] = [];
    const hedge = night ? "#1f4733" : "#4b8a4a";
    for (const s of [-1, 1]) {
      hedges.push({ at: [0, 0, s * (d + GROUNDS)], scale: [2 * (w + GROUNDS), 1.05, 0.8], turn: 0, color: hedge });
      hedges.push({ at: [s * (w + GROUNDS), 0, 0], scale: [0.8, 1.05, 2 * (d + GROUNDS)], turn: 0, color: hedge });
      for (const z of [d + 3.4, d + 9]) hedges.push({ at: [door.x + s * 1.75, 0, z + 1.2], scale: [0.45, 0.5, 3.2], turn: 0, color: hedge });
    }
    const benches: Item[] = [
      { at: [door.x + 9, 0, d + 4.4], scale: [1, 1, 1], turn: 0, color: "#a8764a" },
      { at: [door.x + 5.4, 0, d + 9], scale: [1, 1, 1], turn: Math.PI / 2, color: "#a8764a" },
      { at: [door.x - 4.2, 0, d + 6], scale: [1, 1, 1], turn: -Math.PI / 2, color: "#a8764a" },
    ];
    const poles: Item[] = [];
    const lights: Item[] = [];
    for (const z of [d + 2.6, d + 8, d + 13]) {
      for (const s of [-1, 1]) {
        const x = door.x + s * 2.3;
        poles.push({ at: [x, 0, z], scale: [1, 2.7, 1], turn: 0, color: "#3a4252" });
        lights.push({ at: [x, 2.85, z], scale: [0.17, 0.17, 0.17], turn: 0, color: night ? "#ffd89a" : "#fff6e2" });
      }
    }
    const city: Item[] = [];
    for (let i = 0; i < 34; i++) {
      const a = (i / 34) * Math.PI * 2;
      const far = Math.max(w, d) + GROUNDS + 20 + next() * 18;
      const tint = 0.75 + next() * 0.25;
      city.push({ at: [Math.cos(a) * far, -0.5, Math.sin(a) * far], scale: [5 + next() * 4, 4 + next() ** 2 * 17, 5 + next() * 4], turn: -a, color: `rgb(${Math.round(255 * tint)} ${Math.round(255 * tint)} ${Math.round(255 * tint)})` });
    }
    return { trunks, crowns, hedges, benches, poles, lights, city };
  }, [width, depth, door.x, night]);

  const out = depth / 2;
  const flat: [number, number, number] = [-Math.PI / 2, 0, 0];
  const pond: [number, number, number] = [door.x + 9, 0.012, out + 8.5];
  return (
    <group>
      <mesh rotation={flat} position={[0, -0.03, 0]}>
        <circleGeometry args={[120, 48]} />
        <meshStandardMaterial map={maps.grass} color={night ? "#5b7a78" : "#ffffff"} roughness={1} />
      </mesh>
      <mesh rotation={flat} position={[0, -0.018, 0]}>
        <planeGeometry args={[width + 5, depth + 5]} />
        <meshStandardMaterial map={maps.ring} color={night ? "#7a8194" : "#ffffff"} roughness={0.95} />
      </mesh>
      <mesh rotation={flat} position={[door.x, -0.01, out + GROUNDS / 2]}>
        <planeGeometry args={[3, GROUNDS]} />
        <meshStandardMaterial map={maps.path} color={night ? "#7a8194" : "#ffffff"} roughness={0.95} />
      </mesh>
      <mesh rotation={flat} position={[pond[0], -0.004, pond[2]]}>
        <circleGeometry args={[3.3, 40]} />
        <meshStandardMaterial color={night ? "#6b7285" : "#d9d3c6"} roughness={0.9} />
      </mesh>
      <mesh rotation={flat} position={pond}>
        <circleGeometry args={[2.8, 40]} />
        <meshStandardMaterial color={night ? "#1d3d66" : "#58a9cf"} roughness={0.08} metalness={0.25} envMapIntensity={1.6} />
      </mesh>
      <Copies shape={shapes.trunk} items={things.trunks} />
      <Copies shape={shapes.crown} items={things.crowns} />
      <Copies shape={shapes.block} items={things.hedges} />
      <Copies shape={shapes.seat} items={things.benches} />
      <Copies shape={shapes.pole} items={things.poles} />
      <Copies shape={shapes.crown} items={things.lights} glow />
      <Copies shape={shapes.block} items={things.city} glow map={maps.facade} />
    </group>
  );
}
