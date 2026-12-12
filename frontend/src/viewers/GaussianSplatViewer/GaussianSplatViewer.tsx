import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { Scene } from "../../lib/api";
import { buildWorldBasis, WorldBasis } from "../../lib/coords";

type Props = { plyUrl: string; meta: any; scene: Scene; resetSignal?: number };

const SH_C0 = 0.28209479177387814;

function makeSplatSprite(): THREE.CanvasTexture {
  const size = 32;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const r = size / 2;
  const grad = ctx.createRadialGradient(r, r, 0, r, r, r);
  grad.addColorStop(0, "rgba(255,255,255,1)");
  grad.addColorStop(0.55, "rgba(255,255,255,0.85)");
  grad.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = grad;
  ctx.beginPath();
  ctx.arc(r, r, r, 0, Math.PI * 2);
  ctx.fill();
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

function parse3DgsBinaryPly(buf: ArrayBuffer, basis: WorldBasis): { positions: Float32Array; colors: Float32Array; count: number } {
  const bytes = new Uint8Array(buf);
  const decoder = new TextDecoder("ascii");
  const headText = decoder.decode(bytes.subarray(0, Math.min(bytes.length, 8192)));
  const endMarker = "end_header\n";
  const markerIdx = headText.indexOf(endMarker);
  if (markerIdx < 0) {
    throw new Error("Invalid PLY header");
  }
  const header = headText.slice(0, markerIdx);
  const lines = header.split(/\r?\n/);
  if (!lines.some((l) => l.includes("binary_little_endian"))) {
    throw new Error("Expected binary_little_endian 3DGS PLY");
  }
  let count = 0;
  const props: { name: string; type: string; offset: number; size: number }[] = [];
  let inVertex = false;
  let offset = 0;
  const typeSize: Record<string, number> = {
    float: 4, float32: 4, double: 8, float64: 8,
    uchar: 1, uint8: 1, char: 1, int8: 1,
    short: 2, int16: 2, ushort: 2, uint16: 2,
    int: 4, int32: 4, uint: 4, uint32: 4,
  };
  for (const line of lines) {
    if (line.startsWith("element vertex ")) {
      count = parseInt(line.split(/\s+/)[2], 10) || 0;
      inVertex = true;
      continue;
    }
    if (line.startsWith("element ")) {
      inVertex = false;
      continue;
    }
    if (inVertex && line.startsWith("property ")) {
      const parts = line.trim().split(/\s+/);
      const t = parts[1];
      const name = parts[2];
      const sz = typeSize[t] ?? 4;
      props.push({ name, type: t, offset, size: sz });
      offset += sz;
    }
  }
  const stride = offset;
  const bodyStart = markerIdx + endMarker.length;
  const dv = new DataView(buf, bodyStart);
  const propMap = new Map(props.map((p) => [p.name, p]));
  const px = propMap.get("x"), py = propMap.get("y"), pz = propMap.get("z");
  if (!px || !py || !pz || stride <= 0) {
    throw new Error("Missing xyz properties in 3DGS PLY");
  }
  const dc0 = propMap.get("f_dc_0"), dc1 = propMap.get("f_dc_1"), dc2 = propMap.get("f_dc_2");
  const red = propMap.get("red"), green = propMap.get("green"), blue = propMap.get("blue");

  const actualCount = Math.min(count, Math.floor((buf.byteLength - bodyStart) / stride));
  const positions = new Float32Array(actualCount * 3);
  const colors = new Float32Array(actualCount * 3);

  const rx = basis.right.x, ry = basis.right.y, rz = basis.right.z;
  const ux = basis.up.x, uy = basis.up.y, uz = basis.up.z;
  const fx = basis.forward.x, fy = basis.forward.y, fz = basis.forward.z;

  for (let i = 0; i < actualCount; i++) {
    const base = i * stride;
    const x = dv.getFloat32(base + px.offset, true);
    const y = dv.getFloat32(base + py.offset, true);
    const z = dv.getFloat32(base + pz.offset, true);
    positions[i * 3] = rx * x + ry * y + rz * z;
    positions[i * 3 + 1] = ux * x + uy * y + uz * z;
    positions[i * 3 + 2] = -(fx * x + fy * y + fz * z);

    if (dc0 && dc1 && dc2) {
      const r = Math.min(1, Math.max(0, 0.5 + SH_C0 * dv.getFloat32(base + dc0.offset, true)));
      const g = Math.min(1, Math.max(0, 0.5 + SH_C0 * dv.getFloat32(base + dc1.offset, true)));
      const b = Math.min(1, Math.max(0, 0.5 + SH_C0 * dv.getFloat32(base + dc2.offset, true)));
      colors[i * 3] = r;
      colors[i * 3 + 1] = g;
      colors[i * 3 + 2] = b;
    } else if (red && green && blue) {
      colors[i * 3] = dv.getUint8(base + red.offset) / 255;
      colors[i * 3 + 1] = dv.getUint8(base + green.offset) / 255;
      colors[i * 3 + 2] = dv.getUint8(base + blue.offset) / 255;
    } else {
      colors[i * 3] = 0.62;
      colors[i * 3 + 1] = 0.7;
      colors[i * 3 + 2] = 0.78;
    }
  }
  return { positions, colors, count: actualCount };
}

function robustCenterAndDiag(pos: Float32Array, count: number): { center: THREE.Vector3; diag: number; floorY: number } {
  if (count < 4) return { center: new THREE.Vector3(), diag: 1, floorY: 0 };
  const stride = Math.max(1, Math.floor(count / 4096));
  const xs: number[] = [], ys: number[] = [], zs: number[] = [];
  for (let i = 0; i < count; i += stride) {
    const x = pos[i * 3], y = pos[i * 3 + 1], z = pos[i * 3 + 2];
    if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) continue;
    xs.push(x); ys.push(y); zs.push(z);
  }
  if (xs.length < 4) return { center: new THREE.Vector3(), diag: 1, floorY: 0 };
  xs.sort((a, b) => a - b); ys.sort((a, b) => a - b); zs.sort((a, b) => a - b);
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
  const [zLo, zHi] = axisRange(zs);
  const lo = new THREE.Vector3(xLo, yLo, zLo);
  const hi = new THREE.Vector3(xHi, yHi, zHi);
  return { center: lo.clone().add(hi).multiplyScalar(0.5), diag: Math.max(lo.distanceTo(hi), 1e-3), floorY: yLo };
}

export default function GaussianSplatViewer({ plyUrl, meta, scene: sceneData, resetSignal = 0 }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const viewRef = useRef<{ camera: THREE.PerspectiveCamera; controls: OrbitControls; center: THREE.Vector3; diag: number } | null>(null);
  const [status, setStatus] = useState("Loading 3D Gaussian Splat...");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    const v = viewRef.current;
    if (!resetSignal || !v) return;
    v.controls.target.copy(v.center);
    v.camera.position.copy(v.center.clone().add(new THREE.Vector3(v.diag * 0.28, v.diag * 0.22, v.diag * 0.92)));
    v.camera.updateProjectionMatrix();
    v.controls.update();
  }, [resetSignal]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    let disposed = false;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(host.clientWidth, host.clientHeight);
    renderer.setClearColor(0x111317, 1);
    host.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(55, host.clientWidth / host.clientHeight, 0.01, 1e6);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    const light = new THREE.HemisphereLight(0xffffff, 0x444444, 1.2);
    scene.add(light);
    const grid = new THREE.GridHelper(100, 20, 0x444444, 0x222222);
    scene.add(grid);
    const sprite = makeSplatSprite();
    const onResize = () => {
      if (!host.clientWidth || !host.clientHeight) return;
      camera.aspect = host.clientWidth / host.clientHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(host.clientWidth, host.clientHeight);
    };
    const ro = new ResizeObserver(onResize); ro.observe(host);

    fetch(plyUrl)
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.arrayBuffer();
      })
      .then((buf) => {
        if (disposed) return;
        const basis = buildWorldBasis(sceneData);
        const { positions, colors, count } = parse3DgsBinaryPly(buf, basis);
        const geo = new THREE.BufferGeometry();
        geo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
        geo.setAttribute("color", new THREE.BufferAttribute(colors, 3));
        const { center, diag, floorY } = robustCenterAndDiag(positions, count) as any;
        const perPoint = diag / Math.cbrt(Math.max(count, 1));
        const size = Math.max(diag / 600, Math.min(diag / 90, perPoint * 2.0));
        const mat = new THREE.PointsMaterial({
          size,
          map: sprite,
          alphaTest: 0.08,
          vertexColors: true,
          sizeAttenuation: true,
          transparent: true,
          opacity: 0.95,
        });
        const points = new THREE.Points(geo, mat);
        scene.add(points);
        viewRef.current = { camera, controls, center: center.clone(), diag };
        controls.target.copy(center);
        camera.position.copy(center.clone().add(new THREE.Vector3(diag * 0.28, diag * 0.22, diag * 0.92)));
        camera.near = Math.max(diag / 5000, 0.001);
        camera.far = Math.max(diag * 60, 50);
        camera.updateProjectionMatrix();
        controls.update();
        grid.position.set(center.x, floorY, center.z);
        grid.scale.setScalar(diag / 80);
        setStatus(`Loaded Gaussian Splat PLY (${count.toLocaleString()} primitives, SH-DC RGB). Appearance representation, not measured geometry.`);
      })
      .catch((e) => {
        if (!disposed) {
          setErr(String((e as any)?.message || e));
          setStatus("Failed to load Gaussian Splat.");
        }
      });

    let raf = 0;
    const tick = () => { raf = requestAnimationFrame(tick); controls.update(); renderer.render(scene, camera); };
    tick();
    return () => {
      disposed = true;
      cancelAnimationFrame(raf);
      ro.disconnect();
      sprite.dispose();
      controls.dispose();
      renderer.dispose();
      host.removeChild(renderer.domElement);
    };
  }, [plyUrl]);

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div style={{ padding: "8px 10px", fontSize: 12, color: "#c9d1d9", borderBottom: "1px solid #2a2f36", background: "#15181d" }}>
        <b>3D Gaussian Splatting</b> — {status}
        {meta?.status === "ok" ? <span> | gaussians: {meta?.report?.gaussian_count ?? meta?.metrics?.gaussians ?? "?"} | PSNR: {meta?.metrics?.psnr_mean ?? "n/a"}</span> : null}
        {err ? <div style={{ color: "#ff9b9b" }}>{err}</div> : null}
        <div style={{ opacity: 0.8 }}>Note: view-synthesis appearance layer. Not verified survey/engineering geometry.</div>
      </div>
      <div ref={hostRef} style={{ flex: 1, minHeight: 320 }} />
    </div>
  );
}
