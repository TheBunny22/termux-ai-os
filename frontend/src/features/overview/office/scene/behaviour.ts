/** What a person does in the scene. It follows from the agent's real state and nothing else. */
import type { Handoff, OfficeActivity, OfficeAgentView } from "../officeModel";
import type { OfficePlan, Spot } from "./layout";

export type Clip =
  | "sit_idle" | "sit_type" | "sit_look" | "sit_read" | "sit_write" | "sit_investigate" | "sit_talk"
  | "stand" | "talk" | "present" | "wait" | "celebrate" | "handoff" | "walk";

export type Prop = "document" | "folder" | null;

export interface Behaviour {
  /** Changes only when the person has to go somewhere else. */
  place: string;
  spot: Spot;
  seated: boolean;
  clip: Clip;
  prop: Prop;
}

const AT_DESK: Record<OfficeActivity, [Clip, Prop]> = {
  idle: ["sit_idle", null],
  queued: ["sit_idle", null],
  preparing: ["sit_read", "document"],
  thinking: ["sit_look", null],
  planning: ["sit_write", null],
  searching: ["sit_type", null],
  reading: ["sit_read", "document"],
  coding: ["sit_type", null],
  testing: ["sit_investigate", null],
  remembering: ["sit_read", "document"],
  delegating: ["sit_talk", null],
  tool: ["sit_type", null],
  processing: ["sit_look", null],
  approval: ["sit_idle", null],
  completed: ["sit_idle", null],
  failed: ["sit_investigate", null],
  cancelled: ["sit_idle", null],
};

export function behaviourOf(
  view: OfficeAgentView,
  views: readonly OfficeAgentView[],
  handoffs: readonly Handoff[],
  plan: OfficePlan,
): Behaviour | null {
  const seat = plan.seats.get(view.agent.agent_id);
  if (!seat) return null;
  if (view.activity === "approval") {
    const queue = views.filter((v) => v.activity === "approval");
    const slot = plan.approval.slots[queue.indexOf(view)];
    if (slot) return { place: `approval:${slot.x}`, spot: slot, seated: false, clip: "wait", prop: null };
  }
  if (view.activity === "delegating") {
    const task = handoffs.find((h) => h.fromAgentId === view.agent.agent_id && h.status === "active");
    const mate = task ? views.find((v) => v.agent.slug === task.toSlug) : undefined;
    const there = mate && mate !== view ? plan.seats.get(mate.agent.agent_id) : undefined;
    if (there) {
      return { place: `visit:${task!.toSlug}`, spot: there.visit, seated: false, clip: "handoff", prop: "folder" };
    }
  }
  const [clip, prop] = AT_DESK[view.activity];
  return { place: "desk", spot: seat, seated: true, clip, prop };
}

export interface Look {
  top: string;
  hair: string;
  beard: boolean;
  bottom: "slim" | "wide";
  extras: string[];
  colors: Record<string, string>;
  height: number;
}

const SKIN = ["#f1c7a5", "#dda27a", "#b97a52", "#8a5636", "#e8b48f", "#6b4128"];
const HAIR = ["#2a1c16", "#5a3722", "#1a1717", "#8a5530", "#3a2a24", "#a8743c", "#77716d"];
const STYLES = ["short", "bob", "curly", "side", "bun", "fade", "long"] as const;

const OUTFIT: Record<OfficeAgentView["department"], { top: string; extras: string[]; cloth: string; dark: string; light: string; bottom: string; accent: string }> = {
  orchestration: { top: "suit", extras: ["acc_headset"], cloth: "#27396b", dark: "#1b2950", light: "#4a62a5", bottom: "#222f59", accent: "#e09a2b" },
  research: { top: "turtleneck", extras: ["acc_glasses"], cloth: "#6b5596", dark: "#4d3c72", light: "#9582b8", bottom: "#33303f", accent: "#d9b25f" },
  engineering: { top: "hoodie", extras: ["acc_headphones"], cloth: "#b9743a", dark: "#8a5427", light: "#fbe6cc", bottom: "#2f4364", accent: "#35c2ad" },
  architecture: { top: "blazer", extras: ["acc_glasses"], cloth: "#46677f", dark: "#2b5272", light: "#7fa9c6", bottom: "#2a2d35", accent: "#e8683f" },
  quality: { top: "coat", extras: ["acc_glasses", "acc_lanyard"], cloth: "#4a76ab", dark: "#2b5fa3", light: "#9cc0ee", bottom: "#3a4152", accent: "#35a56b" },
  business: { top: "blazer", extras: ["acc_lanyard"], cloth: "#7d4a52", dark: "#68333d", light: "#c08a93", bottom: "#4a4038", accent: "#d9a936" },
  general: { top: "shirt", extras: ["acc_lanyard"], cloth: "#5c8aa8", dark: "#416a85", light: "#d5e3ec", bottom: "#4b5262", accent: "#3f8f5b" },
};

export function hashOf(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  return (h ^ (h >>> 13)) >>> 0;
}

/** The same agent always looks the same. `index` keeps colleagues from looking alike. */
export function lookOf(view: OfficeAgentView, index: number): Look {
  const h = hashOf(view.agent.agent_id);
  const outfit = OUTFIT[view.department];
  const hair = STYLES[index % STYLES.length]!;
  const shade = HAIR[(h + index * 3) % HAIR.length]!;
  return {
    top: `top_${outfit.top}`,
    hair: `hair_${hair}`,
    beard: ["short", "side", "fade"].includes(hair) && (h >>> 5) % 2 === 0,
    bottom: (h >>> 7) % 2 ? "wide" : "slim",
    // Large headphones and voluminous hair do not fit together.
    extras: outfit.extras.filter((e) => !(e === "acc_headphones" && ["curly", "long"].includes(hair))),
    height: 0.96 + ((h >>> 9) % 9) / 100,
    colors: {
      skin: SKIN[((h >>> 3) + index) % SKIN.length]!, hair: shade, brow: shade,
      top: outfit.cloth, topDark: outfit.dark, topLight: outfit.light, bottom: outfit.bottom, accent: outfit.accent,
      shoe: "#2a2321", sole: "#d8d5cf", eyewhite: "#eeeeee", eye: "#241a16", mouth: "#9a4f48", shirtWhite: "#e2e4e8",
      coat: "#dde1e6", coatShade: "#b9c1cb", dark: "#17191e",
    },
  };
}

/** "qh-engineering-lead" reads as "Engineering Lead" on the small name tags. */
export function displayName(name: string): string {
  if (/\s/.test(name) || !/[-_]/.test(name)) return name;
  const words = name.split(/[-_]+/).filter(Boolean);
  if (words.length > 1 && words[0]!.length <= 3) words.shift();
  return words.map((w) => (w.length <= 2 ? w.toUpperCase() : w[0]!.toUpperCase() + w.slice(1))).join(" ");
}
