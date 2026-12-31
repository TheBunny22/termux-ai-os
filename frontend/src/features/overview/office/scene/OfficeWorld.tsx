/** The 3D office. It only draws: every state comes in through the props. */
import { Canvas, useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState, type RefObject } from "react";
import {
  ACESFilmicToneMapping, type BufferGeometry, CatmullRomCurve3, Color, Fog, type DirectionalLight, type Mesh, type MeshBasicMaterial, type Sprite,
  PerspectiveCamera, PMREMGenerator, QuadraticBezierCurve3, SRGBColorSpace, type Texture, TubeGeometry, Vector3,
} from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import {
  isBusy, isOpenCall, stationOf, type FeedEntry, type Handoff, type OfficeAgentView, type StationId, type ToolCall,
} from "../officeModel";
import { furnish, loadOfficeAssets, single, type OfficeAssets } from "./assets";
import { behaviourOf } from "./behaviour";
import { Building } from "./Building";
import { planOffice, turned, type OfficePlan } from "./layout";
import { Campus } from "./Campus";
import { Contact } from "./Contact";
import { DepthRender } from "./Depth";
import { Person } from "./Person";
import { Visitor, type StickState } from "./Visitor";
import { paintBoard, paintCall, paintLog, paintRack, paintStation, paintWork, picture, STATION_COLOR, type Picture } from "./screens";
import { makeSurface } from "./surface";

export type Quality = "low" | "balanced" | "high";

const QUALITY: Record<Quality, { dpr: number; fps: number; shadow: number; lamps: boolean; antialias: boolean }> = {
  low: { dpr: 1, fps: 20, shadow: 1024, lamps: false, antialias: false },
  balanced: { dpr: 1.75, fps: 30, shadow: 2048, lamps: true, antialias: true },
  high: { dpr: 2.5, fps: 60, shadow: 4096, lamps: true, antialias: true },
};

export interface StationView {
  id: StationId;
  tools: string[];
  /** The tool that runs right now. */
  active: string | null;
  /** How the latest call at this station ended. */
  last: string | null;
}

export interface RackView {
  id: string;
  name: string;
  status: string;
  color: string;
  active: boolean;
}

export type CameraOrder = { n: number; to: "all" | "in" | "out" | string };

export interface OfficeWorldProps {
  views: OfficeAgentView[];
  stations: StationView[];
  racks: RackView[];
  handoffs: Handoff[];
  calls: ToolCall[];
  /** Calls whose card has finished its way, kept outside so that a new canvas does not repeat them. */
  played: Set<string>;
  feed: FeedEntry[];
  live: boolean;
  waiting: number;
  selected: string;
  /** Zone or agent id that the filter points out. */
  lit: string;
  onSelect: (key: string) => void;
  moving: boolean;
  quality: Quality;
  night: boolean;
  showLinks: boolean;
  fullscreen: boolean;
  /** Part of the height that a panel covers from below. */
  covered: number;
  camera: CameraOrder;
  /** Places of the name tags, shared with the HTML layer above the scene. */
  anchors: Map<string, Vector3>;
  tags: RefObject<HTMLDivElement | null>;
  onReady: () => void;
  /** The person moved the camera by hand. */
  onCameraTouch: () => void;
  /** The person walks through the office with a character of their own. */
  walk: boolean;
  firstPerson: boolean;
  stick: RefObject<StickState>;
  /** Agent the visitor talks to right now. */
  talk: string;
  /** Agent or room the visitor stands next to, or an empty string. */
  onNear: (key: string) => void;
}

const tap = (act: () => void) => (e: ThreeEvent<MouseEvent>) => {
  e.stopPropagation();
  if (e.delta < 8) act();
};

/* ── Frame loop ──────────────────────────────────────────────────────────── */

/** Draws only as often as needed, never while hidden, and lowers the resolution on slow phones. */
function FrameLoop({ fps, moving, busyCamera }: { fps: number; moving: boolean; busyCamera: RefObject<number> }) {
  const advance = useThree((s) => s.advance);
  const canvas = useThree((s) => s.gl.domElement);
  const setDpr = useThree((s) => s.setDpr);
  const dpr = useThree((s) => s.viewport.dpr);
  const sharp = useRef(dpr);
  useEffect(() => {
    let frame = 0;
    let last = 0;
    let onScreen = true;
    let slow = 0;
    const tick = (t: number) => {
      frame = requestAnimationFrame(tick);
      const wanted = t < busyCamera.current ? Math.max(fps, 45) : moving ? fps : 4;
      const gap = t - last;
      if (gap < 1000 / wanted - 4) return;
      last = t;
      const begin = performance.now();
      advance(t / 1000);
      if (gap > 1000 || !moving) return;
      slow = gap > 1700 / wanted || performance.now() - begin > 30 ? slow + 1 : Math.max(0, slow - 0.5);
      if (slow > 45 && sharp.current > 0.75) {
        slow = 0;
        sharp.current = Math.max(0.75, sharp.current * 0.8);
        setDpr(sharp.current);
      }
    };
    const update = () => {
      cancelAnimationFrame(frame);
      if (onScreen && !document.hidden) frame = requestAnimationFrame(tick);
    };
    const seen = new IntersectionObserver(([entry]) => {
      onScreen = entry?.isIntersecting ?? true;
      update();
    });
    seen.observe(canvas);
    document.addEventListener("visibilitychange", update);
    update();
    return () => {
      cancelAnimationFrame(frame);
      seen.disconnect();
      document.removeEventListener("visibilitychange", update);
    };
  }, [advance, canvas, setDpr, fps, moving, busyCamera]);
  return null;
}

/* ── Camera ──────────────────────────────────────────────────────────────── */


function overview(plan: OfficePlan, camera: PerspectiveCamera): { position: Vector3; target: Vector3 } {
  const upright = camera.aspect < 1;
  const AZIMUTH = upright ? 0.3 : 0.6;
  const HEIGHT_ANGLE = upright ? 0.76 : 0.57;
  const target = new Vector3(0, 0.4, 0);
  const dir = new Vector3(Math.sin(AZIMUTH) * Math.cos(HEIGHT_ANGLE), Math.sin(HEIGHT_ANGLE), Math.cos(AZIMUTH) * Math.cos(HEIGHT_ANGLE));
  const probe = camera.clone();
  const corners = [-1, 1].flatMap((x) => [-1, 1].flatMap((z) => [0, 2.4].map((y) => new Vector3((x * plan.width) / 2, z > 0 && x > 0 ? 0 : y, (z * plan.depth) / 2))));
  const look = (distance: number) => {
    probe.position.copy(target).addScaledVector(dir, distance);
    probe.lookAt(target);
    probe.updateMatrixWorld();
    const seen = corners.map((c) => c.clone().project(probe));
    const xs = seen.map((p) => p.x);
    const ys = seen.map((p) => p.y);
    return { left: Math.min(...xs), right: Math.max(...xs), bottom: Math.min(...ys), top: Math.max(...ys) };
  };
  // The task bar covers the lower edge, so the office stays above it.
  let high = 160;
  const reach = Math.tan((camera.fov * Math.PI) / 360);
  for (let round = 0; round < 5; round++) {
    let low = 4;
    high = 160;
    for (let i = 0; i < 20; i++) {
      const mid = (low + high) / 2;
      const { left, right, bottom, top } = look(mid);
      if (right - left < (upright ? 2.04 : 1.94) && top - bottom < 1.56) high = mid;
      else low = mid;
    }
    // Centre what is visible: a building seen at an angle is not centred on its middle.
    const { left, right, bottom, top } = look(high);
    const side = ((left + right) / 2) * reach * camera.aspect * high;
    const rise = (((bottom + top) / 2 + (upright ? 0.06 : -0.07)) * reach * high) / Math.sin(HEIGHT_ANGLE);
    target.x += Math.cos(AZIMUTH) * side - Math.sin(AZIMUTH) * rise;
    target.z += -Math.sin(AZIMUTH) * side - Math.cos(AZIMUTH) * rise;
  }
  return { position: target.clone().addScaledVector(dir, high), target };
}

interface RigProps {
  plan: OfficePlan;
  order: CameraOrder;
  goals: ReadonlyMap<string, { x: number; z: number }>;
  covered: number;
  fullscreen: boolean;
  busyCamera: RefObject<number>;
  smooth: boolean;
  onTouch: () => void;
}

function CameraRig({ plan, order, goals, covered, fullscreen, busyCamera, smooth, onTouch }: RigProps) {
  const camera = useThree((s) => s.camera) as PerspectiveCamera;
  const canvas = useThree((s) => s.gl.domElement);
  const size = useThree((s) => s.size);
  const controls = useRef<OrbitControls | null>(null);
  const flight = useRef<{ from: [Vector3, Vector3]; to: [Vector3, Vector3]; t: number } | null>(null);
  const touched = useRef(false);

  const touch = useRef(onTouch);
  useEffect(() => {
    touch.current = onTouch;
  }, [onTouch]);

  useEffect(() => {
    const c = new OrbitControls(camera, canvas);
    c.enableDamping = true;
    c.dampingFactor = 0.09;
    c.minPolarAngle = 0.15;
    c.maxPolarAngle = 1.42;
    c.minDistance = 2.6;
    c.zoomToCursor = true;
    c.rotateSpeed = 0.7;
    const wake = () => {
      busyCamera.current = performance.now() + 900;
    };
    c.addEventListener("change", wake);
    c.addEventListener("start", () => {
      flight.current = null;
      touched.current = true;
      touch.current();
      wake();
    });
    controls.current = c;
    return () => c.dispose();
  }, [camera, canvas, busyCamera]);

  useEffect(() => {
    // Inside the page a vertical swipe scrolls on; in fullscreen every gesture moves the camera.
    canvas.style.touchAction = fullscreen ? "none" : "pan-y";
    if (controls.current) controls.current.enableZoom = true;
  }, [canvas, fullscreen]);

  const fly = (position: Vector3, target: Vector3) => {
    const c = controls.current;
    if (!c) return;
    if (smooth && c.target.lengthSq() + camera.position.lengthSq() > 0) {
      flight.current = { from: [camera.position.clone(), c.target.clone()], to: [position, target], t: 0 };
      busyCamera.current = performance.now() + 1400;
    } else {
      camera.position.copy(position);
      c.target.copy(target);
      c.update();
    }
  };

  // A new floor plan or window size shows the whole office again, unless the person chose a view.
  useEffect(() => {
    const c = controls.current;
    if (!c) return;
    const all = overview(plan, camera);
    c.maxDistance = all.position.distanceTo(all.target) * 1.35;
    if (touched.current) return;
    camera.position.copy(all.position);
    c.target.copy(all.target);
    c.update();
    busyCamera.current = performance.now() + 300;
  }, [plan, camera, size.width, size.height, busyCamera]);

  const done = useRef(order.n);
  useEffect(() => {
    const c = controls.current;
    if (!c || done.current === order.n) return;
    done.current = order.n;
    if (order.to === "all") {
      touched.current = false;
      const all = overview(plan, camera);
      fly(all.position, all.target);
      return;
    }
    touched.current = true;
    const back = camera.position.clone().sub(c.target);
    if (order.to === "in" || order.to === "out") {
      back.multiplyScalar(order.to === "in" ? 0.72 : 1.38).clampLength(c.minDistance, c.maxDistance);
      fly(c.target.clone().add(back), c.target.clone());
      return;
    }
    const [who, station] = order.to.split("@");
    if (station) {
      // Show the desk and the tool station together. On an upright screen the desk is in front.
      const a = goals.get(who!);
      const b = plan.kiosks.find((k) => k.id === station);
      if (!a || !b) return;
      const target = new Vector3((a.x + b.x) / 2, 0.8, (a.z + b.z) / 2);
      const span = Math.hypot(a.x - b.x, a.z - b.z);
      const upright = size.width < size.height;
      const dir = upright ? new Vector3((a.x - b.x) / span, 0.9, (a.z - b.z) / span + 0.25) : back.normalize();
      if (!upright) dir.y = Math.min(0.8, Math.max(0.55, dir.y));
      dir.normalize();
      const far = upright ? 7 + span * 1.5 : 5 + span * 1.45;
      if (size.width < 900) target.y -= covered * far * 0.22;
      fly(target.clone().addScaledVector(dir, Math.min(far, c.maxDistance)), target);
      return;
    }
    const zone = plan.zones.find((z) => z.id === order.to);
    // Where a person is going, not where they happen to be on the way.
    const anchor = goals.get(order.to);
    if (!zone && !anchor) return;
    const target = zone ? new Vector3(zone.x, 0.5, zone.z) : new Vector3(anchor!.x, 0.95, anchor!.z);
    const far = (zone ? 5.6 + Math.max(zone.w, zone.d) * 0.85 : 5.8) * (size.width < size.height ? 1.4 : 1);
    const dir = back.normalize();
    dir.y = Math.min(0.62, Math.max(0.42, dir.y));
    dir.normalize();
    // Lift the subject into the part of the picture that no panel covers.
    if (size.width < 900) target.y -= covered * far * 0.22;
    else target.addScaledVector(new Vector3(dir.z, 0, -dir.x).normalize(), covered * far * 0.3);
    fly(target.clone().addScaledVector(dir, far), target);
    // Only a new order moves the camera, not every change of what it depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [order]);

  useFrame((_, delta) => {
    const c = controls.current;
    if (!c) return;
    const f = flight.current;
    if (f) {
      f.t = Math.min(1, f.t + Math.min(delta, 0.08) / 0.9);
      const k = f.t * f.t * (3 - 2 * f.t);
      camera.position.lerpVectors(f.from[0], f.to[0], k);
      c.target.lerpVectors(f.from[1], f.to[1], k);
      if (f.t >= 1) flight.current = null;
      else busyCamera.current = performance.now() + 300;
    }
    c.target.x = Math.max(-plan.width / 2, Math.min(plan.width / 2, c.target.x));
    c.target.z = Math.max(-plan.depth / 2, Math.min(plan.depth / 2, c.target.z));
    c.update();
  });
  return null;
}

/* ── Name tags ───────────────────────────────────────────────────────────── */

/** Moves the HTML name tags along and shrinks a tag to a dot where two would overlap. */
function Tags({ layer, anchors, reach }: { layer: RefObject<HTMLDivElement | null>; anchors: Map<string, Vector3>; reach: number }) {
  const point = useMemo(() => new Vector3(), []);
  const beat = useRef(0);
  useFrame(({ camera, size }) => {
    const box = layer.current;
    if (!box) return;
    const items: Array<{ el: HTMLElement; x: number; y: number; rank: number }> = [];
    for (const el of Array.from(box.children) as HTMLElement[]) {
      const anchor = anchors.get(el.dataset.anchor ?? "");
      if (!anchor) {
        el.style.visibility = "hidden";
        continue;
      }
      const near = camera.position.distanceTo(anchor) < reach;
      point.copy(anchor).project(camera);
      const x = ((point.x + 1) / 2) * size.width;
      const y = ((1 - point.y) / 2) * size.height;
      const inside = near && point.z < 1 && x > -20 && x < size.width + 20 && y > 0 && y < size.height + 20;
      el.style.visibility = inside ? "visible" : "hidden";
      el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, -100%)`;
      if (inside && !el.dataset.bubble) items.push({ el, x, y, rank: Number(el.dataset.rank ?? 0) });
    }
    beat.current += 1;
    if (beat.current % 10 !== 1) return;
    const taken: Array<[number, number, number, number]> = [];
    items.sort((a, b) => b.rank - a.rank || b.y - a.y);
    for (const { el, x, y } of items) {
      const w = Number(el.dataset.wide ?? 0) || 90;
      const spot: [number, number, number, number] = [x - w / 2 - 2, y - 26, x + w / 2 + 2, y];
      const hit = taken.some((t) => spot[0] < t[2] && spot[2] > t[0] && spot[1] < t[3] && spot[3] > t[1]);
      el.classList.toggle("hq-tag-dot", hit);
      if (!hit) {
        el.dataset.wide = String(el.offsetWidth);
        taken.push(spot);
      }
    }
  });
  return null;
}

/* ── Light ───────────────────────────────────────────────────────────────── */

function Lights({ plan, night, quality, still, walk }: { plan: OfficePlan; night: boolean; quality: Quality; still: unknown; walk: boolean }) {
  const gl = useThree((s) => s.gl);
  const scene = useThree((s) => s.scene);
  const sun = useRef<DirectionalLight>(null);
  const reach = Math.max(plan.width, plan.depth) / 2 + 2;
  const { shadow, lamps } = QUALITY[quality];

  useEffect(() => {
    const maker = new PMREMGenerator(gl);
    const room = maker.fromScene(new RoomEnvironment(), 0.04);
    scene.environment = room.texture;
    maker.dispose();
    return () => {
      scene.environment = null;
      room.dispose();
    };
  }, [gl, scene]);

  useEffect(() => {
    scene.environmentIntensity = night ? 0.3 : 0.42;
    const sky = walk ? (night ? "#131c36" : "#c3dcec") : night ? "#0d121d" : "#dbe4ec";
    scene.background = new Color(sky);
    scene.fog = walk ? new Fog(sky, 28, 92) : null;
  }, [scene, night, walk]);

  // Furniture stands still, so its shadow is drawn once. Only the high level follows the people.
  useEffect(() => {
    gl.shadowMap.autoUpdate = quality === "high";
    gl.shadowMap.needsUpdate = true;
    const box = sun.current?.shadow.camera;
    if (!box) return;
    box.left = box.bottom = -reach;
    box.right = box.top = reach;
    box.near = 1;
    box.far = 70;
    box.updateProjectionMatrix();
  }, [gl, quality, reach, night, still, walk]);

  const lead = [...plan.seats.values()].find((s) => s.department === "orchestration");
  return (
    <>
      <hemisphereLight args={night ? ["#8492bd", "#3a3640", 0.85] : ["#dcecff", "#77716a", 0.8]} />
      <directionalLight
        ref={sun}
        position={[-17, 19, 10]}
        color={night ? "#8fa6e6" : "#fff1dc"}
        intensity={night ? 0.55 : 2.3}
        castShadow
        shadow-mapSize={[shadow, shadow]}
        shadow-bias={-0.0004}
        shadow-normalBias={0.03}
        shadow-radius={2.6}
      />
      {night && lamps ? (
        <>
          <pointLight position={[plan.meeting.x, 2, plan.meeting.z]} color="#ffc887" intensity={14} distance={9} decay={1.8} />
          <pointLight position={[plan.approval.x, 2.6, plan.approval.z - 1.2]} color="#ffca8a" intensity={16} distance={10} decay={1.8} />
          {lead ? <pointLight position={[lead.x, 3, lead.z + 1]} color="#ffd9a8" intensity={16} distance={11} decay={1.8} /> : null}
        </>
      ) : null}
    </>
  );
}

/* ── Things that show live data ──────────────────────────────────────────── */

function usePicture(w: number, h: number): Picture {
  const p = useMemo(() => picture(w, h), [w, h]);
  useEffect(() => () => p.texture.dispose(), [p]);
  return p;
}

function Screen({ map, size, position, rotation }: { map: Texture; size: [number, number]; position: [number, number, number]; rotation: [number, number, number] }) {
  return (
    <mesh position={position} rotation={rotation}>
      <planeGeometry args={size} />
      <meshBasicMaterial map={map} toneMapped={false} />
    </mesh>
  );
}

function DeskScreens({ view, plan, feed, moving }: { view: OfficeAgentView; plan: OfficePlan; feed: FeedEntry[]; moving: boolean }) {
  const seat = plan.seats.get(view.agent.agent_id);
  const work = usePicture(512, 288);
  const log = usePicture(512, 288);
  const beat = useRef(0);
  const next = useRef(0);
  useEffect(() => work.draw((c, w, h) => paintWork(c, w, h, view, beat.current)), [work, view]);
  useEffect(() => log.draw((c, w, h) => paintLog(c, w, h, view, feed)), [log, view, feed]);
  useFrame(({ clock }) => {
    if (!moving || !isBusy(view.activity) || view.activity === "approval" || clock.elapsedTime < next.current) return;
    next.current = clock.elapsedTime + 0.6;
    beat.current += 1;
    work.draw((c, w, h) => paintWork(c, w, h, view, beat.current));
  });
  if (!seat) return null;
  return (
    <group position={[seat.x, 0, seat.z]} rotation={[0, seat.rot, 0]}>
      {seat.wide ? (
        <>
          <Screen map={work.texture} size={[0.52, 0.375]} position={[0.2, 1.113, 0.918]} rotation={[0, Math.PI, 0]} />
          <Screen map={log.texture} size={[0.395, 0.375]} position={[-0.262, 1.113, 0.918]} rotation={[0, Math.PI, 0]} />
        </>
      ) : (
        <>
          <Screen map={work.texture} size={[0.6, 0.34]} position={[-0.32, 1.083, 0.898]} rotation={[0, Math.PI + 0.16, 0]} />
          <Screen map={log.texture} size={[0.6, 0.34]} position={[0.32, 1.083, 0.898]} rotation={[0, Math.PI - 0.16, 0]} />
        </>
      )}
    </group>
  );
}

function TeamBoard({ plan, views, live }: { plan: OfficePlan; views: OfficeAgentView[]; live: boolean }) {
  const p = usePicture(1024, 576);
  useEffect(() => p.draw((c, w, h) => paintBoard(c, w, h, views, live)), [p, views, live]);
  const at = turned(plan.board, 0, 0.008);
  return plan.board.y ? <Screen map={p.texture} size={[2.26, 1.24]} position={[at.x, plan.board.y, at.z]} rotation={[0, plan.board.rot, 0]} /> : null;
}

function Kiosk({ spot, station, onSelect }: { spot: OfficePlan["kiosks"][number]; station: StationView; onSelect: () => void }) {
  const p = usePicture(512, 320);
  const { id, active, last } = station;
  const list = station.tools.join("\n");
  useEffect(() => p.draw((c, w, h) => paintStation(c, w, h, id, list.split("\n"), active, last)), [p, id, list, active, last]);
  return (
    <group position={[spot.x, 0, spot.z]}>
      <Screen map={p.texture} size={[0.67, 0.43]} position={[0, 1.32, -0.079]} rotation={[0, 0, 0]} />
      {active ? (
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.022, 0]}>
          <ringGeometry args={[0.56, 0.64, 40]} />
          <meshBasicMaterial color={STATION_COLOR[id]} toneMapped={false} />
        </mesh>
      ) : null}
      <mesh position={[0, 0.8, 0]} onClick={tap(onSelect)}>
        <boxGeometry args={[1, 1.7, 0.9]} />
        <meshBasicMaterial transparent opacity={0} depthWrite={false} colorWrite={false} />
      </mesh>
    </group>
  );
}

function Rack({ spot, rack, onSelect }: { spot: OfficePlan["racks"][number]; rack: RackView; onSelect: () => void }) {
  const p = usePicture(320, 120);
  const glow = useRef<MeshBasicMaterial>(null);
  const { name, status, color, active } = rack;
  useEffect(() => p.draw((c, w, h) => paintRack(c, w, h, name, status, color)), [p, name, status, color]);
  useFrame(({ clock }) => {
    if (glow.current) glow.current.opacity = active ? 0.65 + 0.35 * Math.sin(clock.elapsedTime * 7) : 0.9;
  });
  return (
    <group position={[spot.x, 0, spot.z]}>
      <Screen map={p.texture} size={[0.86, 0.3225]} position={[0, 2.24, 0.3]} rotation={[-0.12, 0, 0]} />
      <mesh position={[-0.345, 1.05, 0.4475]}>
        <planeGeometry args={[0.016, 1.8]} />
        <meshBasicMaterial ref={glow} color={color} transparent toneMapped={false} />
      </mesh>
      <mesh position={[0, 1.2, 0]} onClick={tap(onSelect)}>
        <boxGeometry args={[0.95, 2.4, 1]} />
        <meshBasicMaterial transparent opacity={0} depthWrite={false} colorWrite={false} />
      </mesh>
    </group>
  );
}

function Beacon({ plan, geometry, waiting, onSelect }: { plan: OfficePlan; geometry: BufferGeometry; waiting: number; onSelect: () => void }) {
  const lamp = useRef<Mesh>(null);
  const { x, z } = plan.approval;
  useFrame(({ clock }) => {
    if (lamp.current) (lamp.current.material as MeshBasicMaterial).color.setScalar(waiting ? 1.05 + 0.35 * Math.sin(clock.elapsedTime * 5) : 0.42);
  });
  return (
    <group position={[x, 0, z]}>
      <mesh ref={lamp} geometry={geometry} position={[0.5, 1.075, 0.02]} scale={1.25}>
        <meshBasicMaterial vertexColors />
      </mesh>
      <mesh position={[0, 0.6, -0.25]} onClick={tap(onSelect)}>
        <boxGeometry args={[2.9, 1.2, 1]} />
        <meshBasicMaterial transparent opacity={0} depthWrite={false} colorWrite={false} />
      </mesh>
    </group>
  );
}

interface LinkProps {
  from: [number, number, number];
  to: [number, number, number];
  color: string;
  moving: boolean;
}

/** An arc between two places that work together right now. */
function Link({ from: [ax, ay, az], to: [bx, by, bz], color, moving }: LinkProps) {
  const [curve, tube] = useMemo(() => {
    const a = new Vector3(ax, ay, az);
    const b = new Vector3(bx, by, bz);
    const mid = a.clone().lerp(b, 0.5);
    mid.y = Math.max(ay, by) + 0.9 + a.distanceTo(b) * 0.14;
    const arc = new QuadraticBezierCurve3(a, mid, b);
    return [arc, new TubeGeometry(new CatmullRomCurve3(arc.getPoints(20)), 40, 0.013, 6)];
  }, [ax, ay, az, bx, by, bz]);
  useEffect(() => () => tube.dispose(), [tube]);
  const dots = useRef<Array<Mesh | null>>([]);
  useFrame(({ clock }) => {
    dots.current.forEach((dot, i) => dot && curve.getPoint(moving ? (clock.elapsedTime * 0.42 + i / 3) % 1 : (i + 0.5) / 3, dot.position));
  });
  return (
    <group>
      <mesh geometry={tube}>
        <meshBasicMaterial color={color} transparent opacity={0.55} depthWrite={false} toneMapped={false} />
      </mesh>
      {[0, 1, 2].map((i) => (
        <mesh key={i} ref={(m) => { dots.current[i] = m; }}>
          <sphereGeometry args={[0.05, 12, 10]} />
          <meshBasicMaterial color={color} toneMapped={false} />
        </mesh>
      ))}
    </group>
  );
}

const CARD_SPEED = 0.85;
const CARD_REST = 1.1;

interface CallCardProps {
  /** Cards of calls that run side by side hang above each other. */
  row: number;
  call: ToolCall;
  desk: { x: number; z: number };
  kiosk: { x: number; z: number };
  approval: { x: number; z: number };
  moving: boolean;
  played: Set<string>;
}

/**
 * A real tool call as a card: it goes to the station, stays while the tool runs and brings the
 * result back. A call that waits for approval goes to the approval desk first. Quick calls still
 * travel the whole way, so the card can arrive a moment after the tool has finished.
 */
function CallCard({ row, call, desk, kiosk, approval, moving, played }: CallCardProps) {
  const sprite = useRef<Sprite>(null);
  const p = usePicture(640, 168);
  useEffect(() => p.draw((c, w, h) => paintCall(c, w, h, call)), [p, call]);
  const trip = useRef({ from: new Vector3(desk.x, 1.5, desk.z), to: new Vector3(), at: "desk", t: 1, rest: 0 });
  const point = useMemo(() => new Vector3(), []);
  useFrame(({ camera, size }, rawDelta) => {
    const s = sprite.current;
    if (!s) return;
    if (played.has(call.id)) {
      s.visible = false;
      return;
    }
    const delta = Math.min(rawDelta, 0.1);
    const way = trip.current;
    const open = isOpenCall(call);
    // Where the card belongs now. A finished call first shows its result at the station.
    const goal = call.status === "waiting" ? "approval" : open || way.rest < CARD_REST ? (call.status === "skipped" ? way.at : "kiosk") : "home";
    if (way.t >= 1 && goal !== way.at) {
      if (way.at !== "desk") way.from.copy(way.to);
      way.at = goal;
      way.t = moving ? 0 : 1;
      if (goal === "approval") way.to.set(approval.x, 1.95, approval.z);
      else if (goal === "kiosk") way.to.set(kiosk.x, 2.0, kiosk.z + 0.1);
      else way.to.set(desk.x, 1.6, desk.z);
    }
    if (way.t < 1) way.t = Math.min(1, way.t + delta * CARD_SPEED);
    else if (!open) way.rest += delta;
    const k = way.t * way.t * (3 - 2 * way.t);
    point.lerpVectors(way.from, way.at === "desk" ? way.from : way.to, k);
    point.y += Math.sin(k * Math.PI) * 1.1;
    s.position.copy(point);
    const leaving = way.at === "home" && way.t > 0.85 ? (1 - way.t) / 0.15 : 1;
    // About as wide on the screen from near and far, so that it can always be read.
    const pixel = (2 * Math.tan(((camera as PerspectiveCamera).fov * Math.PI) / 360) * camera.position.distanceTo(point)) / size.height;
    const wide = Math.max(1.1, pixel * (size.width < 900 ? 150 : 164)) * leaving + 0.001;
    // Waiting cards hang above the name tags of the people who queue there.
    s.position.y += row * wide * 0.3 + (call.status === "waiting" ? pixel * 64 : 0);
    s.scale.set(wide, (wide * 168) / 640, 1);
    s.visible = true;
    if (way.at === "home" && way.t >= 1) played.add(call.id);
    if (call.status === "skipped" && way.at === "desk" && way.rest >= CARD_REST) played.add(call.id);
  });
  return (
    <sprite ref={sprite} visible={false} renderOrder={5}>
      <spriteMaterial map={p.texture} transparent depthTest={false} depthWrite={false} toneMapped={false} />
    </sprite>
  );
}

/* ── Scene ───────────────────────────────────────────────────────────────── */

function softShadow(): Texture {
  const p = picture(64, 64);
  p.draw((c) => {
    const g = c.createRadialGradient(32, 32, 4, 32, 32, 31);
    g.addColorStop(0, "rgba(20,16,12,0.85)");
    g.addColorStop(1, "rgba(20,16,12,0)");
    c.fillStyle = g;
    c.fillRect(0, 0, 64, 64);
  });
  return p.texture;
}

function Scene(props: OfficeWorldProps & { assets: OfficeAssets }) {
  const { views, stations, racks, handoffs, assets, anchors, moving, quality, night, onSelect, walk } = props;
  const visitor = useRef<Vector3 | null>(null);
  // The plan changes only with the people, stations and providers, not with their activity.
  const narrow = useThree((s) => s.size.width < s.size.height * 0.95);
  const key = JSON.stringify([views.map((v) => [v.agent.agent_id, v.department]), stations.map((s) => s.id), racks.map((r) => r.id)]);
  const plan = useMemo(() => {
    const [a, s, p] = JSON.parse(key) as [Array<[string, OfficeAgentView["department"]]>, StationId[], string[]];
    return planOffice({ agents: a.map(([id, department]) => ({ id, department })), stations: s, providers: p, narrow });
  }, [key, narrow]);
  const things = useMemo(() => furnish(assets, plan.placements), [assets, plan]);
  const extra = useMemo(
    () => ({ document: single(assets, "prop_tablet"), folder: single(assets, "folder"), beacon: single(assets, "lamp_beacon"), shadow: softShadow() }),
    [assets],
  );
  const skin = useMemo(() => {
    const detail = quality !== "low";
    return { still: makeSurface({ local: true, detail }), body: makeSurface({ local: false, detail }) };
  }, [quality]);
  useEffect(() => () => Object.values(skin).forEach((m) => m.dispose()), [skin]);
  useEffect(() => () => Object.values(things).forEach((g) => g.dispose()), [things]);
  useEffect(() => () => Object.values(extra).forEach((g) => g.dispose()), [extra]);
  const busyCamera = useRef(0);

  useMemo(() => {
    const keep = new Set(views.map((v) => v.agent.agent_id).concat("room:approvals", "room:tools", "room:providers"));
    for (const id of anchors.keys()) if (!keep.has(id)) anchors.delete(id);
    for (const [id, seat] of plan.seats) if (!anchors.has(id)) anchors.set(id, new Vector3(seat.x, 0, seat.z));
    const middle = (list: ReadonlyArray<{ x: number; z: number }>, y: number) =>
      list.length ? new Vector3(list.reduce((n, i) => n + i.x, 0) / list.length, y, list.reduce((n, i) => n + i.z, 0) / list.length) : null;
    anchors.set("room:approvals", new Vector3(plan.approval.x, 0.35, plan.approval.z + 0.5));
    const tools = middle(plan.kiosks, 0.2);
    if (tools) tools.z = Math.max(...plan.kiosks.map((k) => k.z)) + 0.9;
    const models = middle(plan.racks, 2.9);
    if (tools) anchors.set("room:tools", tools);
    if (models) anchors.set("room:providers", models);
  }, [anchors, plan, views]);

  const { onReady } = props;
  const shown = useRef(false);
  useFrame(() => {
    if (shown.current) return;
    shown.current = true;
    onReady();
  });

  const goals = new Map(views.flatMap((v) => {
    const spot = behaviourOf(v, views, handoffs, plan)?.spot;
    return spot ? [[v.agent.agent_id, spot] as const] : [];
  }));
  const cast = quality === "high";
  return (
    <>
      <FrameLoop fps={walk ? Math.max(30, QUALITY[quality].fps) : QUALITY[quality].fps} moving={moving || walk} busyCamera={busyCamera} />
      {walk ? (
        <Visitor
          plan={plan} assets={assets} shadow={extra.shadow} anchors={anchors} goals={goals} order={props.camera} stick={props.stick}
          talk={props.talk} firstPerson={props.firstPerson} place={visitor} onNear={props.onNear} castShadow={cast} surface={skin.body}
        />
      ) : (
        <CameraRig plan={plan} order={props.camera} goals={goals} covered={props.covered} fullscreen={props.fullscreen} busyCamera={busyCamera} smooth={moving} onTouch={props.onCameraTouch} />
      )}
      <Lights plan={plan} night={night} quality={quality} still={things} walk={walk} />
      <Building plan={plan} night={night} lit={props.lit} surface={skin.still} walk={walk} />
      {walk ? <Campus plan={plan} night={night} /> : null}
      <mesh geometry={things.solid} material={skin.still} castShadow receiveShadow />
      <Contact plan={plan} night={night} />
      {quality === "high" ? <DepthRender /> : null}
      <mesh geometry={things.glow}>
        <meshBasicMaterial vertexColors toneMapped={false} />
      </mesh>
      {views.map((view, i) => {
        const id = view.agent.agent_id;
        const behaviour = behaviourOf(view, views, handoffs, plan);
        const anchor = anchors.get(id);
        return behaviour && anchor ? (
          <group key={id}>
            <Person
              view={view} index={i} behaviour={behaviour} plan={plan} assets={assets} props={extra} shadow={extra.shadow}
              moving={moving} castShadow={cast} selected={props.selected === id} anchor={anchor} onSelect={() => onSelect(id)} visitor={visitor} surface={skin.body}
            />
            <DeskScreens view={view} plan={plan} feed={props.feed} moving={moving} />
          </group>
        ) : null;
      })}
      <TeamBoard plan={plan} views={views} live={props.live} />
      {plan.kiosks.map((spot) => {
        const station = stations.find((s) => s.id === spot.id);
        return station ? <Kiosk key={spot.id} spot={spot} station={station} onSelect={() => onSelect("room:tools")} /> : null;
      })}
      {plan.racks.map((spot) => {
        const rack = racks.find((r) => r.id === spot.id);
        return rack ? <Rack key={spot.id} spot={spot} rack={rack} onSelect={() => onSelect("room:providers")} /> : null;
      })}
      <Beacon plan={plan} geometry={extra.beacon} waiting={props.waiting} onSelect={() => onSelect("room:approvals")} />
      {props.calls.filter((call) => !props.played.has(call.id)).map((call, i, list) => {
        const seat = plan.seats.get(call.agentId);
        const home = stations.find((s) => s.tools.includes(call.tool))?.id ?? stationOf(call.tool);
        const kiosk = plan.kiosks.find((k) => k.id === home);
        return seat && kiosk ? (
          <CallCard key={call.id} row={call.status === "waiting" ? 0 : list.slice(0, i).filter((c) => c.status !== "waiting").length % 3} call={call} desk={turned(seat, 0, 0.75)} kiosk={kiosk} approval={plan.approval} moving={moving} played={props.played} />
        ) : null;
      })}
      {props.showLinks ? <Links {...props} plan={plan} /> : null}
      <Tags layer={props.tags} anchors={anchors} reach={walk ? 13 : Infinity} />
    </>
  );
}

function Links({ views, stations, handoffs, plan, moving }: OfficeWorldProps & { plan: OfficePlan }) {
  const lines: Array<LinkProps & { key: string }> = [];
  for (const v of views) {
    const seat = plan.seats.get(v.agent.agent_id);
    if (!seat) continue;
    const desk = turned(seat, 0, 0.75);
    if (v.tool && v.activity !== "approval" && v.activity !== "delegating") {
      const home = stations.find((s) => s.tools.includes(v.tool!))?.id ?? stationOf(v.tool);
      const kiosk = plan.kiosks.find((k) => k.id === home);
      if (kiosk) lines.push({ key: `t${v.agent.agent_id}`, from: [desk.x, 1.35, desk.z], to: [kiosk.x, 1.6, kiosk.z - 0.1], color: STATION_COLOR[home], moving });
    }
    const rack = v.usesProvider ? plan.racks.find((r) => r.id === v.agent.provider_id) : undefined;
    if (rack) lines.push({ key: `p${v.agent.agent_id}`, from: [desk.x, 1.35, desk.z], to: [rack.x, 2.42, rack.z + 0.3], color: "#4f9bff", moving });
  }
  for (const h of handoffs) {
    const a = plan.seats.get(h.fromAgentId);
    const mate = views.find((v) => v.agent.slug === h.toSlug);
    const b = mate ? plan.seats.get(mate.agent.agent_id) : undefined;
    if (!a || !b || a === b || h.status !== "active") continue;
    const p = turned(a, 0, 0.75);
    const q = turned(b, 0, 0.75);
    lines.push({ key: `h${h.id}`, from: [p.x, 1.35, p.z], to: [q.x, 1.35, q.z], color: "#ffab2e", moving });
  }
  return lines.map(({ key, ...line }) => <Link key={key} {...line} />);
}

export default function OfficeWorld(props: OfficeWorldProps) {
  const [assets, setAssets] = useState<OfficeAssets | null>(null);
  const [problem, setProblem] = useState<Error | null>(null);
  useEffect(() => {
    let open = true;
    loadOfficeAssets().then(
      (a) => open && setAssets(a),
      (e: unknown) => open && setProblem(e instanceof Error ? e : new Error("The office models did not load.")),
    );
    return () => {
      open = false;
    };
  }, []);
  // The boundary around this component shows the simple office instead.
  if (problem) throw problem;
  if (!assets) return null;
  const q = QUALITY[props.quality];
  return (
    <Canvas
      key={props.quality}
      frameloop="never"
      shadows="percentage"
      dpr={[1, q.dpr]}
      camera={{ fov: 32, near: 0.3, far: 220 }}
      gl={{ antialias: q.antialias, powerPreference: "default" }}
      onCreated={({ gl }) => {
        gl.toneMapping = ACESFilmicToneMapping;
        gl.toneMappingExposure = 0.92;
        gl.outputColorSpace = SRGBColorSpace;
      }}
      onPointerMissed={() => props.onSelect("")}
    >
      <Scene {...props} assets={assets} />
    </Canvas>
  );
}
