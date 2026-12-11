import { useEffect, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { Scene, classColor } from "../lib/api";

// COLMAP world (right-handed, arbitrary orientation) -> three.js (Y-up).
// three.x = world.x, three.y = world.z, three.z = -world.y
function w2t(v: number[]): THREE.Vector3 {
  return new THREE.Vector3(v[0], v[2], -v[1]);
}

function makeDiscSprite(): THREE.CanvasTexture {
  const size = 32;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const r = size / 2;
  const grad = ctx.createRadialGradient(r, r, 0, r, r, r);
  grad.addColorStop(0, "rgba(255,255,255,1)");
  grad.addColorStop(0.75, "rgba(255,255,255,0.95)");
  grad.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = grad;
  ctx.beginPath();
  ctx.arc(r, r, r, 0, Math.PI * 2);
  ctx.fill();
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

function robustCloudBox(pos: Float32Array): { center: THREE.Vector3; diag: number } {
  const n = Math.floor(pos.length / 3);
  if (n < 4) {
    return { center: new THREE.Vector3(), diag: 1 };
  }
  const stride = Math.max(1, Math.floor(n / 4096));
  const xs: number[] = [];
  const ys: number[] = [];
  const zs: number[] = [];
  for (let i = 0; i < n; i += stride) {
    xs.push(pos[i * 3]);
    ys.push(pos[i * 3 + 1]);
    zs.push(pos[i * 3 + 2]);
  }
  xs.sort((a, b) => a - b);
  ys.sort((a, b) => a - b);
  zs.sort((a, b) => a - b);
  const loIdx = Math.floor(xs.length * 0.02);
  const hiIdx = Math.min(xs.length - 1, Math.ceil(xs.length * 0.98));
  const lo = new THREE.Vector3(xs[loIdx], ys[loIdx], zs[loIdx]);
  const hi = new THREE.Vector3(xs[hiIdx], ys[hiIdx], zs[hiIdx]);
  return {
    center: lo.clone().add(hi).multiplyScalar(0.5),
    diag: Math.max(lo.distanceTo(hi), 1e-3),
  };
}

type Layers = {
  points: boolean;
  cameras: boolean;
  objects: boolean;
  mesh: boolean;
  mono: boolean;
  mapanything: boolean;
  ptv3: boolean;
};

// Marks PTv3-labelled points in muted, obviously-not-real colours: the palette
// only has to separate classes, not to look like a detection.
// Ordered to match the ScanNet class list the worker reports, so "wall" is the
// first entry and "other" the last. Muted on purpose: a class fill has to read
// as a hint, not as a confident detection.
const LABEL_COLOURS = [
  0x8d97a5, 0xc7a97a, 0xb4bb86, 0xa88fa8, 0x6f8fa6, 0x9f9fc8, 0xc2b8a3, 0x9fb4a2,
  0x7fa8c0, 0x7f8ea8, 0xd0b3a0, 0xa9c1c9, 0xc9a7a7, 0xbcc4a8, 0x9aa89c, 0xd6c3a1,
  0x8fa3a5, 0xb0a6b8, 0x9db0b8, 0x9a9a94,
];

export default function Viewer3D({
  scene,
  pointsUrl,
  monoDepthUrl,
  mapanythingUrl,
  ptv3LabelsUrl,
  projectId,
  selectedId,
  onSelect,
  layers,
  pointScale = 1.0,
  darkBg = true,
  resetSignal = 0,
}: {
  scene: Scene;
  pointsUrl: string;
  monoDepthUrl: string;
  mapanythingUrl: string;
  ptv3LabelsUrl: string;
  projectId: string;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  layers: Layers;
  pointScale?: number;
  darkBg?: boolean;
  resetSignal?: number;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const stateRef = useRef<any>({});
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;
  // Layer loads finish after several seconds, so they have to read the state as
  // it is now, not as it was when the effect started.
  const layersRef = useRef(layers);
  layersRef.current = layers;
  const pointScaleRef = useRef(pointScale);
  pointScaleRef.current = pointScale;
  const frameRef = useRef<{ center: THREE.Vector3; diag: number } | null>(null);

  // ---- one-time engine setup
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(host.clientWidth, host.clientHeight);
    renderer.setClearColor(darkBg ? 0x111317 : 0xfbfbf9, 1);
    host.appendChild(renderer.domElement);

    const sceneObj = new THREE.Scene();
    sceneObj.fog = new THREE.FogExp2(darkBg ? 0x111317 : 0xfbfbf9, 0.0005);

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
    const mapAnythingGroup = new THREE.Group();
    const semanticGroup = new THREE.Group();
    sceneObj.add(pointsGroup, cameraGroup, objectGroup, meshGroup, monoGroup, mapAnythingGroup, semanticGroup);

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

    stateRef.current = { ...stateRef.current, renderer, sceneObj, camera, controls, grid, pointsGroup, cameraGroup, objectGroup, meshGroup, monoGroup, mapAnythingGroup, semanticGroup, ro };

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
    clearGroup(st.mapAnythingGroup);
    clearGroup(st.semanticGroup);

    type Loaded = { pos: Float32Array; col: Float32Array; count: number };

    const fetchCloud = (url: string) =>
      fetch(url)
        .then((r) => {
          if (!r.ok) throw new Error("no layer");
          return r.arrayBuffer();
        })
        .then((buf): Loaded => {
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
          return { pos, col, count };
        });

    const makePoints = (cloud: Loaded, hypothesis: boolean, sprite: THREE.CanvasTexture) => {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(cloud.pos, 3));
      geo.setAttribute("color", new THREE.BufferAttribute(cloud.col, 3));
      // Use robust p2..p98 diagonal so stray outliers never inflate point size.
      const rb = robustCloudBox(cloud.pos);
      const rDiag = rb.diag || diag;
      const perPoint = rDiag / Math.cbrt(Math.max(cloud.count, 1));
      const baseSize = Math.max(rDiag / 3000, Math.min(rDiag / 480, perPoint * 1.15));
      const mat = new THREE.PointsMaterial({
        size: baseSize * pointScaleRef.current,
        map: sprite,
        alphaTest: 0.25,
        vertexColors: true,
        sizeAttenuation: true,
        transparent: hypothesis,
        opacity: hypothesis ? 0.85 : 1,
      });
      const obj = new THREE.Points(geo, mat);
      obj.userData.baseSize = baseSize;
      obj.userData.robustBox = rb;
      return obj;
    };

    const applyFrame = (center: THREE.Vector3, rDiag: number) => {
      frameRef.current = { center: center.clone(), diag: rDiag };
      st.controls.target.copy(center);
      st.camera.position.copy(center.clone().add(new THREE.Vector3(rDiag * 0.55, rDiag * 0.45, rDiag * 0.65)));
      st.camera.near = Math.max(rDiag / 5000, 0.001);
      st.camera.far = Math.max(rDiag * 60, 50);
      st.camera.updateProjectionMatrix();
      st.controls.update();
      st.grid.position.copy(center);
      st.grid.scale.setScalar(rDiag / 80);
    };

    const sprite = makeDiscSprite();

    const loadPoints = (url: string, group: THREE.Group, hypothesis: boolean) => {
      fetchCloud(url)
        .then((cloud) => {
          if (cancelled) return;
          const obj = makePoints(cloud, hypothesis, sprite);
          group.add(obj);
          group.visible = hypothesis ? layersRef.current.mono : layersRef.current.points;
          if (!hypothesis && cloud.count >= 500 && obj.userData.robustBox) {
            applyFrame(obj.userData.robustBox.center, obj.userData.robustBox.diag);
          }
        })
        .catch(() => undefined);
    };
    const diag = scene.points.diagonal || 1;

    // MapAnything: its own prediction of the same scene, aligned onto the solved
    // camera track. Rendered with real RGB colors so surfaces stay legible.
    if (scene.mapanything?.status === "ok" && mapanythingUrl) {
      fetchCloud(mapanythingUrl)
        .then((cloud) => {
          if (cancelled) return;
          const obj = makePoints(cloud, true, sprite);
          st.mapAnythingGroup.add(obj);
          st.mapAnythingGroup.visible = layersRef.current.mapanything;
          if (layersRef.current.mapanything && scene.points.count < 5000 && obj.userData.robustBox) {
            applyFrame(obj.userData.robustBox.center, obj.userData.robustBox.diag);
          }
        })
        .catch(() => undefined);
    }

    // PTv3 labels recolour the proven cloud by class; geometry is untouched.
    if (scene.ptv3?.status === "ok" && ptv3LabelsUrl) {
      Promise.all([fetchCloud(pointsUrl), fetch(ptv3LabelsUrl)])
        .then(async ([cloud, response]) => {
          if (!response.ok) throw new Error("no layer");
          const buf = await response.arrayBuffer();
          if (cancelled) return;
          const entries = Math.floor(buf.byteLength / 10);
          const coloured = new THREE.Color();
          const neutral = new THREE.Color(0x8f948e);
          const view = new DataView(buf);
          // A per-point colour attribute cannot carry opacity, so the look is
          // mixed in the colour itself: unlabelled points fade towards the page
          // background and only the labelled class keeps its own hue.
          const painted = cloud.col.slice();
          for (let i = 0; i < cloud.count; i++) {
            painted[i * 3] = neutral.r;
            painted[i * 3 + 1] = neutral.g;
            painted[i * 3 + 2] = neutral.b;
          }
          for (let i = 0; i < entries; i++) {
            const index = Number(view.getBigInt64(i * 10, true));
            if (index < 0 || index >= cloud.count) continue;
            const label = view.getInt16(i * 10 + 8, true);
            coloured.setHex(LABEL_COLOURS[label] ?? LABEL_COLOURS[LABEL_COLOURS.length - 1]);
            painted[index * 3] = coloured.r;
            painted[index * 3 + 1] = coloured.g;
            painted[index * 3 + 2] = coloured.b;
          }
          st.semanticGroup.add(makePoints({ ...cloud, col: painted }, false, sprite));
          st.semanticGroup.visible = layersRef.current.ptv3;
        })
        .catch(() => undefined);
    }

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
      sprite.dispose();
    };
  }, [pointsUrl, monoDepthUrl, mapanythingUrl, ptv3LabelsUrl, projectId, scene]);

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

    // frame the reconstruction once (refined automatically when cloud buffers load)
    const lo = w2t(scene.points.bounds_min);
    const hi = w2t(scene.points.bounds_max);
    const center = lo.clone().add(hi).multiplyScalar(0.5);
    frameRef.current = { center: center.clone(), diag };
    st.controls.target.copy(center);
    st.camera.position.copy(center.clone().add(new THREE.Vector3(diag * 0.6, diag * 0.55, diag * 0.6)));
    st.camera.near = Math.max(diag / 5000, 0.001);
    st.camera.far = Math.max(diag * 60, 50);
    st.camera.updateProjectionMatrix();
    st.controls.update();
    st.grid.position.copy(center);
    st.grid.scale.setScalar(diag / 80);
  }, [scene]);

  useEffect(() => {
    const st = stateRef.current;
    if (!st.renderer || !st.sceneObj) return;
    const bg = darkBg ? 0x111317 : 0xfbfbf9;
    st.renderer.setClearColor(bg, 1);
    st.sceneObj.fog = new THREE.FogExp2(bg, 0.0005);
    if (st.grid) {
      const mats = Array.isArray(st.grid.material) ? st.grid.material : [st.grid.material];
      mats.forEach((m: any) => {
        if (m) m.color?.setHex(darkBg ? 0x262a33 : 0xd8d8d1);
      });
    }
  }, [darkBg]);

  useEffect(() => {
    const st = stateRef.current;
    if (!st.pointsGroup) return;
    for (const g of [st.pointsGroup, st.monoGroup, st.mapAnythingGroup, st.semanticGroup]) {
      g?.children?.forEach((c: any) => {
        if (c.material && typeof c.userData?.baseSize === "number") {
          c.material.size = c.userData.baseSize * pointScale;
        }
      });
    }
  }, [pointScale]);

  useEffect(() => {
    const st = stateRef.current;
    if (!resetSignal || !st.controls || !st.camera || !frameRef.current) return;
    const { center, diag } = frameRef.current;
    st.controls.target.copy(center);
    st.camera.position.copy(center.clone().add(new THREE.Vector3(diag * 0.55, diag * 0.45, diag * 0.65)));
    st.camera.updateProjectionMatrix();
    st.controls.update();
  }, [resetSignal]);

  // ---- layer + selection reactivity
  useEffect(() => {
    const st = stateRef.current;
    if (!st.pointsGroup) return;
    // The PTv3 layer recolours the same points, so showing both would double-draw.
    st.pointsGroup.visible = layers.points;
    st.cameraGroup.visible = layers.cameras;
    st.objectGroup.visible = layers.objects;
    st.meshGroup.visible = layers.mesh;
    st.monoGroup.visible = layers.mono;
    if (st.mapAnythingGroup) st.mapAnythingGroup.visible = layers.mapanything;
    if (st.semanticGroup) st.semanticGroup.visible = layers.ptv3;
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
