# GSD Debug Knowledge Base

Resolved debug sessions. Used by `gsd-debugger` to surface known-pattern hypotheses at the start of new investigations.

---

## mobile-drawer-stepper-ui — Mobile drawer JS dependency + stepper label hiding
- **Date:** 2026-12-24T05:07:00Z
- **Error patterns:** drawer JS dependency, stepper label hidden, no-noscript fallback
- **Root cause(s):** Drawer uses React conditional rendering ({drawerOpen && (...)} at AppShell.tsx:290) — no HTML exists without JS; CSS hides stepper labels at <520px (index.css:1764-1766)
- **Fix:** Render drawer unconditionally with CSS class toggle (.drawer-hidden), JS toggles class instead of mounting/unmounting; added <noscript> fallback nav list; removed display:none from .step-label at <520px
- **Files changed:** frontend/src/components/layout/AppShell.tsx, frontend/src/components/ui/Icons.tsx, frontend/src/index.css
- **Why not caught:** No gate existed for this class — UI-only rendering dependency not covered by typecheck/lint/tests
- **Recurrence guard:** Regression test frontend/src/test/Stepper.test.tsx (Stepper renders all steps with current step active)
