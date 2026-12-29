/**
 * One physically based material for everything solid. Roughness, metalness and the kind of surface
 * are stored per vertex, so wood, fabric, steel and plaster share a single draw call. The grain is
 * computed in the shader: no texture files, and it fades out before it could flicker.
 */
import { BufferAttribute, type BufferGeometry, Color, MeshStandardMaterial } from "three";

export type Kind = "plain" | "wood" | "fabric" | "metal" | "coat" | "plaster" | "leaf" | "hair";
const KINDS: readonly Kind[] = ["plain", "wood", "fabric", "metal", "coat", "plaster", "leaf", "hair"];

/** Roughness, metalness, kind. */
export type Finish = readonly [number, number, Kind];

export const FINISH: Record<string, Finish> = {
  wood: [0.55, 0, "wood"], woodDark: [0.5, 0, "wood"], woodLight: [0.6, 0, "wood"], bark: [0.95, 0, "wood"], cork: [0.95, 0, "fabric"],
  metal: [0.3, 0.75, "metal"], metalLight: [0.42, 0.3, "coat"], metalDark: [0.42, 0.45, "coat"],
  rackBody: [0.42, 0.35, "coat"], rackFrame: [0.38, 0.45, "coat"], rackPanel: [0.45, 0.35, "coat"], rackUnit: [0.4, 0.5, "metal"], rackUnitLight: [0.34, 0.65, "metal"],
  cabinet: [0.48, 0.15, "coat"], cabinetDoor: [0.44, 0.15, "coat"], dark: [0.5, 0.05, "coat"], plastic: [0.48, 0.05, "coat"], plasticWhite: [0.48, 0.02, "coat"],
  fabric: [0.92, 0, "fabric"], fabricLight: [0.92, 0, "fabric"], fabricDark: [0.95, 0, "fabric"], accent: [0.7, 0, "coat"],
  leaf: [0.55, 0, "leaf"], leafDark: [0.55, 0, "leaf"], soil: [1, 0, "fabric"], pot: [0.8, 0, "plaster"], potWhite: [0.35, 0, "plain"],
  board: [0.25, 0, "plain"], stone: [0.35, 0, "plaster"], glassSolid: [0.08, 0, "plain"], paper: [0.95, 0, "plain"], paperShade: [0.8, 0, "plain"],
  // People
  skin: [0.6, 0, "plain"], hair: [0.62, 0, "hair"], brow: [0.8, 0, "hair"], eye: [0.12, 0, "plain"], eyewhite: [0.25, 0, "plain"], shoe: [0.5, 0, "coat"],
  top: [0.9, 0, "fabric"], topDark: [0.9, 0, "fabric"], topLight: [0.9, 0, "fabric"], bottom: [0.92, 0, "fabric"], coat: [0.85, 0, "fabric"],
  coatShade: [0.85, 0, "fabric"], shirtWhite: [0.85, 0, "fabric"],
};
const PLAIN: Finish = [0.7, 0, "plain"];
export const finishOf = (material: string): Finish => FINISH[material] ?? PLAIN;

/** Fill `count` vertices from `at` with one finish. Four bytes per vertex. */
export function writeFinish(target: Uint8Array, at: number, count: number, [rough, metal, kind]: Finish): void {
  const k = KINDS.indexOf(kind) * 25;
  for (let i = at * 4; i < (at + count) * 4; i += 4) {
    target[i] = rough * 255;
    target[i + 1] = metal * 255;
    target[i + 2] = k;
  }
}

/** Give a plain geometry one colour and finish. */
export function dress(geometry: BufferGeometry, color: string, finish: Finish): BufferGeometry {
  const n = geometry.getAttribute("position").count;
  const c = new Color(color);
  const paint = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) c.toArray(paint, i * 3);
  const surf = new Uint8Array(n * 4);
  writeFinish(surf, 0, n, finish);
  geometry.setAttribute("color", new BufferAttribute(paint, 3));
  geometry.setAttribute("surf", new BufferAttribute(surf, 4, true));
  geometry.setAttribute("local", geometry.getAttribute("position").clone());
  return geometry;
}

const NOISE = /* glsl */ `
varying vec3 vLoc;
varying vec3 vSurf;
float grain(vec3 p) {
  vec3 i = floor(p);
  vec3 f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  vec4 n = vec4(0.0, 57.0, 113.0, 170.0) + dot(i, vec3(1.0, 57.0, 113.0));
  vec4 a = fract(sin(mod(n, 6283.0)) * 4375.85);
  vec4 b = fract(sin(mod(n + 1.0, 6283.0)) * 4375.85);
  vec4 m = mix(a, b, f.x);
  return mix(mix(m.x, m.y, f.y), mix(m.z, m.w, f.y), f.z);
}`;

const DETAIL = /* glsl */ `
float kind = floor(vSurf.z * 10.2 + 0.5);
float roughShift = 0.0;
#ifdef SURFACE_DETAIL
{
  // Metres per pixel: fine grain disappears before it is smaller than a pixel.
  float px = length(fwidth(vLoc));
  float near = 1.0 - smoothstep(0.0015, 0.007, px);
  float mid = 1.0 - smoothstep(0.012, 0.05, px);
  float tone = 1.0;
  if (kind == 1.0) {
    float bands = grain(vLoc * vec3(1.7, 34.0, 34.0));
    float fine = grain(vLoc * vec3(9.0, 210.0, 210.0));
    tone = 1.0 + (bands - 0.5) * 0.34 * mid + (fine - 0.5) * 0.2 * near;
    roughShift = (bands - 0.5) * 0.2 * mid;
  } else if (kind == 2.0) {
    tone = 1.0 + (grain(vLoc * 330.0) - 0.5) * 0.36 * near + (grain(vLoc * 9.0) - 0.5) * 0.12;
  } else if (kind == 3.0) {
    roughShift = (grain(vLoc * vec3(4.0, 260.0, 260.0)) - 0.5) * 0.24 * near;
  } else if (kind == 4.0) {
    roughShift = (grain(vLoc * 240.0) - 0.5) * 0.16 * near;
  } else if (kind == 5.0) {
    tone = 1.0 + (grain(vLoc * 2.2) - 0.5) * 0.07 + (grain(vLoc * 60.0) - 0.5) * 0.07 * mid;
    roughShift = (grain(vLoc * 7.0) - 0.5) * 0.14;
  } else if (kind == 6.0) {
    tone = 1.0 + (grain(vLoc * 26.0) - 0.5) * 0.34 * mid;
  } else if (kind == 7.0) {
    tone = 1.0 + (grain(vLoc * vec3(150.0, 150.0, 11.0)) - 0.5) * 0.7 * mid;
  }
  diffuseColor.rgb *= tone;
}
#endif`;

export interface SurfaceOptions {
  /** Furniture carries its own coordinates; people use the ones of their resting pose. */
  local: boolean;
  detail: boolean;
}

export function makeSurface({ local, detail }: SurfaceOptions): MeshStandardMaterial {
  const material = new MeshStandardMaterial({ vertexColors: true });
  material.defines = { ...material.defines, ...(local ? { SURFACE_LOCAL: "" } : {}), ...(detail ? { SURFACE_DETAIL: "" } : {}) };
  material.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nattribute vec4 surf;\n#ifdef SURFACE_LOCAL\nattribute vec3 local;\n#endif\nvarying vec3 vLoc;\nvarying vec3 vSurf;")
      .replace("#include <begin_vertex>", "#include <begin_vertex>\nvSurf = surf.xyz;\n#ifdef SURFACE_LOCAL\nvLoc = local;\n#else\nvLoc = position;\n#endif");
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>\n${NOISE}`)
      .replace("#include <color_fragment>", `#include <color_fragment>\n${DETAIL}`)
      .replace("#include <roughnessmap_fragment>", "float roughnessFactor = clamp(vSurf.x + roughShift, 0.05, 1.0);")
      .replace("#include <metalnessmap_fragment>", "float metalnessFactor = vSurf.y;");
  };
  material.customProgramCacheKey = () => "office-surface";
  return material;
}

/** Glass that reflects more at a flat angle, as real glass does. No second rendering of the scene. */
export function makeGlass(color: string, clear: number): MeshStandardMaterial {
  const material = new MeshStandardMaterial({ color, transparent: true, roughness: 0.06, metalness: 0, envMapIntensity: 1.5, depthWrite: false, side: 2 });
  material.onBeforeCompile = (shader) => {
    shader.fragmentShader = shader.fragmentShader.replace(
      "#include <opaque_fragment>",
      `float facing = abs(dot(normalize(vViewPosition), normal));
      diffuseColor.a = mix(0.62, ${clear.toFixed(3)}, smoothstep(0.0, 0.55, facing));
      #include <opaque_fragment>`,
    );
  };
  material.customProgramCacheKey = () => `office-glass-${clear}`;
  return material;
}
