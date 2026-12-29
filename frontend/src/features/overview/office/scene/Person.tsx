import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, type RefObject } from "react";
import { AnimationMixer, Quaternion, type AnimationAction, type Object3D, type BufferGeometry, type Group, type Material, MathUtils, type Mesh, type Texture, type Vector3 } from "three";
import { DEPARTMENTS, isBusy, type OfficeActivity, type OfficeAgentView } from "../officeModel";
import { person, type OfficeAssets } from "./assets";
import { lookOf, type Behaviour, type Clip } from "./behaviour";
import { findRoute, type OfficePlan, type Route, type Spot } from "./layout";

/** State ring on the floor. Resting states have none. */
const RING: Partial<Record<OfficeActivity, string>> = {
  ...Object.fromEntries((["preparing", "thinking", "planning", "searching", "reading", "coding", "testing", "remembering", "delegating", "tool", "processing"] as const).map((a) => [a, "#3f86f0"])),
  queued: "#8a94a3", approval: "#f0a020", failed: "#d9484e",
};

const SPEED = 1.35;
const TURN = 9;
const CHEER_SECONDS = 2.6;

interface PersonProps {
  view: OfficeAgentView;
  index: number;
  behaviour: Behaviour;
  plan: OfficePlan;
  assets: OfficeAssets;
  props: { document: BufferGeometry; folder: BufferGeometry };
  shadow: Texture;
  moving: boolean;
  castShadow: boolean;
  selected: boolean;
  /** Where the name tag belongs; this component keeps it up to date. */
  anchor: Vector3;
  onSelect: () => void;
  /** The visitor who walks through the office, if there is one. */
  visitor: RefObject<Vector3 | null>;
  surface: Material;
}

interface Walk {
  goal: Behaviour;
  route: Route;
  leg: number;
}

export function Person({ view, index, behaviour, plan, assets, props, shadow, moving, castShadow, selected, anchor, onSelect, visitor, surface }: PersonProps) {
  const group = useRef<Group>(null);
  const paper = useRef<Mesh>(null);
  const folder = useRef<Mesh>(null);
  const { agent_id: id } = view.agent;
  const look = useMemo(
    () => lookOf(view, index),
    // The look follows from who the agent is, not from what it does.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [id, view.department, index],
  );
  const body = useMemo(() => person(assets, look), [assets, look]);
  const stage = useMemo(() => {
    const mixer = new AnimationMixer(body.root);
    const actions = new Map<string, AnimationAction>(assets.clips.map((c) => [c.name, mixer.clipAction(c)]));
    // Colleagues start their clips at different moments, so they do not move in step.
    return { mixer, actions, current: null as AnimationAction | null, clip: "" as Clip | "" };
  }, [assets, body]);
  useEffect(
    () => () => {
      stage.mixer.stopAllAction();
      body.mesh.geometry.dispose();
      body.mesh.skeleton.dispose();
    },
    [stage, body],
  );

  const neck = useMemo(
    () => ["neck", "head"].map((name) => ({ bone: body.root.getObjectByName(name) as Object3D, pose: new Quaternion(), held: false })),
    [body],
  );
  const glance = useRef(0);
  const at = useRef<{ spot: Spot; place: string; walk: Walk | null } | null>(null);
  const before = useRef<OfficeActivity>(view.activity);
  const cheerUntil = useRef(0);

  const play = (clip: Clip, fade: number) => {
    if (stage.clip === clip) return;
    const next = stage.actions.get(clip);
    if (!next) return;
    next.reset().setEffectiveWeight(1).play();
    if (clip !== "walk") next.time = ((index * 0.37) % 1) * next.getClip().duration;
    if (stage.current && fade > 0) next.crossFadeFrom(stage.current, fade, false);
    else stage.current?.stop();
    stage.current = next;
    stage.clip = clip;
  };

  useFrame(({ clock }, rawDelta) => {
    const g = group.current;
    const seat = plan.seats.get(id);
    if (!g || !seat) return;
    const delta = Math.min(rawDelta, 0.1);
    const now = clock.elapsedTime;
    if (before.current !== view.activity) {
      // The place next to the desk may be taken by the visitor.
      const guest = visitor.current;
      const room = !guest || Math.hypot(guest.x - seat.x, guest.z - seat.z) > 3;
      if (moving && room && isBusy(before.current) && view.activity === "completed") cheerUntil.current = now + 8;
      before.current = view.activity;
    }
    const goal: Behaviour = now < cheerUntil.current && view.activity === "completed"
      ? { place: "cheer", spot: seat.aside, seated: false, clip: "celebrate", prop: null }
      : behaviour;

    const known = at.current;
    if (!known || !moving) {
      at.current = { spot: { ...goal.spot }, place: goal.place, walk: null };
    } else if (goal.place !== (known.walk?.goal.place ?? known.place)) {
      const seated = !known.walk && known.place === "desk";
      const from = seated ? seat.aside : known.spot;
      const to = goal.seated ? seat.aside : goal.spot;
      const route = findRoute(plan, from, to);
      if (seated) route.unshift({ x: known.spot.x, z: known.spot.z });
      if (goal.seated) route.push({ x: goal.spot.x, z: goal.spot.z });
      known.walk = { goal, route, leg: 1 };
    }

    const me = at.current!;
    let heading = goal.spot.rot;
    if (me.walk) {
      const { route } = me.walk;
      let left = SPEED * delta;
      while (left > 0 && me.walk.leg < route.length) {
        const next = route[me.walk.leg]!;
        const dx = next.x - me.spot.x;
        const dz = next.z - me.spot.z;
        const far = Math.hypot(dx, dz);
        if (far > 0.001) heading = Math.atan2(dx, dz);
        if (far <= left) {
          me.spot.x = next.x;
          me.spot.z = next.z;
          me.walk.leg += 1;
          left -= far;
        } else {
          me.spot.x += (dx / far) * left;
          me.spot.z += (dz / far) * left;
          left = 0;
        }
      }
      if (me.walk.leg >= route.length) {
        me.place = goal.place;
        if (goal.place === "cheer") cheerUntil.current = now + CHEER_SECONDS;
        me.walk = null;
        heading = goal.spot.rot;
      }
    } else {
      me.spot.x = goal.spot.x;
      me.spot.z = goal.spot.z;
    }
    const gap = MathUtils.euclideanModulo(heading - me.spot.rot + Math.PI, Math.PI * 2) - Math.PI;
    me.spot.rot += moving ? gap * Math.min(1, TURN * delta) : gap;

    play(me.walk ? "walk" : goal.clip, moving ? 0.35 : 0);
    // The mixer writes only what changed, so the glance has to be taken back first.
    for (const n of neck) if (n.held) n.bone.quaternion.copy(n.pose);
    stage.mixer.update(moving ? delta : 0);
    let wish = 0;
    const guest = visitor.current;
    if (guest && !me.walk && Math.hypot(guest.x - me.spot.x, guest.z - me.spot.z) < 3) {
      const to = MathUtils.euclideanModulo(Math.atan2(guest.x - me.spot.x, guest.z - me.spot.z) - me.spot.rot + Math.PI, Math.PI * 2) - Math.PI;
      if (Math.abs(to) < 2.3) wish = MathUtils.clamp(to, -1.25, 1.25);
    }
    glance.current = MathUtils.damp(glance.current, wish, 6, delta);
    for (const n of neck) {
      n.pose.copy(n.bone.quaternion);
      n.held = true;
      n.bone.rotateY(glance.current / 2);
    }
    g.position.set(me.spot.x, 0, me.spot.z);
    g.rotation.y = me.spot.rot;
    const sitting = !me.walk && goal.seated;
    const high = (sitting ? 1.62 : 1.98) * look.height;
    anchor.set(me.spot.x, moving && anchor.y > 0 ? MathUtils.damp(anchor.y, high, 8, delta) : high, me.spot.z);
    if (paper.current) paper.current.visible = !me.walk && goal.prop === "document";
    if (folder.current) folder.current.visible = goal.prop === "folder";
  });

  const choose = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    if (e.delta < 8) onSelect();
  };

  return (
    <group ref={group}>
      <group scale={look.height}>
        <primitive object={body.root} />
        <primitive object={body.mesh} castShadow={castShadow} receiveShadow material={surface} />
        <mesh ref={paper} geometry={props.document} position={[0, 0.965, 0.36]} rotation={[-0.75, Math.PI, 0, "YXZ"]} visible={false}>
          <meshStandardMaterial vertexColors roughness={0.6} />
        </mesh>
        <mesh ref={folder} geometry={props.folder} position={[0, 1.09, 0.42]} rotation={[-1.15, Math.PI, 0, "YXZ"]} visible={false}>
          <meshStandardMaterial vertexColors roughness={0.6} />
        </mesh>
      </group>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.02, 0.03]}>
        <planeGeometry args={[1, 1]} />
        <meshBasicMaterial map={shadow} transparent opacity={0.5} depthWrite={false} />
      </mesh>
      {!selected && RING[view.activity] ? (
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.024, 0]}>
          <ringGeometry args={[0.5, 0.54, 48]} />
          <meshBasicMaterial color={RING[view.activity]} toneMapped={false} transparent opacity={0.85} />
        </mesh>
      ) : null}
      {selected ? (
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.026, 0]}>
          <ringGeometry args={[0.52, 0.6, 48]} />
          <meshBasicMaterial color={DEPARTMENTS[view.department].color} toneMapped={false} />
        </mesh>
      ) : null}
      {/* A generous invisible target, because a person is small on a phone. */}
      <mesh position={[0, 0.9, 0.1]} onClick={choose}>
        <boxGeometry args={[0.95, 1.8, 0.95]} />
        <meshBasicMaterial transparent opacity={0} depthWrite={false} colorWrite={false} />
      </mesh>
    </group>
  );
}
