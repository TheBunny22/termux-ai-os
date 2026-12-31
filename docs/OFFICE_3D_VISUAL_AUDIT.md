# 3D office: visual audit and changes (28 December 2026)

Measured in a test browser with sample activity, at fixed camera positions, before and after.
Not measured: speed on a real phone, and the look with live agents.

## What was found

Versions: Three.js 0.188, React Three Fiber 9.8, Motion 15. Drei is not used and was not added.
There was no post-processing.

| Level | Defect | Correction |
| --- | --- | --- |
| P1 | Floor, walls and paving close to white: exposure 1.05 with strong fill light | Exposure 0.92, less fill, mid-tone colours |
| P1 | Three materials for the whole office, no surface structure | Own roughness, metalness and grain per surface |
| P1 | No contact shadows, furniture seemed to float | Contact shadows at every level, ambient occlusion on High |
| P1 | Server cabinets and tool stations were plain boxes | Remodelled with panels, vents, units, handles, cables |
| P2 | Walls cast no shadow, so no daylight entered | Sunlight falls through the windows |
| P2 | A wall post stuck out into the front door | Posts end flush with the wall |
| P2 | Task bar covered the front corner of the office | New framing for wide and upright screens |
| P2 | Labels covered tool cards, and cards covered each other | Labels moved, cards stacked |
| P2 | Queued, working and waiting agents had the same dot | Ring, blue and amber; matching rings on the floor |
| P3 | Department and clothing colours like screen colours | Same hues, less saturated |
| P3 | Flat glass | More reflection at flat angles, frosted safety strip, thicker frames |

No P0 defects were found.

## Final settings

| Setting | Day | Night |
| --- | --- | --- |
| Tone mapping | ACES Filmic, sRGB output, exposure 0.92 | same |
| Hemisphere light | `#dcecff` / `#77716a`, 0.8 | `#8492bd` / `#3a3640`, 0.85 |
| Sun or moon | `#fff1dc`, 2.3, from (-17, 19, 10) | `#8fa6e6`, 0.55 |
| Reflections of the surroundings | 0.42 | 0.3 |
| Fog, walk mode only | `#c3dcec`, 28 to 92 m | `#131c36`, 28 to 92 m |

- Fog is off in the overview: the camera is more than 40 m away, so the suggested 22 to 65 m would
  have hidden the office itself.
- `PCFSoftShadowMap` no longer exists in this Three.js version. The office uses `PCFShadowMap`, which is
  filtered, with radius 2.6. Shadow maps: 1024 (Low), 2048 (Balanced), 4096 (High).
- The version also ships no GTAO or SSAO pass for WebGL. `scene/Depth.tsx` is a small one of our own:
  radius 0.35 m, 20 samples, strength 1.1, High only, with four samples per pixel against jagged edges.
- No bloom: the lights read well without it, and it would cost a pass on every frame.
- Perspective projection stays, because walk mode uses the same camera.
- Glass does not use transmission, which would draw the scene twice.

## Materials (roughness / metalness)

Desk wood 0.55 / 0, metal 0.30 / 0.75, server cabinet 0.42 / 0.35, plastic 0.48 / 0.05,
fabric 0.92 / 0, plaster 0.92 / 0, floor 0.78 with a relief map / 0. The full list is in
`scene/surface.ts`. Grain is computed in the shader (off on Low), so there are no new image files.

## Cost per frame in the overview

| | Before | After, Balanced | After, High |
| --- | --- | --- | --- |
| Draw calls | 119 | 123 | 135 |
| Triangles | 187,000 | 177,000 | 343,000 |

High redraws the shadows of moving people on every frame, which explains its count. Balanced has fewer
triangles than before, but each pixel does more work. The resolution still drops by itself on a slow device.

## Remaining limits

- People stay stylised; realistic humans would need licensed scans and far larger files.
- Monitor pictures look slightly softer on High, because they are tone mapped with the rest.
- Several tool cards can still overlap on a small screen when many tools run at once.
