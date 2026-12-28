# AI Office HQ in 3D

The office on the Overview page. It reads the agent, tool, provider and approval registries and the
run events. It never changes a run and never decides an approval.

| Part | File (in `frontend/src/features/overview/office`) |
| --- | --- |
| Live state from events | `officeModel.ts`, `useOfficeLive.ts` |
| Interface around the scene | `Office3D.tsx`, `OfficePanels.tsx` |
| Floor plan and walking routes | `scene/layout.ts` |
| What a person does, and their look | `scene/behaviour.ts` |
| Models, merged into few meshes | `scene/assets.ts` |
| Pictures on monitors, kiosks and racks | `scene/screens.ts` |
| Scene, camera, light, frame loop | `scene/OfficeWorld.tsx`, `scene/Building.tsx`, `scene/Person.tsx` |
| Simple drawing without 3D | `OfficeFlat.tsx`, `OfficeScene.tsx`, `officeArt.tsx` |

## Models

`assets/people.glb` (839 kB) and `assets/furniture.glb` (953 kB) were made for this project with
Blender. They contain no third-party models, textures or motion data, so they need no attribution.

## Dependencies

`three`, `@react-three/fiber` and `motion` (all MIT). The 3D code loads only when the office opens.

## Quality

Low: 20 pictures per second. Balanced (default): 30. High: 60, and people cast real shadows. Drawing
stops while the office is off screen. The resolution drops by itself when a device is too slow. Without
WebGL 2, or when the scene fails to start, the simple drawing appears.

## Known limits

- The backend does not report provider fallback, latency per provider, or agent messages other than
  delegation, so the office does not show them.
- No agent tools exist for Terminal, Git, Playwright or databases, so they have no station.
- Departments follow from an agent's name and description; the registry does not store them.
- The meeting room is furniture only: nothing in the backend describes a meeting.
