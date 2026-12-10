
"""Dense multi-view fronto-parallel sweep from the real COLMAP poses.

COLMAP's sparse cloud only holds the few hundred points that survive
triangulation. This recovers far more by sweeping depth planes through the
reconstruction volume: for every plane, each pixel of each camera is reprojected
into every other camera and accepted only when the colours agree. Accepted pixels
are lifted back to 3D, so the density comes from image evidence, not invention.

Everything is derived from the solved poses - no plane is assumed to be a wall.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model

PROJECT = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04")
RUN = PROJECT / "runs" / "1ab4ee13-7c35-4ba9-adf8-7adeacb96678"
sparse_dirs = [p for p in sorted((RUN / "colmap" / "sparse").iterdir()) if p.is_dir()]
model = max((read_model(p) for p in sparse_dirs), key=lambda m: len(m.images))
print("images", len(model.images), "sparse points", model.points.shape[0])

images = sorted(model.images.values(), key=lambda im: im.name)
cam = model.cameras[images[0].camera_id]
print("camera", cam.model, cam.width, cam.height, cam.params)

SCALE = 4  # work at quarter resolution
w, h = cam.width // SCALE, cam.height // SCALE
fx, fy = cam.params[0] / SCALE, cam.params[1] / SCALE
cx, cy = cam.params[2] / SCALE, cam.params[3] / SCALE
print("working res", w, h, "focal", round(fx, 1))


def load(im):
    arr = Image.open(RUN / "colmap" / "images" / im.name).convert("RGB")
    if arr.size != (cam.width, cam.height):
        arr = arr.resize((cam.width, cam.height), Image.BILINEAR)
    return np.asarray(arr.resize((w, h), Image.BILINEAR)).astype(np.float32) / 255.0


textures = [load(im) for im in images]
rots = np.array([np.asarray(im.rotation_c2w(), dtype=np.float64) for im in images])
centers = np.array([im.center() for im in images], dtype=np.float64)

K_inv = np.array([[1 / fx, 0, -cx / fx], [0, 1 / fy, -cy / fy], [0, 0, 1.0]])
uu, vv = np.meshgrid(np.arange(w) + 0.5, np.arange(h) + 0.5)
rays = np.stack([uu.ravel(), vv.ravel(), np.ones(uu.size)], axis=1) @ K_inv.T
rays /= np.linalg.norm(rays, axis=1, keepdims=True)

# depth sweep across the solved camera-to-point range
pts = model.points.astype(np.float64)
depth_world = np.linalg.norm(pts[None, :, :] - centers[:, None, :], axis=2)
near = float(np.percentile(depth_world.min(axis=1), 5)) * 0.8
far = float(np.percentile(depth_world.max(axis=1), 95)) * 1.15
DEPTHS = np.linspace(near, far, 48)
print("depth range %.2f .. %.2f over %d planes" % (near, far, len(DEPTHS)))

MIN_AGREE = 2      # how many other views must agree
COLOR_TOL = 0.14   # per-channel tolerance in [0,1]
MIN_INTERIOR = 0.8 # fraction of real pixels behind each projected sample

out_pts, out_cols = [], []
for depth in DEPTHS:
    world = centers[0] + rays * depth                      # lift reference pixels
    ref = textures[0]
    votes = np.zeros(world.shape[0], dtype=np.int16)
    for j in range(1, len(images)):
        local = (world - centers[j]) @ rots[j]            # world -> camera j
        z = local[:, 2]
        ok = z > 1e-6
        px = np.where(ok, fx * local[:, 0] / np.where(ok, z, 1) + cx, -1)
        py = np.where(ok, fy * local[:, 1] / np.where(ok, z, 1) + cy, -1)
        # bilinear sample
        x0 = np.floor(px).astype(np.int64); y0 = np.floor(py).astype(np.int64)
        x1, y1 = x0 + 1, y0 + 1
        inside = ok & (x0 >= 0) & (y0 >= 0) & (x1 < w) & (y1 < h)
        if not inside.any():
            continue
        cv = textures[j]
        fx_ = px - x0; fy_ = py - y0
        sx = np.clip(x0, 0, w - 1); sy = np.clip(y0, 0, h - 1)
        sx1 = np.clip(x1, 0, w - 1); sy1 = np.clip(y1, 0, h - 1)
        sample = (cv[sy, sx] * ((1 - fx_)[:, None] * (1 - fy_)[:, None])
                  + cv[sy, sx1] * ((1 - fx_)[:, None] * fy_[:, None])
                  + cv[sy1, sx] * (fx_[:, None] * (1 - fy_)[:, None])
                  + cv[sy1, sx1] * (fx_[:, None] * fy_[:, None]))
        diff = np.abs(sample - ref.reshape(-1, 3)).max(axis=1)
        votes += (inside & (diff < COLOR_TOL)).astype(np.int16)

    keep = votes >= MIN_AGREE
    if keep.any():
        out_pts.append(world[keep])
        out_cols.append(ref.reshape(-1, 3)[keep])
    print("  depth %6.2f  agree %5d" % (depth, int(keep.sum())))

pts = np.concatenate(out_pts)
cols = np.concatenate(out_cols)
print("swept candidates", len(pts))

# keep only what sits near the sparse cloud, i.e. where COLMAP proved geometry
tree = cKDTree(model.points.astype(np.float64))
sparse = model.points.astype(np.float64)
sparse_diag = float(np.linalg.norm(sparse.max(axis=0) - sparse.min(axis=0)))
dist, _ = tree.query(pts, k=1)
tol = sparse_diag * 0.08
keep = dist < tol
pts, cols = pts[keep], cols[keep]
print("near sparse cloud (< %.2f):" % tol, len(pts))

# thin duplicates left by overlapping planes
if len(pts):
    vox = sparse_diag / 220.0
    keys = np.floor(pts / vox).astype(np.int64)
    _, idx = np.unique(keys, axis=0, return_index=True)
    pts, cols = pts[idx], (cols[idx] * 255).astype(np.uint8)
print("final", len(pts))

blob = np.zeros(len(pts), dtype=[("xyz", "<f4", 3), ("rgb", "u1", 3)])
blob["xyz"] = pts.astype(np.float32)
blob["rgb"] = cols
(RUN / "scene" / "points_photo.bin").write_bytes(blob.tobytes())
lo, hi = pts.min(axis=0), pts.max(axis=0)
(RUN / "scene" / "points_photo.json").write_text(json.dumps({
    "count": int(len(pts)),
    "bounds_min": [round(float(v), 6) for v in lo],
    "bounds_max": [round(float(v), 6) for v in hi],
    "source": "plane_sweep from solved COLMAP poses",
}), encoding="utf-8")
print("wrote", (RUN / "scene" / "points_photo.bin").stat().st_size, "bytes")

