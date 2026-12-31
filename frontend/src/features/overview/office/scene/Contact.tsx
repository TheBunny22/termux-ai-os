import { useEffect, useMemo } from "react";
import type { OfficePlan } from "./layout";
import { picture } from "./screens";

const PER_METRE = 12;

/** Soft darkness where furniture and walls meet the floor. Drawn once, so it costs one flat picture. */
export function Contact({ plan, night }: { plan: OfficePlan; night: boolean }) {
  const { width, depth, blocked } = plan;
  const map = useMemo(() => {
    const p = picture(Math.round(width * PER_METRE), Math.round(depth * PER_METRE));
    p.draw((c, w, h) => {
      const kx = w / width;
      const kz = h / depth;
      const edge = 0.55;
      const sides: Array<[number, number, number, number, number, number, number, number]> = [
        [0, 0, 0, edge * kz, 0, 0, w, edge * kz], [0, h, 0, h - edge * kz, 0, h - edge * kz, w, edge * kz],
        [0, 0, edge * kx, 0, 0, 0, edge * kx, h], [w, 0, w - edge * kx, 0, w - edge * kx, 0, edge * kx, h],
      ];
      for (const [x0, y0, x1, y1, x, y, sw, sh] of sides) {
        const g = c.createLinearGradient(x0, y0, x1, y1);
        g.addColorStop(0, "rgba(22,18,14,0.24)");
        g.addColorStop(1, "rgba(22,18,14,0)");
        c.fillStyle = g;
        c.fillRect(x, y, sw, sh);
      }
      for (const b of blocked) {
        if (b.room) continue;
        // Many thin layers make a soft edge without a blur filter, which not every browser has.
        for (let i = 0; i < 9; i++) {
          const grow = 0.24 - i * 0.045;
          const hw = b.hw + grow;
          const hd = b.hd + grow;
          if (hw <= 0 || hd <= 0) continue;
          c.fillStyle = "rgba(22,18,14,0.075)";
          c.beginPath();
          c.roundRect((b.x - hw + width / 2) * kx, (b.z - hd + depth / 2) * kz, 2 * hw * kx, 2 * hd * kz, Math.max(0.02, grow + 0.08) * kx);
          c.fill();
        }
      }
    });
    return p.texture;
  }, [width, depth, blocked]);
  useEffect(() => () => map.dispose(), [map]);
  return (
    <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.0125, 0]} renderOrder={1}>
      <planeGeometry args={[width, depth]} />
      <meshBasicMaterial map={map} transparent opacity={night ? 1 : 0.92} depthWrite={false} />
    </mesh>
  );
}
