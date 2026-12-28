/**
 * Loads the two model files and turns them into few, large meshes. Every material of the models
 * becomes a vertex colour, so the whole furniture needs three draw calls and a person needs one.
 */
import {
  type AnimationClip, Bone, BufferAttribute, BufferGeometry, Color, Matrix3, Matrix4, type Mesh, type Object3D,
  Quaternion, Skeleton, SkinnedMesh, Uint16BufferAttribute, Vector3,
} from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import furnitureUrl from "../assets/furniture.glb?url";
import peopleUrl from "../assets/people.glb?url";
import type { Look } from "./behaviour";
import type { Placement } from "./layout";

interface Piece {
  material: string;
  position: Float32Array;
  normal: Float32Array;
  shade: Float32Array;
  index: Uint32Array;
  joints: Uint16Array | null;
  weights: Float32Array | null;
}

export interface OfficeAssets {
  furniture: Map<string, Piece[]>;
  people: Map<string, Piece[]>;
  rig: Object3D;
  bones: string[];
  inverses: Matrix4[];
  clips: AnimationClip[];
}

const PAINT: Record<string, string> = {
  wood: "#b98553", woodDark: "#6a4731", woodLight: "#dcb88d", metal: "#aab1ba", metalLight: "#d6dbe1", metalDark: "#3b414b",
  dark: "#16181d", plastic: "#2a2e36", plasticWhite: "#eef0f3", paper: "#fbfaf6", paperShade: "#cfd5dd", accent: "#3d6fd1",
  fabric: "#4a5a74", fabricLight: "#61738f", fabricDark: "#343b48", leaf: "#4c9a4e", leafDark: "#2f7444", pot: "#b5694a",
  potWhite: "#efece4", soil: "#43332a", bark: "#7d5f45", board: "#fbfcfd", cork: "#c79a68", stone: "#e9e6e0", light: "#fff0cf",
  lampShade: "#fbe9c6", beacon: "#ffb038", led: "#46e88b", ledBlue: "#4f9bff", ledTeal: "#39d8c8", ledAmber: "#ffb648",
  folder: "#e9b44c", ink: "#8a909a", coffee: "#4a2c1c", glassSolid: "#d9ebf2", book1: "#b8493d", book2: "#35648f", book3: "#dfa93f",
  book4: "#3f7f63", book5: "#e6e0d2", note1: "#ffdf6b", note2: "#ff9d92", note3: "#8fd6ee", note4: "#b7e58a",
};
const GLOSS = new Set(["metal", "metalLight", "metalDark", "dark", "plastic", "plasticWhite", "stone", "glassSolid", "potWhite"]);
const GLOW = new Set(["light", "lampShade", "led", "ledBlue", "ledTeal", "ledAmber", "beacon"]);

function pieceOf(mesh: Mesh): Piece {
  const g = mesh.geometry;
  const p = g.getAttribute("position");
  const n = g.getAttribute("normal");
  const c = g.getAttribute("color");
  const j = g.getAttribute("skinIndex");
  const w = g.getAttribute("skinWeight");
  const count = p.count;
  const skinned = Boolean(j && w);
  const world = skinned ? new Matrix4() : mesh.matrixWorld;
  const turn = new Matrix3().getNormalMatrix(world);
  const position = new Float32Array(count * 3);
  const normal = new Float32Array(count * 3);
  const shade = new Float32Array(count);
  const v = new Vector3();
  for (let i = 0; i < count; i++) {
    v.fromBufferAttribute(p, i).applyMatrix4(world).toArray(position, i * 3);
    v.fromBufferAttribute(n, i).applyMatrix3(turn).normalize().toArray(normal, i * 3);
    shade[i] = c ? c.getX(i) : 1;
  }
  const index = g.index ? Uint32Array.from(g.index.array) : Uint32Array.from({ length: count }, (_, i) => i);
  let joints: Uint16Array | null = null;
  let weights: Float32Array | null = null;
  if (skinned) {
    joints = new Uint16Array(count * 4);
    weights = new Float32Array(count * 4);
    for (let i = 0; i < count; i++) {
      for (let k = 0; k < 4; k++) {
        joints[i * 4 + k] = j!.getComponent(i, k);
        weights[i * 4 + k] = w!.getComponent(i, k);
      }
    }
  }
  const material = Array.isArray(mesh.material) ? mesh.material[0]! : mesh.material;
  return { material: material.name, position, normal, shade, index, joints, weights };
}

function collect(root: Object3D): Map<string, Piece[]> {
  const found = new Map<string, Piece[]>();
  root.updateMatrixWorld(true);
  root.traverse((o) => {
    const mesh = o as Mesh;
    if (!mesh.isMesh) return;
    // A model with several materials is a group of meshes; the group carries its name.
    const named = mesh.parent && mesh.parent !== root && /_\d+$/.test(mesh.name) ? mesh.parent.name : mesh.name;
    found.set(named, [...(found.get(named) ?? []), pieceOf(mesh)]);
  });
  return found;
}

let pending: Promise<OfficeAssets> | null = null;

export function loadOfficeAssets(): Promise<OfficeAssets> {
  const loader = new GLTFLoader();
  pending ??= Promise.all([loader.loadAsync(furnitureUrl), loader.loadAsync(peopleUrl)]).then(([things, staff]) => {
    let skin: SkinnedMesh | null = null;
    staff.scene.traverse((o) => {
      if ((o as SkinnedMesh).isSkinnedMesh) skin ??= o as SkinnedMesh;
    });
    const { skeleton } = skin! as SkinnedMesh;
    const rig = staff.scene.getObjectByName("Rig")!;
    const people = collect(staff.scene);
    const meshes: Object3D[] = [];
    staff.scene.traverse((o) => {
      if ((o as Mesh).isMesh) meshes.push(o);
    });
    meshes.forEach((m) => m.removeFromParent());
    return {
      furniture: collect(things.scene),
      people,
      rig,
      bones: skeleton.bones.map((b) => b.name),
      inverses: skeleton.boneInverses.map((m) => m.clone()),
      clips: staff.animations,
    };
  });
  // A failed download must not block a later attempt.
  pending.catch(() => {
    pending = null;
  });
  return pending;
}

interface Item {
  piece: Piece;
  matrix: Matrix4 | null;
  color: string;
}

function merge(items: readonly Item[], skinned: boolean): BufferGeometry {
  const count = items.reduce((n, i) => n + i.piece.shade.length, 0);
  const size = items.reduce((n, i) => n + i.piece.index.length, 0);
  const position = new Float32Array(count * 3);
  const normal = new Float32Array(count * 3);
  const color = new Float32Array(count * 3);
  const index = new Uint32Array(size);
  const joints = skinned ? new Uint16Array(count * 4) : null;
  const weights = skinned ? new Float32Array(count * 4) : null;
  const v = new Vector3();
  const turn = new Matrix3();
  const paint = new Color();
  let at = 0;
  let next = 0;
  for (const { piece, matrix, color: name } of items) {
    const n = piece.shade.length;
    paint.set(name);
    if (matrix) {
      turn.getNormalMatrix(matrix);
      for (let i = 0; i < n; i++) {
        v.fromArray(piece.position, i * 3).applyMatrix4(matrix).toArray(position, (at + i) * 3);
        v.fromArray(piece.normal, i * 3).applyMatrix3(turn).normalize().toArray(normal, (at + i) * 3);
      }
    } else {
      position.set(piece.position, at * 3);
      normal.set(piece.normal, at * 3);
    }
    for (let i = 0; i < n; i++) {
      const s = piece.shade[i]!;
      color[(at + i) * 3] = paint.r * s;
      color[(at + i) * 3 + 1] = paint.g * s;
      color[(at + i) * 3 + 2] = paint.b * s;
    }
    for (let i = 0; i < piece.index.length; i++) index[next + i] = piece.index[i]! + at;
    if (joints && weights) {
      joints.set(piece.joints!, at * 4);
      weights.set(piece.weights!, at * 4);
    }
    at += n;
    next += piece.index.length;
  }
  const g = new BufferGeometry();
  g.setAttribute("position", new BufferAttribute(position, 3));
  g.setAttribute("normal", new BufferAttribute(normal, 3));
  g.setAttribute("color", new BufferAttribute(color, 3));
  if (joints && weights) {
    g.setAttribute("skinIndex", new Uint16BufferAttribute(joints, 4));
    g.setAttribute("skinWeight", new BufferAttribute(weights, 4));
  }
  g.setIndex(new BufferAttribute(index, 1));
  return g;
}

export type Finish = "matte" | "gloss" | "glow";

/** All furniture as one mesh per finish. */
export function furnish(assets: OfficeAssets, placements: readonly Placement[]): Record<Finish, BufferGeometry> {
  const sorted: Record<Finish, Item[]> = { matte: [], gloss: [], glow: [] };
  const up = new Vector3(0, 1, 0);
  for (const p of placements) {
    const scale = p.scale ?? 1;
    const matrix = new Matrix4().compose(
      new Vector3(p.x, p.y ?? 0, p.z),
      new Quaternion().setFromAxisAngle(up, p.rot),
      new Vector3(scale, scale, scale),
    );
    for (const piece of assets.furniture.get(p.asset) ?? []) {
      const finish = GLOW.has(piece.material) ? "glow" : GLOSS.has(piece.material) ? "gloss" : "matte";
      const color = (piece.material === "accent" && p.accent) || PAINT[piece.material] || "#ff00ff";
      sorted[finish].push({ piece, matrix, color });
    }
  }
  return { matte: merge(sorted.matte, false), gloss: merge(sorted.gloss, false), glow: merge(sorted.glow, false) };
}

/** One thing as a mesh of its own, for objects that move. */
export function single(assets: OfficeAssets, asset: string): BufferGeometry {
  const items = (assets.furniture.get(asset) ?? assets.people.get(asset) ?? []).map((piece) => ({
    piece, matrix: null, color: PAINT[piece.material] ?? "#ffffff",
  }));
  return merge(items, false);
}

export function person(assets: OfficeAssets, look: Look): { root: Object3D; mesh: SkinnedMesh } {
  const names = [
    "face", "hands", "shoes", look.top, `bottom_${look.bottom}`, look.hair, ...look.extras,
    ...(look.beard ? ["hair_beard"] : []),
  ];
  const items = names.flatMap((name) =>
    (assets.people.get(name) ?? []).map((piece) => ({ piece, matrix: null, color: look.colors[piece.material] ?? "#ff00ff" })),
  );
  const root = assets.rig.clone(true);
  const bones = assets.bones.map((name) => root.getObjectByName(name) as Bone);
  const mesh = new SkinnedMesh(merge(items, true));
  mesh.frustumCulled = false;
  root.add(mesh);
  root.updateMatrixWorld(true);
  mesh.bind(new Skeleton(bones, assets.inverses), new Matrix4());
  return { root, mesh };
}
