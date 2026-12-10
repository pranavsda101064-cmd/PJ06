
"""Measure how photometrically consistent COLMAP's own sparse points are.

If the ground truth is that good, the scoring is right. If even the proven points
fail, the scoring is wrong and must not be used to judge anything.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, r"D:\Hackthon\PJ06")

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
sys.path.insert(0, str(RUN.parent.parent.parent))
from atlas.reconstruction.parsing import read_model

sparse_dirs = [p for p in sorted((RUN / "colmap" / "sparse").iterdir()) if p.is_dir()]
for d in sparse_dirs:
    m = read_model(d)
    print(d.name, "images", len(m.images), "points", m.points.shape[0],
          "mean reproj", round(m.mean_reprojection_error or -1, 3))
    imgs = sorted(m.images.values(), key=lambda i: i.name)
    cam = m.cameras[imgs[0].camera_id]
    S = 2
    w, h = cam.width // S, cam.height // S
    fx, fy, cx, cy = cam.params[0]/S, cam.params[1]/S, cam.params[2]/S, cam.params[3]/S
    R = np.array([np.asarray(i.rotation_c2w(), float) for i in imgs])
    C = np.array([i.center() for i in imgs], float)
    pts = m.points.astype(np.float64)
    col = m.colors.astype(np.float32)/255.0
    tex = []
    for i in imgs:
        a = Image.open(RUN / "colmap" / "images" / i.name).convert("RGB").resize((w, h), Image.BILINEAR)
        tex.append(np.asarray(a).astype(np.float32)/255.0)
    diffs = []
    for v in range(len(imgs)):
        local = (pts - C[v]) @ R[v]
        z = local[:, 2]
        ok = z > 1e-6
        px = fx*local[:,0]/np.where(ok,z,1) + cx
        py = fy*local[:,1]/np.where(ok,z,1) + cy
        x0 = np.floor(px).astype(int); y0 = np.floor(py).astype(int)
        ins = ok & (x0>=0)&(y0>=0)&(x0<w)&(y0<h)
        if not ins.any():
            continue
        c = tex[v][y0[ins], x0[ins]]
        diffs.append(np.abs(c - col[ins]).max(axis=1))
    d = np.concatenate(diffs)
    print("  sampled", len(d), "median colour diff %.3f  p25 %.3f  frac<0.16 %.2f  frac<0.30 %.2f" % (
        np.median(d), np.percentile(d, 25), (d<0.16).mean(), (d<0.30).mean()))
    print("  point colours sample", col[:3])

