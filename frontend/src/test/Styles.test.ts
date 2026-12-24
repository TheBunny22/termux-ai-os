import { describe, expect, it } from "vitest";
import css from "../index.css?raw";

const screens = import.meta.glob<string>(["../**/*.tsx", "!../test/**"], {
  query: "?raw",
  import: "default",
  eager: true,
});
const source = Object.values(screens).join("\n");

/** Names used as hooks only; they need no style of their own. */
const UNSTYLED = ["chat-md-h", "console-tool-block", "noscript-nav-item", "state-empty"];

function rule(selector: string): string {
  return css.split(`\n${selector} {`)[1]?.split("}")[0] ?? "";
}

describe("stylesheet", () => {
  it("defines every class name that a screen uses", () => {
    const used = [...source.matchAll(/className="([^"]+)"/g)].flatMap((m) => m[1]!.split(/\s+/));
    const defined = new Set([...css.matchAll(/\.([a-zA-Z][\w-]*)/g)].map((m) => m[1]));
    expect(used.length).toBeGreaterThan(300);
    expect([...new Set(used)].filter((c) => !defined.has(c) && !UNSTYLED.includes(c))).toEqual([]);
  });

  it("defines every colour and size variable that is used", () => {
    const all = css + source;
    const defined = new Set([...all.matchAll(/(--[\w-]+)"?\s*:/g)].map((m) => m[1]));
    const used = new Set([...all.matchAll(/var\((--[\w-]+)/g)].map((m) => m[1]));
    expect([...used].filter((v) => !defined.has(v))).toEqual([]);
  });

  it("lets the page scroll: the main area must not capture swipes", () => {
    expect(rule(".main-area")).toContain("display: flex");
    expect(rule(".main-area")).not.toMatch(/overflow|overscroll/);
    expect(rule(".app-shell")).toContain("overflow: clip");
  });

  it("gives cards the same padding on every screen width", () => {
    expect(rule(".section-card")).toContain("padding: var(--space-4)");
    expect(css).not.toMatch(/^ +\.(grouped|section|form|kpi)-card[^{]*\{[^}]*padding/m);
  });
});
