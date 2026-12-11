import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { PLYLoader } from "three/examples/jsm/loaders/PLYLoader.js";

type Props = { plyUrl: string; meta: any };

export default function GaussianSplatViewer({ plyUrl, meta }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState("Loading 3D Gaussian Splat...");
  const [err, setErr] = useState<string | null>(null);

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
    const onResize = () => {
      if (!host.clientWidth || !host.clientHeight) return;
      camera.aspect = host.clientWidth / host.clientHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(host.clientWidth, host.clientHeight);
    };
    const ro = new ResizeObserver(onResize); ro.observe(host);

    const loader = new PLYLoader();
    loader.load(plyUrl, (geo) => {
      if (disposed) return;
      geo.computeVertexNormals();
      const hasColor = !!geo.getAttribute("color");
      const mat = new THREE.PointsMaterial({ size: 0.02, vertexColors: hasColor, color: hasColor ? 0xffffff : 0x9fb3c8, sizeAttenuation: true, transparent: true, opacity: 0.95 });
      const points = new THREE.Points(geo, mat);
      // map COLMAP/world -> three convention used elsewhere (x, z, -y)
      points.rotation.x = 0; // PLY already in world coords; keep consistent with viewer transform by manual remap
      const pos = geo.getAttribute("position");
      for (let i = 0; i < pos.count; i++) {
        const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
        pos.setXYZ(i, x, z, -y);
      }
      pos.needsUpdate = true;
      geo.computeBoundingSphere();
      scene.add(points);
      const bs = geo.boundingSphere;
      const c = bs?.center ?? new THREE.Vector3();
      const r = Math.max(bs?.radius ?? 1, 0.001);
      mat.size = r / 250;
      controls.target.copy(c);
      camera.position.copy(c.clone().add(new THREE.Vector3(r * 1.5, r, r * 1.5)));
      camera.near = Math.max(r / 1000, 0.001);
      camera.far = Math.max(r * 100, 100);
      camera.updateProjectionMatrix();
      controls.update();
      grid.position.copy(c); grid.scale.setScalar(r / 5);
      setStatus(`Loaded Gaussian Splat PLY (${pos.count.toLocaleString()} points/primitives). Appearance representation, not measured geometry.`);
    }, undefined, (e) => { if (!disposed) { setErr(String((e as any)?.message || e)); setStatus("Failed to load Gaussian Splat."); } });

    let raf = 0;
    const tick = () => { raf = requestAnimationFrame(tick); controls.update(); renderer.render(scene, camera); };
    tick();
    return () => { disposed = true; cancelAnimationFrame(raf); ro.disconnect(); controls.dispose(); renderer.dispose(); host.removeChild(renderer.domElement); };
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
