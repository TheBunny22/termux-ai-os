import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef, type RefObject } from "react";
import { AnimationMixer, type Group, MathUtils, type PerspectiveCamera, type Texture, Vector3 } from "three";
import { person, type OfficeAssets } from "./assets";
import type { Look } from "./behaviour";
import { GROUNDS, pushOut, solidsOf, turned, visitorRoute, type OfficePlan, type Route, type Spot } from "./layout";
import type { CameraOrder } from "./OfficeWorld";

/** Where the thumb stick points: right and forward, each from -1 to 1. */
export interface StickState {
  x: number;
  y: number;
}

const BODY = 0.26;
const WALK = 1.9;
const RUN = 3.6;
const KEYS: Record<string, [number, number]> = {
  KeyW: [0, 1], ArrowUp: [0, 1], KeyS: [0, -1], ArrowDown: [0, -1],
  KeyA: [-1, 0], ArrowLeft: [-1, 0], KeyD: [1, 0], ArrowRight: [1, 0],
};

/** The person in front of the screen. */
const YOU: Look = {
  top: "top_shirt", hair: "hair_short", beard: false, bottom: "slim", extras: [], height: 1,
  colors: {
    skin: "#dda27a", hair: "#2a1c16", brow: "#2a1c16", top: "#1fa37a", topDark: "#157a5b", topLight: "#d6f3e8", bottom: "#2b3446",
    accent: "#ffb648", shoe: "#f1f1f1", sole: "#ffffff", eyewhite: "#ffffff", eye: "#241a16", mouth: "#9a4f48", shirtWhite: "#f3f4f7",
    coat: "#eef1f5", coatShade: "#ccd4de", dark: "#17191e",
  },
};

function isTyping(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName);
}

const wrap = (angle: number) => MathUtils.euclideanModulo(angle + Math.PI, Math.PI * 2) - Math.PI;

interface VisitorProps {
  plan: OfficePlan;
  assets: OfficeAssets;
  shadow: Texture;
  anchors: Map<string, Vector3>;
  goals: ReadonlyMap<string, Spot>;
  /** An agent or area to walk to. */
  order: CameraOrder;
  stick: RefObject<StickState>;
  talk: string;
  firstPerson: boolean;
  /** Filled with the visitor's place for the people around. */
  place: RefObject<Vector3 | null>;
  onNear: (key: string) => void;
  castShadow: boolean;
}

export function Visitor({ plan, assets, shadow, anchors, goals, order, stick, talk, firstPerson, place, onNear, castShadow }: VisitorProps) {
  const group = useRef<Group>(null);
  const camera = useThree((s) => s.camera) as PerspectiveCamera;
  const canvas = useThree((s) => s.gl.domElement);
  const upright = useThree((s) => s.size.width < s.size.height);
  const solids = useMemo(() => solidsOf(plan), [plan]);
  const body = useMemo(() => person(assets, YOU), [assets]);
  const stage = useMemo(() => {
    const mixer = new AnimationMixer(body.root);
    const clip = (name: string) => mixer.clipAction(assets.clips.find((c) => c.name === name)!).play();
    return { mixer, stand: clip("stand"), walk: clip("walk") };
  }, [assets, body]);
  useEffect(
    () => () => {
      stage.mixer.stopAllAction();
      body.mesh.geometry.dispose();
      body.mesh.skeleton.dispose();
    },
    [stage, body],
  );

  const me = useRef({ x: plan.door.x, z: plan.door.z + 5, rot: Math.PI, speed: 0 });
  const view = useRef({ yaw: Math.PI, pitch: 0.2, far: 3.6, draggedAt: -9 });
  const route = useRef<{ points: Route; leg: number; face: number } | null>(null);
  /** Where to look after arriving. */
  const facing = useRef<number | null>(null);
  const keys = useRef(new Set<string>());
  const near = useRef("");

  useEffect(() => {
    const fov = camera.fov;
    const close = camera.near;
    camera.fov = upright ? 66 : 52;
    camera.near = 0.12;
    camera.updateProjectionMatrix();
    return () => {
      camera.fov = fov;
      camera.near = close;
      camera.updateProjectionMatrix();
    };
  }, [camera, upright]);

  useEffect(() => {
    const spot = new Vector3();
    place.current = spot;
    const down = (e: KeyboardEvent) => {
      if (!KEYS[e.code] || isTyping(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      e.preventDefault();
      keys.current.add(e.code);
    };
    const up = (e: KeyboardEvent) => keys.current.delete(e.code);
    const held = keys.current;
    const clear = () => held.clear();
    let finger: number | null = null;
    let last = [0, 0];
    const press = (e: PointerEvent) => {
      if (finger !== null) return;
      finger = e.pointerId;
      last = [e.clientX, e.clientY];
    };
    const drag = (e: PointerEvent) => {
      if (e.pointerId !== finger) return;
      const v = view.current;
      v.yaw -= (e.clientX - last[0]!) * 0.0062;
      v.pitch = MathUtils.clamp(v.pitch + (e.clientY - last[1]!) * 0.0045, -0.35, 1.05);
      v.draggedAt = performance.now();
      last = [e.clientX, e.clientY];
    };
    const release = (e: PointerEvent) => {
      if (e.pointerId === finger) finger = null;
    };
    const touch = canvas.style.touchAction;
    canvas.style.touchAction = "none";
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", clear);
    canvas.addEventListener("pointerdown", press);
    window.addEventListener("pointermove", drag);
    window.addEventListener("pointerup", release);
    window.addEventListener("pointercancel", release);
    return () => {
      place.current = null;
      clear();
      canvas.style.touchAction = touch;
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", clear);
      canvas.removeEventListener("pointerdown", press);
      window.removeEventListener("pointermove", drag);
      window.removeEventListener("pointerup", release);
      window.removeEventListener("pointercancel", release);
    };
  }, [canvas, place]);

  const done = useRef(order.n);
  useEffect(() => {
    if (done.current === order.n) return;
    done.current = order.n;
    let to: Spot | undefined;
    const kiosk = plan.kiosks.at(-1);
    const rack = plan.racks[Math.floor(plan.racks.length / 2)];
    if (order.to === "approval") to = { x: plan.approval.x, z: plan.approval.z + 1.2, rot: Math.PI };
    else if (order.to === "room:tools" && kiosk) to = { x: kiosk.x, z: kiosk.z + 0.95, rot: Math.PI };
    else if (order.to === "room:providers" && rack) to = { x: rack.x, z: rack.z + 1, rot: Math.PI };
    else {
      const goal = goals.get(order.to);
      const seat = plan.seats.get(order.to);
      if (goal && seat) to = Math.hypot(goal.x - seat.x, goal.z - seat.z) < 0.5 ? seat.visit : turned(goal, 0, -1);
    }
    if (to) route.current = { points: visitorRoute(plan, me.current, to), leg: 1, face: to.rot };
    // Only a new order sends the visitor somewhere.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [order]);

  const eye = useMemo(() => new Vector3(), []);
  useFrame((_, rawDelta) => {
    const g = group.current;
    if (!g) return;
    const delta = Math.min(rawDelta, 0.1);
    const m = me.current;
    const v = view.current;

    let { x: sx, y: sy } = stick.current;
    for (const code of keys.current) {
      sx += KEYS[code]![0];
      sy += KEYS[code]![1];
    }
    const push = Math.min(1, Math.hypot(sx, sy));
    let heading = m.rot;
    let wish = 0;
    if (push > 0.12) {
      route.current = null;
      facing.current = null;
      heading = v.yaw + Math.atan2(-sx, sy);
      wish = push > 0.85 ? RUN : WALK * push;
      // Turn the view along slowly, unless the person turns it or walks towards it.
      if (performance.now() - v.draggedAt > 700) v.yaw += Math.sin(wrap(heading - v.yaw)) * 1.3 * push * delta;
    } else if (route.current) {
      const { points, leg } = route.current;
      const next = points[leg];
      if (!next) {
        facing.current = route.current.face;
        route.current = null;
      }
      else {
        const far = Math.hypot(next.x - m.x, next.z - m.z);
        heading = Math.atan2(next.x - m.x, next.z - m.z);
        wish = Math.min(RUN * 0.85, far / Math.max(delta, 0.001));
        if (far < 0.12) route.current.leg += 1;
        if (performance.now() - v.draggedAt > 700) v.yaw += wrap(heading - v.yaw) * Math.min(1, 2 * delta);
      }
    }
    if (wish === 0 && facing.current !== null && !talk) {
      heading = facing.current;
      if (performance.now() - v.draggedAt > 700) v.yaw += wrap(heading + (firstPerson ? 0 : 0.35) - v.yaw) * Math.min(1, 2.5 * delta);
    }
    const partner = talk ? anchors.get(talk) : undefined;
    if (partner && wish === 0) {
      heading = Math.atan2(partner.x - m.x, partner.z - m.z);
      // Look over the visitor's shoulder at the person they talk to.
      if (performance.now() - v.draggedAt > 700) {
        v.yaw += wrap(heading + (firstPerson ? 0 : 0.42) - v.yaw) * Math.min(1, 3 * delta);
        v.pitch = MathUtils.damp(v.pitch, 0.16, 3, delta);
      }
    }
    m.speed = MathUtils.damp(m.speed, wish, 12, delta);
    m.rot += wrap(heading - m.rot) * Math.min(1, 11 * delta);
    if (m.speed > 0.02) {
      const onRoute = route.current !== null;
      const x = m.x + Math.sin(onRoute ? heading : m.rot) * m.speed * delta;
      const z = m.z + Math.cos(onRoute ? heading : m.rot) * m.speed * delta;
      // A planned way already keeps clear of the furniture and may end close to it.
      const free = onRoute ? { x, z } : pushOut(solids, x, z, BODY);
      m.x = MathUtils.clamp(free.x, -plan.width / 2 - GROUNDS + 1, plan.width / 2 + GROUNDS - 1);
      m.z = MathUtils.clamp(free.z, -plan.depth / 2 - GROUNDS + 1, plan.depth / 2 + GROUNDS - 1);
    }

    const stride = Math.min(1, m.speed / 1.1);
    stage.walk.setEffectiveWeight(stride);
    stage.walk.setEffectiveTimeScale(Math.max(0.6, m.speed / 1.45));
    stage.stand.setEffectiveWeight(1 - stride);
    stage.mixer.update(delta);
    g.position.set(m.x, 0, m.z);
    g.rotation.y = m.rot;
    g.visible = !firstPerson;
    place.current?.set(m.x, 0, m.z);

    // Camera behind the visitor. High things and walls push it closer.
    eye.set(m.x, firstPerson ? 1.62 : 1.5, m.z);
    const flat = Math.cos(v.pitch);
    const full = firstPerson ? 0.01 : upright ? 3.7 : 3.3;
    let far = full;
    for (let d = 0.3; d < full; d += 0.12) {
      const x = m.x - Math.sin(v.yaw) * flat * d;
      const z = m.z - Math.cos(v.yaw) * flat * d;
      if (eye.y + Math.sin(v.pitch) * d < 2.7 && solids.some((s) => s.tall && Math.abs(x - s.x) < s.hw + 0.16 && Math.abs(z - s.z) < s.hd + 0.16)) {
        far = d - 0.12;
        break;
      }
    }
    v.far = far < v.far ? far : MathUtils.damp(v.far, far, 4, delta);
    camera.position.set(
      eye.x - Math.sin(v.yaw) * flat * v.far,
      Math.max(0.25, eye.y + Math.sin(v.pitch) * v.far),
      eye.z - Math.cos(v.yaw) * flat * v.far,
    );
    camera.lookAt(eye.x + Math.sin(v.yaw) * flat, eye.y - Math.sin(v.pitch), eye.z + Math.cos(v.yaw) * flat);

    // What is close enough to talk to or to use. People come before furniture.
    let best = "";
    let least = 1;
    const consider = (key: string, x: number, z: number, reach: number) => {
      const far2 = Math.hypot(x - m.x, z - m.z) / reach;
      if (far2 < least) {
        least = far2;
        best = key;
      }
    };
    for (const [id, spot] of anchors) if (!id.startsWith("room:")) consider(id, spot.x, spot.z, 2.1);
    if (!best) {
      consider("room:approvals", plan.approval.x, plan.approval.z, 2);
      for (const k of plan.kiosks) consider("room:tools", k.x, k.z, 1.35);
      for (const r of plan.racks) consider("room:providers", r.x, r.z, 1.5);
    }
    if (best !== near.current) {
      near.current = best;
      onNear(best);
    }
  });

  return (
    <group ref={group}>
      <primitive object={body.root} />
      <primitive object={body.mesh} castShadow={castShadow}>
        <meshStandardMaterial vertexColors roughness={0.72} envMapIntensity={0.7} />
      </primitive>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.02, 0.03]}>
        <planeGeometry args={[1, 1]} />
        <meshBasicMaterial map={shadow} transparent opacity={0.5} depthWrite={false} />
      </mesh>
    </group>
  );
}
