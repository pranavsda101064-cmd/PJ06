import { useEffect, useRef } from "react";
import { Scene, classColor } from "../lib/api";

export default function Map2D({
  scene,
  pointsUrl,
  selectedId,
  onSelect,
  showCameras,
  showObjects,
}: {
  scene: Scene;
  pointsUrl: string;
  selectedId: string | null;
  onSelect: (id: string) => void;
  showCameras: boolean;
  showObjects: boolean;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const dataRef = useRef<{ pts: Float32Array; cols: Uint8Array } | null>(null);
  const viewRef = useRef({ scale: 1, ox: 0, oy: 0, w: 1, h: 1 });

  const draw = () => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, w, h);

    const lo = scene.points.bounds_min;
    const hi = scene.points.bounds_max;
    const spanX = Math.max(hi[0] - lo[0], 1e-6);
    const spanY = Math.max(hi[1] - lo[1], 1e-6);
    const pad = 26;
    const scale = Math.min((w - pad * 2) / spanX, (h - pad * 2) / spanY);
    const ox = pad + (w - pad * 2 - spanX * scale) / 2;
    const oy = pad + (h - pad * 2 - spanY * scale) / 2;
    viewRef.current = { scale, ox, oy, w, h };
    const toScreen = (x: number, y: number): [number, number] => [ox + (x - lo[0]) * scale, h - (oy + (y - lo[1]) * scale)];

    // faint extent frame
    ctx.strokeStyle = "#e4e4df";
    ctx.lineWidth = 1;
    ctx.strokeRect(ox, h - oy - spanY * scale, spanX * scale, spanY * scale);

    if (dataRef.current) {
      const { pts, cols } = dataRef.current;
      const step = Math.max(1, Math.floor(pts.length / 3 / 120000));
      for (let i = 0; i < pts.length; i += 3 * step) {
        const [sx, sy] = toScreen(pts[i], pts[i + 1]);
        ctx.fillStyle = "rgb(" + cols[i] + "," + cols[i + 1] + "," + cols[i + 2] + ")";
        ctx.globalAlpha = 0.75;
        ctx.fillRect(sx, sy, 1.4, 1.4);
      }
      ctx.globalAlpha = 1;
    }

    if (showCameras) {
      scene.cameras.forEach((cam) => {
        const [sx, sy] = toScreen(cam.center[0], cam.center[1]);
        const R = cam.rot_c2w;
        // view direction is +Z in camera space mapped into world
        const dirX = R[0][2];
        const dirY = R[1][2];
        const len = Math.hypot(dirX, dirY) || 1;
        const tip = toScreen(cam.center[0] + (dirX / len) * spanX * 0.03, cam.center[1] + (dirY / len) * spanY * 0.03);
        ctx.strokeStyle = "rgba(51,86,111,0.55)";
        ctx.beginPath();
        ctx.moveTo(sx, sy);
        ctx.lineTo(tip[0], tip[1]);
        ctx.stroke();
        ctx.fillStyle = "#33566f";
        ctx.beginPath();
        ctx.arc(sx, sy, 2.4, 0, Math.PI * 2);
        ctx.fill();
      });
    }

    if (showObjects) {
      scene.objects.forEach((obj) => {
        const [sx, sy] = toScreen(obj.centroid[0], obj.centroid[1]);
        const selected = obj.id === selectedId;
        const color = classColor(obj.class_name);
        ctx.beginPath();
        ctx.arc(sx, sy, selected ? 8 : 5, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.globalAlpha = selected ? 1 : 0.75;
        ctx.fill();
        ctx.globalAlpha = 1;
        ctx.strokeStyle = selected ? "#1f2328" : "rgba(31,35,40,0.35)";
        ctx.lineWidth = selected ? 2 : 1;
        ctx.stroke();
        ctx.fillStyle = "rgba(31,35,40,0.85)";
        ctx.font = "10px ui-monospace, monospace";
        ctx.fillText(obj.class_name, sx + 9, sy + 3);
      });
    }

    // scale bar
    const barWorld = spanX / 4;
    ctx.strokeStyle = "#b4b4ac";
    ctx.beginPath();
    ctx.moveTo(16, h - 14);
    ctx.lineTo(16 + barWorld * scale, h - 14);
    ctx.stroke();
    ctx.fillStyle = "#6b7280";
    ctx.font = "10px ui-monospace, monospace";
    ctx.fillText(barWorld.toFixed(2) + " units (relative scale)", 16, h - 20);
  };

  useEffect(() => {
    let cancelled = false;
    fetch(pointsUrl)
      .then((r) => r.arrayBuffer())
      .then((buf) => {
        if (cancelled) return;
        const stride = 15;
        const count = Math.floor(buf.byteLength / stride);
        const pts = new Float32Array(count * 3);
        const cols = new Uint8Array(count * 3);
        const dv = new DataView(buf);
        for (let i = 0; i < count; i++) {
          const o = i * stride;
          pts[i * 3] = dv.getFloat32(o, true);
          pts[i * 3 + 1] = dv.getFloat32(o + 4, true);
          pts[i * 3 + 2] = dv.getFloat32(o + 8, true);
          cols[i * 3] = dv.getUint8(o + 12);
          cols[i * 3 + 1] = dv.getUint8(o + 13);
          cols[i * 3 + 2] = dv.getUint8(o + 14);
        }
        dataRef.current = { pts, cols };
        draw();
      })
      .catch(() => undefined);
    const ro = new ResizeObserver(() => draw());
    if (canvasRef.current) ro.observe(canvasRef.current);
    return () => {
      cancelled = true;
      ro.disconnect();
    };
  }, [pointsUrl]);

  useEffect(() => {
    draw();
  }, [scene, selectedId, showCameras, showObjects]);

  const handleClick = (ev: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas || scene.objects.length === 0) return;
    const rect = canvas.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    const { scale, ox, oy, h } = viewRef.current;
    const lo = scene.points.bounds_min;
    let best: string | null = null;
    let bestDist = 14;
    scene.objects.forEach((obj) => {
      const sx = ox + (obj.centroid[0] - lo[0]) * scale;
      const sy = h - (oy + (obj.centroid[1] - lo[1]) * scale);
      const d = Math.hypot(sx - mx, sy - my);
      if (d < bestDist) {
        bestDist = d;
        best = obj.id;
      }
    });
    if (best) onSelect(best);
  };

  return <canvas ref={canvasRef} className="map2d" onClick={handleClick} />;
}
