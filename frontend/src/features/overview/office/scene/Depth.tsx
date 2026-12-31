import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo } from "react";
import {
  DepthTexture, HalfFloatType, Matrix4, type PerspectiveCamera, ShaderMaterial, UnsignedByteType, UnsignedIntType, Vector2, WebGLRenderTarget,
} from "three";
import { FullScreenQuad } from "three/examples/jsm/postprocessing/Pass.js";

const VERTEX = /* glsl */ `varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`;

/** Ambient occlusion from the depth picture: how much of the space around a point is filled. */
const OCCLUSION = /* glsl */ `
varying vec2 vUv;
uniform sampler2D depth;
uniform mat4 unproject;
uniform mat4 projection;
uniform vec2 texel;
uniform float radius;
vec3 place(vec2 uv) {
  vec4 p = unproject * vec4(vec3(uv, texture2D(depth, uv).x) * 2.0 - 1.0, 1.0);
  return p.xyz / p.w;
}
void main() {
  if (texture2D(depth, vUv).x >= 1.0) { gl_FragColor = vec4(1.0); return; }
  vec3 at = place(vUv);
  // Take the neighbour on the same surface, otherwise edges get a halo.
  vec3 l = at - place(vUv - vec2(texel.x, 0.0)), r = place(vUv + vec2(texel.x, 0.0)) - at;
  vec3 d = at - place(vUv - vec2(0.0, texel.y)), u = place(vUv + vec2(0.0, texel.y)) - at;
  vec3 normal = normalize(cross(abs(l.z) < abs(r.z) ? l : r, abs(d.z) < abs(u.z) ? d : u));
  float spin = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) * 6.2831;
  float reach = min(radius * projection[1][1] / -at.z * 0.5, 0.12);
  float aspect = texel.x / texel.y;
  float hidden = 0.0;
  for (int i = 0; i < SAMPLES; i++) {
    float k = (float(i) + 0.5) / float(SAMPLES);
    float a = spin + float(i) * 2.39996;
    vec3 way = place(vUv + vec2(cos(a) * aspect, sin(a)) * reach * sqrt(k)) - at;
    float far = length(way);
    hidden += max(0.0, dot(normal, way) / (far + 1e-4) - 0.12) * smoothstep(radius * 1.6, radius * 0.4, far);
  }
  gl_FragColor = vec4(vec3(1.0 - clamp(hidden / float(SAMPLES) * 2.2, 0.0, 1.0)), 1.0);
}`;

/** Smooth the occlusion without crossing edges, lay it over the picture, then tone map once. */
const COMBINE = /* glsl */ `
varying vec2 vUv;
uniform sampler2D picture;
uniform sampler2D occlusion;
uniform sampler2D depth;
uniform vec2 texel;
uniform float nearFar;
uniform float strength;
float away(vec2 uv) { return 1.0 / max(1e-5, 1.0 - texture2D(depth, uv).x * nearFar); }
void main() {
  vec4 color = texture2D(picture, vUv);
  float here = away(vUv);
  float sum = 0.0;
  float weight = 0.0;
  for (int x = -2; x <= 2; x++) for (int y = -2; y <= 2; y++) {
    vec2 uv = vUv + vec2(float(x), float(y)) * texel * 1.5;
    float w = exp(-abs(away(uv) - here) / here * 60.0);
    sum += texture2D(occlusion, uv).r * w;
    weight += w;
  }
  gl_FragColor = vec4(color.rgb * pow(sum / max(weight, 1e-4), strength), 1.0);
  #include <tonemapping_fragment>
  // The sky is a chosen colour, not light to be measured.
  if (texture2D(depth, vUv).x >= 1.0) gl_FragColor = vec4(color.rgb, 1.0);
  #include <colorspace_fragment>
}`;

/** The rendering of the High level: four samples per pixel and ambient occlusion. */
export function DepthRender() {
  const { gl, scene, size } = useThree();
  const camera = useThree((s) => s.camera) as PerspectiveCamera;
  const dpr = useThree((s) => s.viewport.dpr);
  const w = Math.max(1, Math.round(size.width * dpr));
  const h = Math.max(1, Math.round(size.height * dpr));

  const kit = useMemo(() => {
    const picture = new WebGLRenderTarget(1, 1, { type: HalfFloatType, samples: 4, depthTexture: new DepthTexture(1, 1, UnsignedIntType) });
    const occlusion = new WebGLRenderTarget(1, 1, { type: UnsignedByteType, depthBuffer: false });
    const shared = { depth: { value: picture.depthTexture }, texel: { value: new Vector2() } };
    const find = new ShaderMaterial({
      vertexShader: VERTEX, fragmentShader: OCCLUSION, defines: { SAMPLES: 20 }, depthTest: false, depthWrite: false, toneMapped: false,
      uniforms: { ...shared, unproject: { value: new Matrix4() }, projection: { value: new Matrix4() }, radius: { value: 0.35 } },
    });
    const combine = new ShaderMaterial({
      vertexShader: VERTEX, fragmentShader: COMBINE, depthTest: false, depthWrite: false,
      uniforms: { ...shared, picture: { value: picture.texture }, occlusion: { value: occlusion.texture }, nearFar: { value: 1 }, strength: { value: 1.1 } },
    });
    return { picture, occlusion, find, combine, quad: new FullScreenQuad() };
  }, []);
  useEffect(
    () => () => {
      kit.picture.depthTexture?.dispose();
      [kit.picture, kit.occlusion, kit.find, kit.combine, kit.quad].forEach((t) => t.dispose());
    },
    [kit],
  );
  useEffect(() => {
    kit.picture.setSize(w, h);
    kit.occlusion.setSize(Math.ceil(w / 2), Math.ceil(h / 2));
    kit.find.uniforms.texel!.value.set(1 / w, 1 / h);
  }, [kit, w, h]);

  // A positive priority hands the drawing over to this component.
  useFrame(() => {
    const { picture, occlusion, find, combine, quad } = kit;
    gl.setRenderTarget(picture);
    gl.render(scene, camera);
    find.uniforms.unproject!.value.copy(camera.projectionMatrixInverse);
    find.uniforms.projection!.value.copy(camera.projectionMatrix);
    combine.uniforms.nearFar!.value = 1 - camera.near / camera.far;
    quad.material = find;
    gl.setRenderTarget(occlusion);
    quad.render(gl);
    quad.material = combine;
    gl.setRenderTarget(null);
    quad.render(gl);
  }, 1);
  return null;
}
