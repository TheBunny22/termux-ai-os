/**
 * Pictures on monitors, kiosks, server racks and floor signs. They show names and states that the
 * app really reports. Lines of "code" or "text" are plain bars, so nothing looks like real content.
 */
import { CanvasTexture, SRGBColorSpace } from "three";
import { ACTIVITY_META, callText, DEPARTMENTS, isBusy, STATIONS, type FeedEntry, type CallStatus, type OfficeAgentView, type StationId, type Tone, type ToolCall } from "../officeModel";
import { displayName, hashOf } from "./behaviour";

type Ctx = CanvasRenderingContext2D;
const FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';
const MONO = "ui-monospace, Menlo, Consolas, monospace";
export const TONE_COLOR: Record<Tone, string> = { ok: "#3ddc97", warning: "#ffb648", error: "#ff6b6b", muted: "#8b98ab" };

export interface Picture {
  texture: CanvasTexture;
  draw: (paint: (c: Ctx, w: number, h: number) => void) => void;
}

export function picture(width: number, height: number): Picture {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  const texture = new CanvasTexture(canvas);
  texture.colorSpace = SRGBColorSpace;
  texture.anisotropy = 4;
  return {
    texture,
    draw: (paint) => {
      if (!ctx) return;
      ctx.clearRect(0, 0, width, height);
      paint(ctx, width, height);
      texture.needsUpdate = true;
    },
  };
}

function write(c: Ctx, text: string, x: number, y: number, size: number, color: string, max = 9999, weight = 600, font = FONT) {
  c.font = `${weight} ${size}px ${font}`;
  c.fillStyle = color;
  let line = text;
  if (c.measureText(line).width > max) {
    while (line.length > 1 && c.measureText(`${line}…`).width > max) line = line.slice(0, -1);
    line += "…";
  }
  c.fillText(line, x, y);
}

function bar(c: Ctx, x: number, y: number, w: number, h: number, color: string, r = h / 2) {
  c.fillStyle = color;
  c.beginPath();
  c.roundRect(x, y, w, h, r);
  c.fill();
}

function windowFrame(c: Ctx, w: number, h: number, title: string, back: string, chrome: string, ink: string) {
  c.fillStyle = back;
  c.fillRect(0, 0, w, h);
  c.fillStyle = chrome;
  c.fillRect(0, 0, w, 34);
  ["#ff6058", "#ffbd2e", "#28c840"].forEach((dot, i) => bar(c, 14 + i * 20, 11, 12, 12, dot));
  write(c, title, 84, 24, 18, ink, w - 100);
}

const CODE = ["#7cc4ff", "#c792ea", "#a5e075", "#ffcb6b", "#8b98ab"];

/** The main monitor. `beat` moves on only while the agent works. */
export function paintWork(c: Ctx, w: number, h: number, view: OfficeAgentView, beat: number) {
  const seed = hashOf(view.agent.agent_id);
  const pick = (i: number, n: number) => (hashOf(`${seed}:${i}`) >>> 0) % n;
  const tool = view.tool ?? "";
  const color = DEPARTMENTS[view.department].color;
  switch (view.activity) {
    case "coding": {
      windowFrame(c, w, h, tool || "Editor", "#141a26", "#1e2636", "#c9d3e2");
      c.fillStyle = "#101520";
      c.fillRect(0, 34, 92, h);
      for (let i = 0; i < 8; i++) bar(c, 14, 54 + i * 26, 34 + pick(i, 34), 8, i === 2 ? "#4f9bff" : "#36415a");
      for (let i = 0; i < 11; i++) {
        const n = i + beat;
        let x = 112 + pick(n, 4) * 20;
        for (let k = 0; k < 2 + pick(n + 7, 3); k++) {
          const len = 28 + pick(n * 5 + k, 70);
          bar(c, x, 52 + i * 21, len, 9, CODE[pick(n * 3 + k, 5)]!);
          x += len + 10;
        }
      }
      if (beat % 2) bar(c, 112, 52 + 10 * 21 - 3, 4, 16, "#ffffff", 0);
      return;
    }
    case "testing":
      windowFrame(c, w, h, tool || "Checks", "#0b0f14", "#1b222c", "#c9d3e2");
      write(c, `> ${tool || "check"}`, 20, 70, 21, "#3ddc97", w - 40, 500, MONO);
      write(c, "running" + ".".repeat(1 + (beat % 3)), 20, 102, 21, "#c9d3e2", w - 40, 500, MONO);
      for (let i = 0; i < 6; i++) bar(c, 20, 128 + i * 24, 120 + pick(i + beat, 260), 9, "#33404f");
      return;
    case "searching":
      windowFrame(c, w, h, tool || "Browser", "#f6f8fb", "#dfe5ee", "#3a4658");
      bar(c, 24, 52, w - 48, 36, "#ffffff", 18);
      c.strokeStyle = "#7b9be0";
      c.lineWidth = 3;
      c.stroke();
      c.beginPath();
      c.arc(48, 69, 8, 0, 7);
      c.moveTo(54, 75);
      c.lineTo(60, 81);
      c.stroke();
      for (let i = 0; i < 4; i++) {
        const lit = beat % 4 === i;
        bar(c, 24, 108 + i * 44, 160 + pick(i, 160), 11, lit ? "#2f62d8" : "#9db4e6");
        bar(c, 24, 126 + i * 44, 280 + pick(i + 9, 150), 7, "#cbd3df");
      }
      return;
    case "reading":
    case "remembering":
    case "preparing":
      windowFrame(c, w, h, tool || "Documents", "#e8ecf2", "#d5dce6", "#3a4658");
      for (const [i, x] of [w / 2 - 210, w / 2 + 10].entries()) {
        bar(c, x, 50, 200, h - 40, "#ffffff", 4);
        bar(c, x + 20, 70, 110, 13, color);
        for (let k = 0; k < 8; k++) bar(c, x + 20, 100 + k * 20, 110 + pick(k + i * 9, 50), 7, k === beat % 8 && i === 0 ? "#f0b429" : "#c5cdd9");
      }
      return;
    case "planning":
      windowFrame(c, w, h, "Plan", "#f4f6fa", "#dfe5ee", "#3a4658");
      for (let i = 0; i < 5; i++) {
        bar(c, 34, 58 + i * 42, 24, 24, i < beat % 6 ? "#3aa675" : "#d5dbe5", 6);
        bar(c, 76, 64 + i * 42, 180 + pick(i, 180), 11, "#aab5c4");
      }
      return;
    case "queued":
    case "thinking":
    case "processing":
    case "tool":
    case "delegating": {
      windowFrame(c, w, h, tool || ACTIVITY_META[view.activity].label, "#111827", "#1c2536", "#c9d3e2");
      const cx = w / 2;
      const cy = h / 2 + 4;
      c.lineWidth = 11;
      c.lineCap = "round";
      c.strokeStyle = "#263248";
      c.beginPath();
      c.arc(cx, cy - 12, 50, 0, 7);
      c.stroke();
      c.strokeStyle = "#5b9bff";
      c.beginPath();
      c.arc(cx, cy - 12, 50, beat * 0.8, beat * 0.8 + 1.8);
      c.stroke();
      c.textAlign = "center";
      write(c, ACTIVITY_META[view.activity].label, cx, h - 26, 25, "#e6edf7", w - 40);
      c.textAlign = "left";
      return;
    }
    default: {
      const tone = view.activity === "approval" ? "warning" : ACTIVITY_META[view.activity].tone;
      const idle = view.activity === "idle";
      const g = c.createLinearGradient(0, 0, w, h);
      g.addColorStop(0, view.activity === "failed" ? "#5a1f27" : idle ? "#22304a" : "#183a34");
      g.addColorStop(1, "#0f1624");
      c.fillStyle = g;
      c.fillRect(0, 0, w, h);
      c.textAlign = "center";
      write(c, ACTIVITY_META[view.activity].label, w / 2, h / 2 + 6, 46, idle ? "#b9c6da" : TONE_COLOR[tone], w - 60, 700);
      write(c, tool || displayName(view.agent.name), w / 2, h / 2 + 46, 23, "#93a2b8", w - 60, 500);
      c.textAlign = "left";
    }
  }
}

/** The second monitor: what this agent really did last. */
export function paintLog(c: Ctx, w: number, h: number, view: OfficeAgentView, feed: readonly FeedEntry[]) {
  c.fillStyle = "#0f1521";
  c.fillRect(0, 0, w, h);
  c.fillStyle = DEPARTMENTS[view.department].color;
  c.fillRect(0, 0, w, 46);
  write(c, displayName(view.agent.name), 18, 32, 25, "#ffffff", w - 36, 700);
  write(c, view.model.split("/").pop() ?? view.model, 18, 78, 20, "#9fb0c8", w - 36, 500);
  const rows = feed.filter((f) => f.agentId === view.agent.agent_id).slice(0, 5);
  if (rows.length === 0) write(c, "No activity yet", 18, 126, 23, "#8b98ab", w - 36, 500);
  rows.forEach((row, i) => {
    bar(c, 18, 105 + i * 36, 12, 12, TONE_COLOR[row.tone]);
    write(c, row.text, 42, 119 + i * 36, 21, i === 0 ? "#f1f5fb" : "#a9b6c9", w - 58, 500);
  });
}

export function paintBoard(c: Ctx, w: number, h: number, views: readonly OfficeAgentView[], live: boolean) {
  c.fillStyle = "#0d1422";
  c.fillRect(0, 0, w, h);
  write(c, "Team", 40, 72, 46, "#ffffff", 400, 700);
  c.textAlign = "right";
  const busy = views.filter((v) => isBusy(v.activity)).length;
  write(c, live ? `${busy} of ${views.length} working` : "Not live", w - 40, 70, 32, live && busy ? "#ffb648" : "#93a2b8", 420, 600);
  c.textAlign = "left";
  const per = views.length > 6 ? 2 : 1;
  const shown = views.slice(0, 12);
  const wide = (w - 80 - (per - 1) * 24) / per;
  shown.forEach((v, i) => {
    const x = 40 + (i % per) * (wide + 24);
    const y = 104 + Math.floor(i / per) * 74;
    bar(c, x, y, wide, 62, "#182235", 12);
    c.fillStyle = DEPARTMENTS[v.department].color;
    c.fillRect(x, y + 12, 7, 38);
    const meta = ACTIVITY_META[v.activity];
    write(c, displayName(v.agent.name), x + 26, y + 41, 29, "#e8eef8", wide * 0.56, 600);
    c.textAlign = "right";
    write(c, meta.label, x + wide - 22, y + 41, 27, TONE_COLOR[v.activity === "idle" ? "muted" : meta.tone], wide * 0.36, 600);
    c.textAlign = "left";
  });
}

const GLYPH: Record<StationId, (c: Ctx) => void> = {
  web: (c) => {
    c.arc(0, 0, 42, 0, 7);
    c.moveTo(-42, 0);
    c.lineTo(42, 0);
    c.moveTo(18, 0);
    c.ellipse(0, 0, 18, 42, 0, 0, 7);
  },
  files: (c) => {
    c.moveTo(-44, -28);
    c.lineTo(-12, -28);
    c.lineTo(-2, -16);
    c.lineTo(44, -16);
    c.lineTo(44, 32);
    c.lineTo(-44, 32);
    c.closePath();
  },
  checks: (c) => {
    c.arc(0, 0, 42, 0, 7);
    c.moveTo(-18, 2);
    c.lineTo(-4, 17);
    c.lineTo(22, -14);
  },
  memory: (c) => {
    for (const y of [-26, 0, 26]) {
      c.moveTo(38, y);
      c.ellipse(0, y, 38, 13, 0, 0, 7);
    }
    c.moveTo(-38, -26);
    c.lineTo(-38, 26);
    c.moveTo(38, -26);
    c.lineTo(38, 26);
  },
  teamwork: (c) => {
    for (const x of [-22, 22]) {
      c.moveTo(x + 14, -18);
      c.arc(x, -18, 14, 0, 7);
      c.moveTo(x - 22, 34);
      c.arc(x, 34, 22, Math.PI, 0);
    }
  },
  extensions: (c) => {
    c.rect(-38, -38, 32, 32);
    c.rect(6, -38, 32, 32);
    c.rect(-38, 6, 32, 32);
    c.moveTo(38, 22);
    c.arc(22, 22, 16, 0, 7);
  },
  other: (c) => {
    c.arc(0, 0, 16, 0, 7);
    for (let i = 0; i < 8; i++) {
      const a = (i * Math.PI) / 4;
      c.moveTo(Math.cos(a) * 28, Math.sin(a) * 28);
      c.lineTo(Math.cos(a) * 42, Math.sin(a) * 42);
    }
  },
};

export const STATION_COLOR: Record<StationId, string> = {
  web: "#3b82f6", files: "#e0a030", checks: "#2fa36b", memory: "#9061d6", teamwork: "#e0654f", extensions: "#14a3a3", other: "#64748b",
};

export function paintStation(c: Ctx, w: number, h: number, id: StationId, tools: readonly string[], active: string | null, last: string | null) {
  c.fillStyle = active ? STATION_COLOR[id] : "#152033";
  c.fillRect(0, 0, w, h);
  c.save();
  c.translate(76, h / 2);
  c.strokeStyle = active ? "#ffffff" : STATION_COLOR[id];
  c.lineWidth = 8;
  c.lineJoin = "round";
  c.lineCap = "round";
  c.beginPath();
  GLYPH[id](c);
  c.stroke();
  c.restore();
  write(c, STATIONS[id], 142, h / 2 - 16, 34, "#ffffff", w - 160, 700);
  write(c, active ?? last ?? `${tools.length} ${tools.length === 1 ? "tool" : "tools"}`, 142, h / 2 + 26, 27, active ? "#ffffff" : "#93a2b8", w - 160, 600);
}

export const CALL_COLOR: Record<CallStatus, string> = {
  running: "#4f9bff", waiting: "#ffb648", ok: "#3ddc97", failed: "#ff6b6b", skipped: "#8b98ab",
};

/** The card that travels between a desk and a tool station. */
export function paintCall(c: Ctx, w: number, h: number, call: ToolCall) {
  const color = CALL_COLOR[call.status];
  bar(c, 3, 3, w - 6, h - 6, "#101827", 26);
  c.strokeStyle = color;
  c.lineWidth = 6;
  c.stroke();
  bar(c, 28, h / 2 - 13, 26, 26, color);
  write(c, call.tool, 74, h / 2 - 8, 38, "#ffffff", w - 100, 700, MONO);
  write(c, callText(call), 74, h / 2 + 36, 31, color, w - 100, 600);
}

export function paintRack(c: Ctx, w: number, h: number, name: string, status: string, color: string) {
  c.fillStyle = "#0f1521";
  c.beginPath();
  c.roundRect(0, 0, w, h, 14);
  c.fill();
  c.fillStyle = color;
  c.fillRect(0, h - 10, w, 10);
  c.textAlign = "center";
  write(c, name, w / 2, 52, 42, "#ffffff", w - 24, 700);
  write(c, status, w / 2, 94, 27, color, w - 24, 600);
  c.textAlign = "left";
}

export function paintFloorName(c: Ctx, w: number, h: number, name: string, color: string) {
  c.textAlign = "center";
  c.letterSpacing = "3px";
  write(c, name.toUpperCase(), w / 2, h * 0.7, h * 0.56, color, w - 10, 700);
  c.textAlign = "left";
}

function seeded(seed: number) {
  let s = seed;
  return () => (s = (s * 16807) % 2147483647) / 2147483647;
}

const PLANK_ROWS = 14;

/** Call `each` for every plank with its box and three steady random numbers. */
function planks(w: number, h: number, each: (x: number, y: number, pw: number, ph: number, next: () => number) => void) {
  const next = seeded(11);
  const ph = h / PLANK_ROWS;
  const pw = w / 2;
  for (let r = 0; r < PLANK_ROWS; r++) {
    const shift = (r * 0.37) % 1;
    for (let k = 0; k < 2; k++) {
      // The same plank on both sides of the edge keeps the pattern seamless.
      const seed = Math.floor(next() * 1e6) + 1;
      for (const wrap of [-w, 0, w]) each((k + shift) * pw + wrap, r * ph, pw, ph, seeded(seed));
    }
  }
}

/** Oiled oak. */
export function paintPlanks(c: Ctx, w: number, h: number) {
  planks(w, h, (x, y, pw, ph, next) => {
    c.fillStyle = `hsl(${29 + next() * 4} ${17 + next() * 6}% ${49 + next() * 8}%)`;
    c.fillRect(x, y, pw, ph);
    for (let g = 0; g < 26; g++) {
      c.globalAlpha = 0.05 + next() * 0.09;
      c.fillStyle = next() > 0.35 ? "#4d3520" : "#c9a87e";
      const gx = x + next() * pw * 0.6;
      c.fillRect(gx, y + next() * ph, Math.min(pw * (0.25 + next() * 0.7), x + pw - gx), 0.6 + next() * 1.3);
    }
    c.globalAlpha = 0.55;
    c.fillStyle = "#3c2a1b";
    c.fillRect(x, y, 1.6, ph);
    c.fillRect(x, y, pw, 1.4);
    c.globalAlpha = 1;
  });
}

/** Height and roughness of the same planks: lower joints, some boards duller than others. */
export function paintPlankRelief(c: Ctx, w: number, h: number) {
  planks(w, h, (x, y, pw, ph, next) => {
    const v = Math.round(205 + next() * 45);
    c.fillStyle = `rgb(${v} ${v} ${v})`;
    c.fillRect(x, y, pw, ph);
    for (let g = 0; g < 14; g++) {
      c.fillStyle = `rgb(0 0 0 / ${0.03 + next() * 0.07})`;
      c.fillRect(x + next() * pw * 0.4, y + next() * ph, pw * 0.55, 1);
    }
    c.fillStyle = "#4a4a4a";
    c.fillRect(x, y, 2, ph);
    c.fillRect(x, y, pw, 2);
  });
}

/** Loop pile carpet in tiles of half a metre. */
export function paintWeave(c: Ctx, w: number, h: number) {
  const next = seeded(5);
  for (let ty = 0; ty < 2; ty++) {
    for (let tx = 0; tx < 2; tx++) {
      const v = (tx + ty) % 2 ? 222 : 230;
      c.fillStyle = `rgb(${v} ${v} ${v})`;
      c.fillRect((tx * w) / 2, (ty * h) / 2, w / 2, h / 2);
    }
  }
  for (let i = 0; i < 9000; i++) {
    c.fillStyle = next() > 0.5 ? `rgb(255 255 255 / ${next() * 0.24})` : `rgb(0 0 0 / ${next() * 0.17})`;
    c.fillRect(next() * w, next() * h, 1.6, 1.6);
  }
  c.fillStyle = "rgb(0 0 0 / 0.13)";
  for (const at of [0, w / 2]) {
    c.fillRect(at, 0, 1, h);
    c.fillRect(0, at, w, 1);
  }
}

/** Raised floor of a server room: steel tiles of 60 cm with speckled covering. */
export function paintTiles(c: Ctx, w: number, h: number) {
  const next = seeded(15);
  c.fillStyle = "#c9c9c9";
  c.fillRect(0, 0, w, h);
  for (let i = 0; i < 2600; i++) {
    c.fillStyle = next() > 0.5 ? "rgb(255 255 255 / 0.28)" : "rgb(0 0 0 / 0.16)";
    c.fillRect(next() * w, next() * h, 1.5, 1.5);
  }
  c.fillStyle = "#5e5e5e";
  c.fillRect(0, 0, w, 3);
  c.fillRect(0, 0, 3, h);
}

export function paintGrass(c: Ctx, w: number, h: number) {
  const next = seeded(9);
  c.fillStyle = "#6f9152";
  c.fillRect(0, 0, w, h);
  for (let i = 0; i < 2600; i++) {
    c.fillStyle = `hsl(${84 + next() * 16} ${26 + next() * 10}% ${35 + next() * 13}%)`;
    c.fillRect(next() * w, next() * h, 1.6, 3 + next() * 5);
  }
}

export function paintPaving(c: Ctx, w: number, h: number) {
  const next = seeded(21);
  c.fillStyle = "#7f7b73";
  c.fillRect(0, 0, w, h);
  for (let r = 0; r < 4; r++) {
    for (let k = -1; k < 3; k++) {
      c.fillStyle = `hsl(38 ${6 + next() * 5}% ${60 + next() * 8}%)`;
      c.fillRect(k * (w / 2) + (r % 2) * (w / 4) + 2, r * (h / 4) + 2, w / 2 - 4, h / 4 - 4);
    }
  }
}

export function paintFacade(c: Ctx, w: number, h: number, night: boolean) {
  const next = seeded(47);
  c.fillStyle = night ? "#1b2747" : "#8fa6b5";
  c.fillRect(0, 0, w, h);
  for (let r = 0; r < 12; r++) {
    for (let k = 0; k < 7; k++) {
      c.fillStyle = night ? (next() > 0.6 ? "#ffd98a" : "#26345c") : next() > 0.5 ? "#b9cdd9" : "#6f8a9c";
      c.fillRect(8 + k * 35, 6 + r * 21, 24, 13);
    }
  }
}

/** Soft shadow of the whole building. */
export function paintGround(c: Ctx, w: number) {
  c.filter = "blur(22px)";
  c.fillStyle = "#141c2b";
  c.fillRect(w * 0.16, w * 0.16, w * 0.68, w * 0.68);
  c.filter = "none";
}

/** Sky and a far skyline behind the windows. */
export function paintOutside(c: Ctx, w: number, h: number, night: boolean) {
  const g = c.createLinearGradient(0, 0, 0, h);
  if (night) {
    g.addColorStop(0, "#0b1430");
    g.addColorStop(0.7, "#2a3a6b");
    g.addColorStop(1, "#6a5b8f");
  } else {
    g.addColorStop(0, "#7fa9c9");
    g.addColorStop(0.7, "#b4cddb");
    g.addColorStop(1, "#cfd3cc");
  }
  c.fillStyle = g;
  c.fillRect(0, 0, w, h);
  for (const [layer, tint] of (night ? ["#26345c", "#17213f"] : ["#9db6c6", "#7f9bae"]).entries()) {
    const next = seeded(31 + layer * 17);
    for (let x = 0; x < w; ) {
      const bw = 26 + next() * 46;
      const bh = h * (0.16 + next() * (0.42 - layer * 0.12));
      c.fillStyle = tint;
      c.fillRect(x, h - bh, bw, bh);
      if (night) {
        c.fillStyle = "#ffd98a";
        for (let k = 0; k < 9; k++) if (next() > 0.45) c.fillRect(x + 4 + next() * (bw - 10), h - bh + 6 + next() * (bh - 12), 3, 4);
      }
      x += bw + 3;
    }
  }
}
