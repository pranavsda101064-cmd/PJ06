import { useEffect, useRef } from "react";
import { Scene, classColor } from "../lib/api";
import { buildWorldBasis, worldToTopDown } from "../lib/coords";

export default function Map2D({
  scene,
  pointsUrl,
  mapanythingUrl,
  selectedId,
  onSelect,
  showCameras,
  showObjects,
  showMapAnything = false,
}: {
  scene: Scene;
  pointsUrl: string;
  mapanythingUrl?: string;
  selectedId: string | null;
  onSelect: (id: string) => void;
  showCameras: boolean;
  showObjects: boolean;
  showMapAnything?: boolean;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const dataRef = useRef<{ pts: Float32Array; cols: Uint8Array; lo: [number, number]; hi: [number, number] } | null>(null);
  const maDataRef = useRef<{ pts: Float32Array; cols: Uint8Array; lo: [number, number]; hi: [number, number] } | null>(null);
  const viewRef = useRef({ scale: 1, ox: 0, oy: 0, w: 1, h: 1, lo: [0, 0] as [number, number] });

  const robustXY = (pts: Float32Array): { lo: [number, number]; hi: [number, number] } => {
    const n = Math.floor(pts.length / 3);
    if (n < 10) {
      const basis = buildWorldBasis(scene);
      const a = worldToTopDown(scene.points.bounds_min, basis);
      const b = worldToTopDown(scene.points.bounds_max, basis);
      return {
        lo: [Math.min(a[0], b[0]), Math.min(a[1], b[1])],
        hi: [Math.max(a[0], b[0]), Math.max(a[1], b[1])],
      };
    }
    const stride = Math.max(1, Math.floor(n / 4096));
    const xs: number[] = [];
    const ys: number[] = [];
    for (let i = 0; i < n; i += stride) {
      const x = pts[i * 3];
      const y = pts[i * 3 + 1];
      if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
      xs.push(x);
      ys.push(y);
    }
    if (xs.length < 4) return { lo: [-1, -1], hi: [1, 1] };
    xs.sort((a, b) => a - b);
    ys.sort((a, b) => a - b);
    const axisRange = (arr: number[]): [number, number] => {
      const m = arr.length;
      const p5 = arr[Math.floor(m * 0.05)];
      const p25 = arr[Math.floor(m * 0.25)];
      const p75 = arr[Math.min(m - 1, Math.ceil(m * 0.75))];
      const p95 = arr[Math.min(m - 1, Math.ceil(m * 0.95))];
      const iqr = p75 - p25;
      if (iqr > 1e-6) {
        const lo = Math.max(arr[0], p25 - 1.5 * iqr);
        const hi = Math.min(arr[m - 1], p75 + 1.5 * iqr);
        if (hi > lo) return [lo, hi];
      }
      return [p5, p95];
    };
    const [xLo, xHi] = axisRange(xs);
    const [yLo, yHi] = axisRange(ys);
    return { lo: [xLo, yLo], hi: [xHi, yHi] };
  };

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

    const basis = buildWorldBasis(scene);
    const activeData = showMapAnything && maDataRef.current && (!dataRef.current || dataRef.current.pts.length / 3 < 500)
      ? maDataRef.current
      : dataRef.current;
    const fallbackA = worldToTopDown(scene.points.bounds_min, basis);
    const fallbackB = worldToTopDown(scene.points.bounds_max, basis);
    const lo = activeData ? activeData.lo : [Math.min(fallbackA[0], fallbackB[0]), Math.min(fallbackA[1], fallbackB[1])];
    const hi = activeData ? activeData.hi : [Math.max(fallbackA[0], fallbackB[0]), Math.max(fallbackA[1], fallbackB[1])];
    const spanX = Math.max(hi[0] - lo[0], 1e-6);
    const spanY = Math.max(hi[1] - lo[1], 1e-6);
    const pad = 26;
    const scale = Math.min((w - pad * 2) / spanX, (h - pad * 2) / spanY);
    const ox = pad + (w - pad * 2 - spanX * scale) / 2;
    const oy = pad + (h - pad * 2 - spanY * scale) / 2;
    viewRef.current = { scale, ox, oy, w, h, lo: [lo[0], lo[1]] };
    const toScreen = (x: number, y: number): [number, number] => [ox + (x - lo[0]) * scale, h - (oy + (y - lo[1]) * scale)];

    // faint extent frame
    ctx.strokeStyle = "#e4e4df";
    ctx.lineWidth = 1;
    ctx.strokeRect(ox, h - oy - spanY * scale, spanX * scale, spanY * scale);

    if (showMapAnything && maDataRef.current) {
      const { pts, cols } = maDataRef.current;
      const step = Math.max(1, Math.floor(pts.length / 3 / 120000));
      ctx.globalAlpha = 0.65;
      for (let i = 0; i < pts.length; i += 3 * step) {
        const [sx, sy] = toScreen(pts[i], pts[i + 1]);
        ctx.fillStyle = "rgb(" + cols[i] + "," + cols[i + 1] + "," + cols[i + 2] + ")";
        ctx.fillRect(sx, sy, 1.4, 1.4);
      }
      ctx.globalAlpha = 1;
    }

    if (dataRef.current) {
      const { pts, cols } = dataRef.current;
      const step = Math.max(1, Math.floor(pts.length / 3 / 120000));
      ctx.globalAlpha = 0.85;
      for (let i = 0; i < pts.length; i += 3 * step) {
        const [sx, sy] = toScreen(pts[i], pts[i + 1]);
        ctx.fillStyle = "rgb(" + cols[i] + "," + cols[i + 1] + "," + cols[i + 2] + ")";
        ctx.fillRect(sx, sy, 1.6, 1.6);
      }
      ctx.globalAlpha = 1;
    }

    if (showCameras) {
      scene.cameras.forEach((cam) => {
        const [cx, cy] = worldToTopDown(cam.center, basis);
        const [sx, sy] = toScreen(cx, cy);
        const R = cam.rot_c2w;
        // view direction is +Z in camera space mapped into gravity-aligned horizontal plane
        const [dirX, dirY] = worldToTopDown([R[0][2], R[1][2], R[2][2]], basis);
        const len = Math.hypot(dirX, dirY) || 1;
        const tip = toScreen(cx + (dirX / len) * spanX * 0.03, cy + (dirY / len) * spanY * 0.03);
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
        const [ox2, oy2] = worldToTopDown(obj.centroid, basis);
        const [sx, sy] = toScreen(ox2, oy2);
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

  const parseCloud = (buf: ArrayBuffer) => {
    const stride = 15;
    const count = Math.floor(buf.byteLength / stride);
    const pts = new Float32Array(count * 3);
    const cols = new Uint8Array(count * 3);
    const dv = new DataView(buf);
    const basis = buildWorldBasis(scene);
    const rx = basis.right.x, ry = basis.right.y, rz = basis.right.z;
    const fx = basis.forward.x, fy = basis.forward.y, fz = basis.forward.z;
    for (let i = 0; i < count; i++) {
      const o = i * stride;
      const x = dv.getFloat32(o, true);
      const y = dv.getFloat32(o + 4, true);
      const z = dv.getFloat32(o + 8, true);
      pts[i * 3] = rx * x + ry * y + rz * z;
      pts[i * 3 + 1] = fx * x + fy * y + fz * z;
      pts[i * 3 + 2] = 0;
      cols[i * 3] = dv.getUint8(o + 12);
      cols[i * 3 + 1] = dv.getUint8(o + 13);
      cols[i * 3 + 2] = dv.getUint8(o + 14);
    }
    const box = robustXY(pts);
    return { pts, cols, ...box };
  };

  useEffect(() => {
    let cancelled = false;
    fetch(pointsUrl)
      .then((r) => r.arrayBuffer())
      .then((buf) => {
        if (cancelled) return;
        dataRef.current = parseCloud(buf);
        draw();
      })
      .catch(() => undefined);
    if (scene.mapanything?.status === "ok" && mapanythingUrl) {
      fetch(mapanythingUrl)
        .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error("no ma"))))
        .then((buf) => {
          if (cancelled) return;
          maDataRef.current = parseCloud(buf);
          draw();
        })
        .catch(() => undefined);
    }
    const ro = new ResizeObserver(() => draw());
    if (canvasRef.current) ro.observe(canvasRef.current);
    return () => {
      cancelled = true;
      ro.disconnect();
    };
  }, [pointsUrl, mapanythingUrl, scene]);

  useEffect(() => {
    draw();
  }, [scene, selectedId, showCameras, showObjects, showMapAnything]);

  const handleClick = (ev: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas || scene.objects.length === 0) return;
    const rect = canvas.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    const { scale, ox, oy, h, lo } = viewRef.current;
    const basis = buildWorldBasis(scene);
    let best: string | null = null;
    let bestDist = 14;
    scene.objects.forEach((obj) => {
      const [ox2, oy2] = worldToTopDown(obj.centroid, basis);
      const sx = ox + (ox2 - lo[0]) * scale;
      const sy = h - (oy + (oy2 - lo[1]) * scale);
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
