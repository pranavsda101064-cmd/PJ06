import { useEffect, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { Scene, classColor } from "../lib/api";

// COLMAP world (right-handed, arbitrary orientation) -> three.js (Y-up).
// three.x = world.x, three.y = world.z, three.z = -world.y
function w2t(v: number[]): THREE.Vector3 {
  return new THREE.Vector3(v[0], v[2], -v[1]);
}

type Layers = { points: boolean; cameras: boolean; objects: boolean; mesh: boolean; mono: boolean };

export default function Viewer3D({
  scene,
  pointsUrl,
  monoDepthUrl,
  projectId,
  selectedId,
  onSelect,
  layers,
}: {
  scene: Scene;
  pointsUrl: string;
  monoDepthUrl: string;
  projectId: string;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  layers: Layers;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const stateRef = useRef<any>({});
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;

  // ---- one-time engine setup
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(host.clientWidth, host.clientHeight);
    renderer.setClearColor(0xfbfbf9, 1);
    host.appendChild(renderer.domElement);

    const sceneObj = new THREE.Scene();
    sceneObj.fog = new THREE.FogExp2(0xfbfbf9, 0.0007);

    const camera = new THREE.PerspectiveCamera(55, host.clientWidth / host.clientHeight, 0.01, 1e6);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;

    const grid = new THREE.GridHelper(100, 20, 0xd8d8d1, 0xebebe6);
    sceneObj.add(grid);

    const hemi = new THREE.HemisphereLight(0xffffff, 0xd9d9d3, 1.5);
    const key = new THREE.DirectionalLight(0xffffff, 1.1);
    key.position.set(1, 2, 1);
    sceneObj.add(hemi, key);

    const pointsGroup = new THREE.Group();
    const cameraGroup = new THREE.Group();
    const objectGroup = new THREE.Group();
    const meshGroup = new THREE.Group();
    const monoGroup = new THREE.Group();
    sceneObj.add(pointsGroup, cameraGroup, objectGroup, meshGroup, monoGroup);

    const animate = () => {
      stateRef.current.raf = requestAnimationFrame(animate);
      controls.update();
      renderer.render(sceneObj, camera);
    };
    animate();

    const onResize = () => {
      if (!host.clientWidth || !host.clientHeight) return;
      camera.aspect = host.clientWidth / host.clientHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(host.clientWidth, host.clientHeight);
    };
    const ro = new ResizeObserver(onResize);
    ro.observe(host);

    // click selection against object markers
    const raycaster = new THREE.Raycaster();
    const onPointerDown = (ev: PointerEvent) => {
      const rect = renderer.domElement.getBoundingClientRect();
      const ndc = new THREE.Vector2(
        ((ev.clientX - rect.left) / rect.width) * 2 - 1,
        -((ev.clientY - rect.top) / rect.height) * 2 + 1
      );
      raycaster.setFromCamera(ndc, camera);
      const hit = raycaster.intersectObjects(objectGroup.children, true)[0];
      onSelectRef.current(hit ? (hit.object.userData.objectId ?? null) : null);
    };
    renderer.domElement.addEventListener("pointerdown", onPointerDown);

    stateRef.current = { ...stateRef.current, renderer, sceneObj, camera, controls, grid, pointsGroup, cameraGroup, objectGroup, meshGroup, monoGroup, ro };

    return () => {
      cancelAnimationFrame(stateRef.current.raf);
      renderer.domElement.removeEventListener("pointerdown", onPointerDown);
      ro.disconnect();
      controls.dispose();
      renderer.dispose();
      host.removeChild(renderer.domElement);
    };
  }, []);

  // ---- point cloud + mesh for this scene
  useEffect(() => {
    const st = stateRef.current;
    if (!st.pointsGroup) return;
    let cancelled = false;

    const clearGroup = (g: THREE.Group) => {
      g.children.slice().forEach((c: any) => {
        g.remove(c);
        if (c.geometry) c.geometry.dispose();
        if (c.material) c.material.dispose();
      });
    };
    clearGroup(st.pointsGroup);
    clearGroup(st.meshGroup);
    clearGroup(st.monoGroup);

    const loadPoints = (url: string, group: THREE.Group, hypothesis: boolean) => {
      const diag = scene.points.diagonal || 1;
      fetch(url)
        .then((r) => {
          if (!r.ok) throw new Error("no layer");
          return r.arrayBuffer();
        })
        .then((buf) => {
          if (cancelled) return;
          const stride = 15;
          const count = Math.floor(buf.byteLength / stride);
          const pos = new Float32Array(count * 3);
          const col = new Float32Array(count * 3);
          const dv = new DataView(buf);
          for (let i = 0; i < count; i++) {
            const o = i * stride;
            pos[i * 3] = dv.getFloat32(o, true);
            pos[i * 3 + 1] = dv.getFloat32(o + 4, true);
            pos[i * 3 + 2] = dv.getFloat32(o + 8, true);
            col[i * 3] = dv.getUint8(o + 12) / 255;
            col[i * 3 + 1] = dv.getUint8(o + 13) / 255;
            col[i * 3 + 2] = dv.getUint8(o + 14) / 255;
          }
          // Convert to three.js axes in place.
          for (let i = 0; i < count; i++) {
            const x = pos[i * 3];
            const y = pos[i * 3 + 1];
            const z = pos[i * 3 + 2];
            pos[i * 3] = x;
            pos[i * 3 + 1] = z;
            pos[i * 3 + 2] = -y;
          }
          const geo = new THREE.BufferGeometry();
          geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
          geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
          // Density decides the point size: a sparse cloud needs bigger dots to read
          // as a surface, while a dense one should stay fine instead of clumping.
          const perPoint = diag / Math.cbrt(Math.max(count, 1));
          const mat = new THREE.PointsMaterial({
            size: Math.max(diag / 2200, Math.min(diag / 260, perPoint * 1.6)),
            vertexColors: true,
            sizeAttenuation: true,
            transparent: hypothesis,
            opacity: hypothesis ? 0.45 : 1,
          });
          group.add(new THREE.Points(geo, mat));
          group.visible = hypothesis ? layers.mono : layers.points;
        })
        .catch(() => undefined);
    };

    loadPoints(pointsUrl, st.pointsGroup, false);
    if (scene.mono_depth?.status === "ok" && monoDepthUrl) {
      loadPoints(monoDepthUrl, st.monoGroup, true);
    }

    if (scene.mesh_ply && projectId) {
      import("three/examples/jsm/loaders/PLYLoader.js")
        .then((mod) => {
          const loader = new mod.PLYLoader();
          loader.load("/api/projects/" + projectId + "/scene/mesh.ply", (geo) => {
            if (cancelled) return;
            const material = new THREE.MeshStandardMaterial({
              color: 0x475569,
              flatShading: true,
              side: THREE.DoubleSide,
              metalness: 0.05,
              roughness: 0.9,
            });
            const mesh = new THREE.Mesh(geo, material);
            mesh.rotation.x = -Math.PI / 2;
            st.meshGroup.add(mesh);
          });
        })
        .catch(() => undefined);
    }

    return () => {
      cancelled = true;
    };
  }, [pointsUrl, monoDepthUrl, projectId, scene]);

  // ---- cameras, objects, framing
  useEffect(() => {
    const st = stateRef.current;
    if (!st.cameraGroup) return;

    const clearGroup = (g: THREE.Group) => {
      g.children.slice().forEach((c: any) => {
        g.remove(c);
        if (c.geometry) c.geometry.dispose();
        if (c.material) c.material.dispose();
      });
    };
    clearGroup(st.cameraGroup);
    clearGroup(st.objectGroup);

    const diag = scene.points.diagonal || 1;
    const d = diag * 0.025;

    // camera frustums from real intrinsics + extrinsics
    scene.cameras.forEach((cam) => {
      const intr = cam.intrinsics;
      if (!intr) return;
      const depth = diag * 0.04;
      const halfW = (intr.width / 2) / intr.fx * depth;
      const halfH = (intr.height / 2) / intr.fy * depth;
      const corners = [
        [-halfW, -halfH, depth],
        [halfW, -halfH, depth],
        [halfW, halfH, depth],
        [-halfW, halfH, depth],
      ];
      const center = new THREE.Vector3(cam.center[0], cam.center[1], cam.center[2]);
      const R = cam.rot_c2w;
      const toWorld = (p: number[]) => {
        const v = new THREE.Vector3(
          R[0][0] * p[0] + R[0][1] * p[1] + R[0][2] * p[2],
          R[1][0] * p[0] + R[1][1] * p[1] + R[1][2] * p[2],
          R[2][0] * p[0] + R[2][1] * p[1] + R[2][2] * p[2]
        );
        return v.add(center);
      };
      const worldCorners = corners.map(toWorld);
      const verts: number[] = [];
      const push = (a: THREE.Vector3, b: THREE.Vector3) => {
        verts.push(a.x, a.y, a.z, b.x, b.y, b.z);
      };
      worldCorners.forEach((c) => {
        push(center, c);
      });
      push(worldCorners[0], worldCorners[1]);
      push(worldCorners[1], worldCorners[2]);
      push(worldCorners[2], worldCorners[3]);
      push(worldCorners[3], worldCorners[0]);

      const converted = new Float32Array(verts.length);
      for (let i = 0; i < verts.length; i += 3) {
        const t = w2t([verts[i], verts[i + 1], verts[i + 2]]);
        converted[i] = t.x;
        converted[i + 1] = t.y;
        converted[i + 2] = t.z;
      }
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(converted, 3));
      const lines = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color: 0x33566f, transparent: true, opacity: 0.6 }));
      st.cameraGroup.add(lines);
    });

    // semantic objects as markers
    scene.objects.forEach((obj) => {
      const pos = w2t(obj.centroid);
      const color = new THREE.Color(classColor(obj.class_name));
      const geo = new THREE.SphereGeometry(Math.max(d * 0.6, diag * 0.004), 14, 12);
      const mesh = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color }));
      mesh.position.copy(pos);
      mesh.userData.objectId = obj.id;
      st.objectGroup.add(mesh);

      const ring = new THREE.Mesh(
        new THREE.RingGeometry(Math.max(d * 0.9, diag * 0.007), Math.max(d * 1.15, diag * 0.009), 24),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.5, side: THREE.DoubleSide })
      );
      ring.position.copy(pos);
      ring.userData.objectId = obj.id;
      ring.userData.isRing = true;
      st.objectGroup.add(ring);
    });

    st.cameraGroup.visible = layers.cameras;
    st.objectGroup.visible = layers.objects;

    // frame the reconstruction once
    const lo = w2t(scene.points.bounds_min);
    const hi = w2t(scene.points.bounds_max);
    const center = lo.clone().add(hi).multiplyScalar(0.5);
    st.controls.target.copy(center);
    st.camera.position.copy(center.clone().add(new THREE.Vector3(diag * 0.6, diag * 0.55, diag * 0.6)));
    st.camera.near = Math.max(diag / 5000, 0.001);
    st.camera.far = diag * 60;
    st.camera.updateProjectionMatrix();
    st.controls.update();
    st.grid.position.copy(center);
    st.grid.scale.setScalar(diag / 80);
  }, [scene]);

  // ---- layer + selection reactivity
  useEffect(() => {
    const st = stateRef.current;
    if (!st.pointsGroup) return;
    st.pointsGroup.visible = layers.points;
    st.cameraGroup.visible = layers.cameras;
    st.objectGroup.visible = layers.objects;
    st.meshGroup.visible = layers.mesh;
    st.monoGroup.visible = layers.mono;
  }, [layers]);

  useEffect(() => {
    const st = stateRef.current;
    if (!st.objectGroup) return;
    st.objectGroup.children.forEach((child: any) => {
      const isSelected = child.userData.objectId === selectedId;
      if (child.userData.isRing) {
        child.material.opacity = isSelected ? 1 : 0.45;
        child.scale.setScalar(isSelected ? 1.6 : 1);
      } else if (child.material) {
        child.material.opacity = selectedId && !isSelected ? 0.35 : 1;
        child.material.transparent = true;
      }
    });
  }, [selectedId, scene]);

  return <div ref={hostRef} className="viewer3d" />;
}
