# Design Rules — Termux AI OS

Mandatory UI/UX design and review rules derived from [design.md](../../design.md) and [dickwu/apple-design-skill](https://github.com/dickwu/apple-design-skill).

Apply these rules whenever creating, updating, or reviewing `frontend/` code, stylesheets, layouts, or visual components.

---

## 1. Core Principles (Always Enforce)

1. **Follow `design.md` tokens and system fonts:** Use the system font stack and monospace stack defined in `design.md`. Never embed SF font files, SF Symbols, Apple logos/trademarks, or external CDN fonts/icons.
2. **Meet the 4.5:1 contrast floor everywhere:** Every text/background pair must achieve **≥ 4.5:1** contrast in both light and dark modes (including secondary text, placeholders, badges, and buttons). Use semantic color tokens (`--label`, `--label-2`, `--bg-grouped`, `--bg-cell`, `--accent-fill`, `--accent-text`).
3. **Never rely on color alone:** Pair every status color (`online`, `offline`, `running`, `stopped`, `crashed`, `error`, `disabled`) with text and/or an icon.
4. **Touch & pointer ergonomics:** Mobile layouts (`< 900 px`, targeting Android Termux browsers down to `360 px`) must provide **44 × 44 px** minimum hit areas for interactive elements and respect `env(safe-area-inset-*)`. Desktop layouts (`≥ 900 px`) must provide visible keyboard focus indicators on every interactive element.
5. **Respect user preferences:** Support `prefers-color-scheme` (follow OS setting instead of adding unrequested theme toggles), `prefers-reduced-motion`, and reduced transparency fallbacks.
6. **Two-layer materials only:** Translucent/Liquid Glass styling is allowed **only** on navigation/control chrome (sidebar, toolbar, tab bar, sheets). Never place glass blur behind body text, cards, tables, logs, or console output.
7. **Restraint & clarity:** Max 1–2 prominent filled buttons per view. Start button labels with a verb (e.g., `Start Agent`, `Save Key`, `Refresh Status`). No heavy shadows, neon/rainbow gradients, thick colored borders, or thin weights for small text.
8. **Four mandatory UI states:** Every data-driven view must explicitly implement **Loading**, **Empty**, **Success**, and **Error** (with retry/recovery action).
9. **Security in UI:** Never store, echo, or log provider API keys or auth tokens in UI code, browser storage (`localStorage`, `sessionStorage`, IndexedDB), or `VITE_*` variables. Key inputs are strictly write-only.

---

## 2. Design Review Workflow (When Auditing UI or Code)

Grounded in `dickwu/apple-design-skill` (`SKILL.md` / `GEMINI.md`):

1. **Read `design.md` first** (and `.agents/skills/apple-design/SKILL.md` + relevant `references/hig/*.md` files if the skill is installed locally in the workspace).
2. **Audit across five lenses:**
   - Accessibility (contrast ratios, hit regions, focus, `aria-label`, dynamic text scaling, reduced motion)
   - Platform & web conventions (responsive `< 900 px` / `≥ 900 px` adaptation, grouped lists, button hierarchy, non-blocking errors)
   - Visual design & craft (hierarchy, spacing scale, concentric radii, restraint, zero generic template feel)
   - Interaction (immediate feedback, cancellation/retry, no dead tabs, smooth 0.3–0.4 s transitions)
   - Writing & clarity (concise verb-led buttons, honest status copy, no jargon leaks or stack traces)
3. **Use numbers, not adjectives:** Report concrete measurements (e.g., `12px #AAAAAA on #FFFFFF = 2.32:1, below 4.5:1`), exact CSS properties, and file/line locations.
4. **Cite or label as judgment:** When referencing a guideline from `apple-design-skill` or Apple's HIG, cite the guideline page/heading or state its source class (`Apple text`, `Computed`, `Skill suggestion`, `Project choice`). Never invent guidelines.
5. **Translate to React/TypeScript/CSS vocabulary:** Recommend concrete JSX/CSS/ARIA fixes rather than native SwiftUI/UIKit APIs.
6. **Structure review reports clearly:**
   - Tag findings as **Critical**, **High**, **Medium**, or **Low**
   - Sections: **Summary**, **Critical**, **Improvements**, **Craft notes**, **What works**, **Platform notes**
   - Do not over-critique strong designs; highlight what already works well.

---

## 3. Pre-Delivery Verification Checklist (Frontend Changes)

Before finishing any UI feature or redesign:

- Verify every changed text pair meets **≥ 4.5:1** contrast (run `node .agents/skills/apple-design/scripts/contrast.mjs` if installed, or compute relative luminance directly).
- Verify layout works cleanly at **`360 px` mobile** and **`1280 px` desktop** with zero horizontal overflow.
- Verify all four states (`loading`, `empty`, `success`, `error`) render and are covered by Vitest tests.
- Verify zero console/network errors in the browser.
- Run `npm run lint`, `npm run typecheck`, `npm test`, and `npm run build`.
