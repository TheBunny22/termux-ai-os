import { useSyncExternalStore } from "react";

export type Detail = "flat" | "low" | "balanced" | "high";

export const DETAILS: Record<Detail, string> = {
  low: "Low (saves battery)",
  balanced: "Balanced",
  high: "High",
  flat: "Simple drawing, no 3D",
};

const KEY = "office-detail";

export function readDetail(): Detail {
  try {
    const saved = window.localStorage.getItem(KEY);
    return saved && saved in DETAILS ? (saved as Detail) : "balanced";
  } catch {
    return "balanced";
  }
}

export function saveDetail(detail: Detail): void {
  try {
    window.localStorage.setItem(KEY, detail);
  } catch {
    // Without storage the choice holds until the page closes.
  }
}

export function can3D(): boolean {
  if (typeof WebGL2RenderingContext === "undefined") return false;
  try {
    const context = document.createElement("canvas").getContext("webgl2");
    context?.getExtension("WEBGL_lose_context")?.loseContext();
    return context !== null;
  } catch {
    return false;
  }
}

const DARK = "(prefers-color-scheme: dark)";

function watchTheme(changed: () => void): () => void {
  const media = window.matchMedia?.(DARK);
  const observer = new MutationObserver(changed);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  media?.addEventListener?.("change", changed);
  return () => {
    observer.disconnect();
    media?.removeEventListener?.("change", changed);
  };
}

function isNight(): boolean {
  const theme = document.documentElement.dataset.theme;
  return theme === "dark" || (theme !== "light" && Boolean(window.matchMedia?.(DARK).matches));
}

/** The office is by day in the light theme and by night in the dark one. */
export function useNight(): boolean {
  return useSyncExternalStore(watchTheme, isNight, () => false);
}

const STILL = "(prefers-reduced-motion: reduce)";

export function wantsStillness(): boolean {
  return Boolean(window.matchMedia?.(STILL).matches);
}
