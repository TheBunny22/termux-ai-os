---
status: resolved
trigger: "Mobile drawer relies on JS state; if JS fails to load, mobile users lose secondary navigation access. Stepper mobile override hides step labels below 899px - step numbers still visible."
created: 2026-12-24T05:00:00Z
updated: 2026-12-24T05:07:00Z
---

## Current Focus

hypothesis: "Two separate UI accessibility risks exist: (R1) drawer nav disappears without JS; (R2) stepper labels hidden on mobile."
test: "Inspect current drawer implementation and stepper CSS to confirm root causes."
expecting: "Confirm both risks are real and identify fixable root causes."
next_action: "Read current AppShell.tsx and index.css stepper CSS to verify current state."

## Symptoms

expected: "Mobile secondary navigation remains accessible without JS; stepper shows labels on all screen sizes."
actual: "Drawer nav requires JS toggle state; stepper labels hidden at <899px via .wizard-step-pill .step-label { display: none; }."
errors: []
reproduction: "1. Disable JS in browser, open mobile view - no nav drawer access. 2. Open wizard on <899px screen - stepper shows only numbers, no text labels."
started: 2026-12-24

## Eliminated
<!-- APPEND only - prevents re-investigating -->

## Evidence
<!-- APPEND only - facts discovered -->

- timestamp: 2026-12-24T05:00:00Z
  checked: "Read AppShell.tsx drawer implementation"
  found: "Drawer is purely conditional rendered ({drawerOpen && ...}) with no server-rendered fallback nav."
  implication: "R1 confirmed: drawer requires JS to render."

- timestamp: 2026-12-24T05:00:00Z
  checked: "Read index.css stepper media query at <520px"
  found: ".wizard-step-pill .step-label { display: none; } inside @media (max-width: 520px)"
  implication: "R2 confirmed: stepper labels hidden on small screens."

## Resolution

root_cause: ["R1: Drawer uses React conditional rendering ({drawerOpen && (...)} at AppShell.tsx:290) — no HTML exists without JS. R2: CSS hides stepper labels at <520px (index.css:1764-1766)."]
fix: ["R1: Render drawer unconditionally with CSS class toggle (.drawer-hidden), JS toggles class instead of mounting/unmounting. Added <noscript> fallback nav list. R2: Removed display:none from .step-label at <520px, labels now visible with overflow-wrap."]
verification: ["npm run typecheck: pass. npm run lint: pass. npm test: 43 passed/11 files. npm run build: built successfully."]
files_changed: ["frontend/src/components/layout/AppShell.tsx", "frontend/src/components/ui/Icons.tsx", "frontend/src/index.css"]
