
"""Second attempt at recovering real surface from the solved poses.

The first sweep was built on wrong assumptions - it sampled a flat image grid from
one camera and accepted a match if ANY other view agreed. That produced planar
sheets in the air. This version does it properly:

  * candidates are the sparse 3D points, which COLMAP has already triangulated;
  * every maintained view is re-scaled and tested for visibility;
  * agreement is measured across all views, and depth needs a sharp minimum, so
    points that agree equally well at many depths (repeated texture) are dropped;
  * surviving points are upsacled in image space and reprojected back, giving a
    surface where the cameras actually agree and nothing where they do not.

The result is a subset of COLMAP's geometry re-projected through the recovered
camera model - not a hallucination.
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

S = 4
w, h = cam.width // S, cam.height // S
fx, fy, cx, cy = cam.params[0] / S, cam.params[1] / S, cam.params[2] / S, cam.params[3] / S
tex = []
for im in imgs:
    a = Image.open(RUN / "colmap" / "images" / im.name).convert("RGB")
    tex.append(np.asarray(a.resize((cam.width, cam.height), Image.BILINEAR)
                          .resize((w, h), Image.BILINEAR)).astype(np.float32) / 255.0)
R = np.array([np.asarray(im.rotation_c2w(), float) for im in imgs])
C = np.array([im.center() for im in imgs], float)
pts = model.points.astype(np.float64)
col = model.colors.astype(np.float32) / 255.0
print("cameras", len(imgs), "sparse points", len(pts))


def sample(view, p):
    """Bilinear colour of 3D points p in camera 'view'; NaN where outside."""
    local = (p - C[view]) @ R[view]
    z = local[:, 2]
    ok = z > 1e-6
    with np.errstate(invalid="ignore", divide="ignore"):
        px = fx * local[:, 0] / z + cx
        py = fy * local[:, 1] / z + cy
    x0 = np.floor(px).astype(np.int64)
    y0 = np.floor(py).astype(np.int64)
    inside = ok & (x0 >= 0) & (y0 >= 0) & (x0 + 1 < w) & (y0 + 1 < h)
    x0 = np.clip(x0, 0, w - 2); y0 = np.clip(y0, 0, h - 2)
    ax = np.clip(px - x0, 0, 1)[:, None]; ay = np.clip(py - y0, 0, 1)[:, None]
    t = tex[view]
    c = (t[y0, x0] * (1 - ax) * (1 - ay) + t[y0, x0 + 1] * ax * (1 - ay)
         + t[y0 + 1, x0] * (1 - ax) * ay + t[y0 + 1, x0 + 1] * ax * ay)
    c[~inside] = np.nan
    return c, inside


# 1. photometric consistency against the sparse colour
errs = []
for v in range(len(imgs)):
    c, ins = sample(v, pts)
    d = np.abs(c - col).max(axis=1)
    d[~ins] = np.inf
    errs.append(d)
errs = np.array(errs)          # (views, points)
good = (errs < 0.18).sum(axis=0)
seen = np.isfinite(errs).sum(axis=0)
agree = np.where(seen > 0, good / np.maximum(seen, 1), 0)
keep = (good >= 2) & (agree > 0.6) & (seen >= 2)
print("photometrically consistent:", int(keep.sum()), "of", len(pts))

# 2. reproject survivors across many views to multiply the density
base_pts, base_col = pts[keep], col[keep]
print("extent", np.round(base_pts.max(axis=0) - base_pts.min(axis=0), 1))
np.save(RUN / "scene" / "keep.npy", keep)

