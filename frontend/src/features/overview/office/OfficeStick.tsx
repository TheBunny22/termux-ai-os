import { useRef, type PointerEvent, type RefObject } from "react";
import type { StickState } from "./scene/Visitor";

const REACH = 42;

/** Thumb stick for walking. The keys W A S D and the arrow keys do the same. */
export function OfficeStick({ stick }: { stick: RefObject<StickState> }) {
  const knob = useRef<HTMLSpanElement>(null);
  const finger = useRef<number | null>(null);

  const set = (x: number, y: number) => {
    const far = Math.max(1, Math.hypot(x, y));
    stick.current.x = x / far;
    stick.current.y = -y / far;
    if (knob.current) knob.current.style.transform = `translate(${(x / far) * REACH}px, ${(y / far) * REACH}px)`;
  };
  const point = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    set((e.clientX - box.left - box.width / 2) / REACH, (e.clientY - box.top - box.height / 2) / REACH);
  };
  const end = (e: PointerEvent) => {
    if (e.pointerId !== finger.current) return;
    finger.current = null;
    set(0, 0);
  };
  return (
    <div
      className="hq-stick"
      role="img"
      aria-label="Walking stick. On a keyboard use W, A, S and D."
      onPointerDown={(e) => {
        finger.current = e.pointerId;
        e.currentTarget.setPointerCapture?.(e.pointerId);
        point(e);
      }}
      onPointerMove={(e) => {
        if (e.pointerId === finger.current) point(e);
      }}
      onPointerUp={end}
      onPointerCancel={end}
      onLostPointerCapture={end}
    >
      <span ref={knob} />
    </div>
  );
}
