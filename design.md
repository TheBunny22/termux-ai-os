# Termux AI OS — Design System (`design.md`)

> **Reference Skill:** [dickwu/apple-design-skill](https://github.com/dickwu/apple-design-skill) (MIT-licensed cross-platform UI/UX design reviewer grounded in Apple's Human Interface Guidelines; independent project, not affiliated with or endorsed by Apple).  
> **Enforceable Rules:** [.agents/rules/design.md](.agents/rules/design.md)  
> **Scope:** Authoritative visual, layout, accessibility, typography, color, motion, and component specification for the **Termux AI OS** React + TypeScript + Vite web dashboard.

---

## 1. Design Philosophy

Termux AI OS pairs a **calm, Apple-HIG-inspired control-plane aesthetic** with **practical Android/Termux mobile usability**:

- **Clarity & restraint over decoration:** No heavy drop shadows, neon gradients, thick colored borders, or glass blur behind body text.
- **Two-layer hierarchy:** Content sits on clean opaque/standard surfaces; navigation chrome (bottom tab bar, sidebar, floating toolbars, sheets) forms a distinct functional layer above content.
- **System-first ergonomics:** Compact mobile viewports (Android Chrome / WebView, 360 px+) adopt mobile-native navigation and 44×44 px touch targets; wide viewports (≥ 900 px) switch smoothly to a left sidebar and top toolbar.
- **Offline-ready & privacy-respecting:** Zero external CDN font/icon requests (system font stack only), zero Apple logos/trademarks, and no embedded proprietary SF font files or SF Symbols.
- **Honest states:** Every data-driven module explicitly handles **Loading**, **Empty**, **Success**, and **Error** states (`AGENTS.md` Section 4).

> **Optional Local Skill Install (for full HIG reference & contrast script):**
> ```bash
> npx skills add dickwu/apple-design-skill -a antigravity
> # or clone for local reference scripts:
> # git clone https://github.com/dickwu/apple-design-skill.git .agents/skills/apple-design
> ```
> Apple's reproduced HIG text is not vendored into this repository; consult the upstream skill or [Apple Human Interface Guidelines](https://developer.apple.com/design/human-interface-guidelines/) directly when citing exact HIG passages.

---

## 2. Source Classes for Design Values

Following `dickwu/apple-design-skill/references/tokens.md`, label every numeric value by source class:

| Class | Meaning |
|-------|---------|
| **Apple text** | Published directly in Apple's Human Interface Guidelines. |
| **Computed** | Mathematically derived (e.g., WCAG contrast ratios). |
| **Skill suggestion** | Practical web/cross-platform choice from `apple-design-skill` where Apple provides no single number. |
| **Project choice** | Tailored specifically for Termux AI OS. |

---

## 3. Typography (System Font Stack Only)

- **Font stack (no external font loading, no embedded SF font files):**
  ```css
  font-family:
    system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial,
    sans-serif;
  ```
- **Monospace stack (for IDs, logs, JSON, timestamps):**
  ```css
  font-family:
    ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New",
    monospace;
  ```

### Type Scale (1 pt = 1 CSS px at default size, `rem = px / 16`)

*Source: Apple text (`typography.md › Specifications › iOS, iPadOS Dynamic Type sizes › Large (default)`).*

| Style | Weight | Size (px) | Leading (px) | Emphasized Weight | CSS (`rem`) |
|-------|--------|-----------|--------------|-------------------|-------------|
| Large Title | Regular (400) | 34 | 41 | Bold (700) | `2.125rem` |
| Title 1 | Regular (400) | 28 | 34 | Bold (700) | `1.75rem` |
| Title 2 | Regular (400) | 22 | 28 | Bold (700) | `1.375rem` |
| Title 3 | Regular (400) | 20 | 25 | Semibold (600) | `1.25rem` |
| Headline | Semibold (600) | 17 | 22 | Semibold (600) | `1.0625rem` |
| Body | Regular (400) | 17 | 22 | Semibold (600) | `1.0625rem` |
| Callout | Regular (400) | 16 | 21 | Semibold (600) | `1rem` |
| Subhead | Regular (400) | 15 | 20 | Semibold (600) | `0.9375rem` |
| Footnote | Regular (400) | 13 | 18 | Semibold (600) | `0.8125rem` |
| Caption 1 | Regular (400) | 12 | 16 | Semibold (600) | `0.75rem` |
| Caption 2 | Regular (400) | 11 | 13 | Semibold (600) | `0.6875rem` |

- **Legibility rules:** Minimum `11 px` on mobile (`10 px` desktop); avoid `Ultralight`/`Thin`/`Light` weights for small text. Scale with `rem` so OS/browser font scaling works cleanly.

---

## 4. Color System (Light & Dark Mode)

Respect the OS/browser `prefers-color-scheme` setting by default, with a user-requested **Light/Dark toggle button** in the top navbar (persisting only the non-secret `"light" | "dark"` UI preference in `localStorage`).

| Token | Light Mode | Dark Mode | Role | Source Class |
|-------|-----------|-----------|------|--------------|
| `--bg-grouped` | `#f2f2f7` | `#000000` | Outer canvas / grouped page background | Semantic name (skill ref) |
| `--bg-cell` | `#ffffff` | `#1c1c1e` | Cards, panels, grouped list rows | Semantic name (skill ref) |
| `--fill-2` | `rgba(120, 120, 128, 0.12)` | `rgba(120, 120, 128, 0.24)` | Tinted control fills, input fields | Skill suggestion |
| `--label` | `#000000` | `#ffffff` | Primary text | Semantic name (skill ref) |
| `--label-2` | `rgba(60, 60, 67, 0.73)` | `rgba(235, 235, 245, 0.65)` | Secondary text (≥ 4.5:1 on surfaces) | Computed |
| `--placeholder` | `rgba(60, 60, 67, 0.76)` | `rgba(235, 235, 245, 0.65)` | Input hints (≥ 4.5:1 on field fill) | Computed |
| `--accent` | `#007aff` | `#0a84ff` | Focus rings & icon accents (not body text) | Skill suggestion |
| `--accent-fill` | `#0071ec` | `#0974df` | Prominent button background (white text ≥ 4.5:1) | Computed |
| `--accent-text` | `#0062ce` | `#4da3ff` | Interactive blue text on surfaces (≥ 4.5:1) | Computed |

> **Note:** Raw `#007aff` with white text yields only ~4.02:1 contrast; use `--accent-fill` for filled buttons and `--accent-text` for text links so every text pair clears the 4.5:1 floor.

### Semantic Status Colors (Always Paired With Text or Icon)

Never communicate status (`running`, `stopped`, `crashed`, `error`, `disabled`, `online`, `offline`) by color alone — always pair with a text label and/or icon.

---

## 5. Accessibility, Contrast & Hit Regions

| Requirement | Value | Source Class |
|-------------|-------|--------------|
| Text contrast (all text, target floor) | **≥ 4.5:1** in both light & dark mode | Skill suggestion (stricter than Apple's 3:1 floor for ≥ 18 pt / bold) |
| Apple minimum large/bold text contrast | ≥ 3:1 | Apple text (`accessibility.md › Vision`) |
| Small custom text target | Aim for **≥ 7:1** | Apple text (`dark-mode.md › Dark Mode colors`) |
| Touch target (mobile / Android / iOS-like) | **44 × 44 px** default (28 × 28 px hard minimum) | Apple text (`accessibility.md › Mobility`, `buttons.md › Best practices`) |
| Pointer target (desktop / macOS-like) | 28 × 28 px default (20 × 20 px hard minimum) | Apple text (`accessibility.md › Mobility`) |
| Keyboard focus | Visible focus ring on every interactive control | Skill quality floor |
| Reduced motion | Respect `@media (prefers-reduced-motion: reduce)` | Skill quality floor |
| Reduced transparency | Respect reduced transparency / provide solid fallback surfaces | Skill quality floor |
| Icon-only controls | Must have `aria-label` or visually hidden accessible label | Web build rule |

---

## 6. Spacing, Radii, Layout & Motion

| Token Category | Value | Source Class |
|----------------|-------|--------------|
| Spacing scale | `4, 8, 12, 16, 20, 24, 32 px` | Skill suggestion |
| Corner radii | `10, 14, 22 px` (nested radii concentric with outer container) | Skill suggestion (`concentric` concept: Apple text) |
| Container margins | `16–20 px` (respect CSS `env(safe-area-inset-*)` on Android notches/bars) | Skill suggestion |
| Layout breakpoint | Bottom tab bar `< 900 px`; sidebar + top toolbar `≥ 900 px` | Skill suggestion (adapt by layout/size class, not UA sniffing) |
| Motion | `0.3–0.4 s`, `cubic-bezier(0.32, 0.72, 0, 1)` (short, purposeful, never blocks actions) | Skill suggestion |

### Liquid Glass / Translucent Materials

- **Allowed:** Functional chrome layer **only** — floating bottom tab bar, sidebar, top toolbar, modal/sheet chrome.
- **Forbidden:** Behind body text, inside agent cards, tables, logs, forms, or console output.
- Over bright/busy content, apply a dark dimming layer (35% opacity reference from `materials.md › Liquid Glass`) or solid opaque fallback when transparency is reduced.

---

## 7. Component & Pattern Guidelines

- **Buttons:** One or two **prominent** (primary filled) buttons per view. Start labels with a verb using title-style capitalization in English (e.g., `Start Agent`, `Save Provider`, `Retry Connection`). Use style—not oversized scale—to indicate emphasis.
- **Navigation:** Never hide or silently disable tabs without explanation. Planned modules (like in Phase 1) should clearly show status badges (`Planned`) or explain why an action is unavailable.
- **Lists & Settings:** Use grouped lists/sections for Settings & Security, Agent Details permissions, and Provider configuration.
- **Segmented Controls:** Use for switching between 2–5 equal peer views/modes (e.g., `Logs` / `Audit`, `Active` / `All` agents).
- **Alerts & Errors:** Never use modal alerts just to display passive informational messages. Use inline status banners/cards for errors with a clear recovery action (`Retry`).
- **Four Mandatory Data States:** Every data-driven module renders explicit **Loading**, **Empty**, **Success**, and **Error** components.

---

## 8. Anti-Patterns Checklist ("What Not to Ship")

- Heavy drop shadows, neon/rainbow gradients, or thick colored borders.
- Glassmorphism / blur behind readable body text, logs, or console output.
- Low-contrast gray text on gray surfaces failing `4.5:1`.
- Thin/light font weights on small UI copy or timestamps.
- More than two prominent primary buttons in one view.
- Long animations that delay the next user action.
- Color-only status indicators without text/icons.
- External CDN fonts/icons/images (breaks offline Termux usage).
- Apple logos, trademarks, or embedded SF font/SF Symbols files.
- Secrets, API keys, or auth tokens anywhere in UI code or browser storage.
