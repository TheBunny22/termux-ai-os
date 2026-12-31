# AI Office HQ in 3D

The office on the Overview page. It reads the agent, tool, provider and approval registries and the
run events. It never decides an approval. The task bar starts and stops ordinary runs through the same API
as the Console.

| Part | File (in `frontend/src/features/overview/office`) |
| --- | --- |
| Live state from events | `officeModel.ts`, `useOfficeLive.ts` |
| Interface around the scene | `Office3D.tsx`, `OfficePanels.tsx` |
| Giving a task, its steps and its answer | `OfficePrompt.tsx`, `useOfficeTasks.ts` |
| Floor plan and walking routes | `scene/layout.ts` |
| What a person does, and their look | `scene/behaviour.ts` |
| Walk mode: the visitor, the grounds, the thumb stick | `scene/Visitor.tsx`, `scene/Campus.tsx`, `OfficeStick.tsx` |
| Models, merged into few meshes | `scene/assets.ts` |
| Pictures on monitors, kiosks and racks | `scene/screens.ts` |
| Scene, camera, light, frame loop | `scene/OfficeWorld.tsx`, `scene/Building.tsx`, `scene/Person.tsx` |
| Simple drawing without 3D | `OfficeFlat.tsx`, `OfficeScene.tsx`, `officeArt.tsx` |

## Models

`assets/people.glb` (839 kB) and `assets/furniture.glb` (953 kB) were made for this project with
Blender. They contain no third-party models, textures or motion data, so they need no attribution.

## Dependencies

`three`, `@react-three/fiber` and `motion` (all MIT). The 3D code loads only when the office opens.

## Giving a task

Each agent gets one new chat per visit to the page. Every real `run.tool_call` becomes a card that goes
from the desk to the tool station and returns with the result. A call that waits for approval goes to the
approval desk. The camera follows the task, also into work that is handed on, until somebody moves it.
Quick calls still travel the whole way, so a card can arrive a moment after its tool has finished.
Cards show the tool, the status and the duration, never arguments or results.

## Walking around

"Walk around" gives the person a character. Stick or W A S D walks, dragging looks around, and a tap on an
agent walks to them. Next to an agent, "Talk to" (or E) opens the task bar for that agent, so a
conversation is an ordinary run. Next to the tools, the providers or the approval desk the same button
opens their panel. Walls and furniture are solid. Nothing in this mode is stored, scored or simulated.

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
