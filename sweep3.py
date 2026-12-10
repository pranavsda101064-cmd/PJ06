
"""Third attempt: seeded region-grown depth refinement.

Start from COLMAP's sparse points, where geometry is proven. For each surviving
point, walk outwards along the camera ray in small depth steps and keep the
neighbour only when the multi-view photo-consistency test passes there too. New
surface is thereby *grown* from proven geometry and must re-satisfy the same test.

Nothing is placed in free space: a candidate has to lie on the ray of a known
point and be confirmed by at least two other cameras.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
sparse_dirs = [p for p in sorted((RUN / "colmap" / "sparse").iterdir()) if p.is_dir()]
model = max((read_model(p) for p in sparse_dirs), key=lambda m: len(m.images))
imgs = sorted(model.images.values(), key=lambda im: im.name)
cam = model.cameras[imgs[0].camera_id]

S = 2
w, h = cam.width // S, cam.height // S
fx, fy, cx, cy = cam.params[0] / S, cam.params[1] / S, cam.params[2] / S, cam.params[3] / S
tex = []
for im in imgs:
    a = Image.open(RUN / "colmap" / "images" / im.name).convert("RGB")
    tex.append(np.asarray(a.resize((w, h), Image.BILINEAR)).astype(np.float32) / 255.0)
R = np.array([np.asarray(im.rotation_c2w(), float) for im in imgs])
C = np.array([im.center() for im in imgs], float)
pts = model.points.astype(np.float64)
col = model.colors.astype(np.float32) / 255.0
TOL = 0.16


def sample(view, p):
    local = (p - C[view]) @ R[view]
    z = local[:, 2]
    ok = z > 1e-6
    with np.errstate(invalid="ignore", divide="ignore"):
        px = fx * local[:, 0] / np.where(ok, z, 1) + cx
        py = fy * local[:, 1] / np.where(ok, z, 1) + cy
    x0 = np.floor(px).astype(np.int64); y0 = np.floor(py).astype(np.int64)
    inside = ok & (x0 >= 0) & (y0 >= 0) & (x0 + 1 < w) & (y0 + 1 < h)
    x0 = np.clip(x0, 0, w - 2); y0 = np.clip(y0, 0, h - 2)
    ax = np.clip(px - x0, 0, 1)[:, None]; ay = np.clip(py - y0, 0, 1)[:, None]
    t = tex[view]
    c = (t[y0, x0] * (1 - ax) * (1 - ay) + t[y0, x0 + 1] * ax * (1 - ay)
         + t[y0 + 1, x0] * (1 - ax) * ay + t[y0 + 1, x0 + 1] * ax * ay)
    return c, inside


def score(candidate, ref_col):
    """How many views see this 3D point in a colour like the reference."""
    votes = np.zeros(len(candidate), np.int16)
    for v in range(len(imgs)):
        c, ins = sample(v, candidate)
        d = np.abs(c - ref_col).max(axis=1)
        votes += (ins & (d < TOL)).astype(np.int16)
    return votes


diag = float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)))
step = diag * 0.006
print("diag %.1f  step %.3f" % (diag, step))

base_votes = score(pts, col)
seed = base_votes >= 3
print("seeds (>=3 views agree):", int(seed.sum()))

grown_p, grown_c = [pts[seed]], [col[seed]]
# grow around each seed along its viewing ray from the first registered camera
origin = C[0]
for radius in range(1, 7):
    cand = []
    for k in range(1, radius + 1):
        for sign in (-1, 1):
            o = pts[seed] + (pts[seed] - origin) / np.maximum(
                np.linalg.norm(pts[seed] - origin, axis=1, keepdims=True), 1e-9
            ) * step * k * sign
            cand.append(o)
    cand = np.concatenate(cand)
    votes = score(cand, np.tile(col[seed], (2 * radius, 1)))
    ok = votes >= 3
    if ok.any():
        grown_p.append(cand[ok])
        grown_c.append(np.tile(col[seed], (2 * radius, 1))[ok])
    print("  radius", radius, "accepted", int(ok.sum()))

allp = np.concatenate(grown_p)
allc = np.concatenate(grown_c)
vox = diag / 300.0
keys = np.floor(allp / vox).astype(np.int64)
_, idx = np.unique(keys, axis=0, return_index=True)
allp, allc = allp[idx], (allc[idx] * 255).astype(np.uint8)
print("grown points", len(allp))

blob = np.zeros(len(allp), dtype=[("xyz", "<f4", 3), ("rgb", "u1", 3)])
blob["xyz"] = allp.astype(np.float32)
blob["rgb"] = allc
(RUN / "scene" / "points_photo.bin").write_bytes(blob.tobytes())
print("extent", np.round(allp.max(axis=0) - allp.min(axis=0), 1))

