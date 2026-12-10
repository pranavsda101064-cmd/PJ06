
"""Score COLMAP's proven sparse points the same way the refinement scores new ones.

Ground truth first: if the proven points do not pass, the scorer is broken.
"""
import sys
from pathlib import Path
import numpy as np
from PIL import Image

sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
SP = [p for p in sorted((RUN / "colmap" / "sparse").iterdir()) if p.is_dir()]


def score_at(model, tex, R, C, fx, fy, cx, cy, w, h, p, ref):
    votes = np.zeros(len(p), np.int16)
    for v in range(len(R)):
        local = (p - C[v]) @ R[v]
        z = local[:, 2]
        ok = z > 1e-6
        px = fx * local[:, 0] / np.where(ok, z, 1) + cx
        py = fy * local[:, 1] / np.where(ok, z, 1) + cy
        x = np.round(px).astype(int); y = np.round(py).astype(int)
        ins = ok & (x >= 0) & (y >= 0) & (x < w) & (y < h)
        if not ins.any():
            continue
        c = tex[v][y[ins], x[ins]]
        votes[ins] += (np.abs(c - ref[ins]).max(axis=1) < 0.18)  # only visited points vote
    return votes


for d in SP:
    m = read_model(d)
    imgs = sorted(m.images.values(), key=lambda i: i.name)
    cam = m.cameras[imgs[0].camera_id]
    S = 2
    w, h = cam.width // S, cam.height // S
    fx, fy, cx, cy = cam.params[0]/S, cam.params[1]/S, cam.params[2]/S, cam.params[3]/S
    R = np.array([np.asarray(i.rotation_c2w(), float) for i in imgs])
    C = np.array([i.center() for i in imgs], float)
    tex = [np.asarray(Image.open(RUN / "colmap" / "images" / i.name).convert("RGB").resize((w, h))).astype(np.float32)/255 for i in imgs]
    pts = m.points.astype(np.float64)
    col = m.colors.astype(np.float32)/255.0
    v = score_at(m, tex, R, C, fx, fy, cx, cy, w, h, pts, col)
    print("%s images=%d points=%d  votes>=2: %d  votes>=3: %d  max %d" % (
        d.name, len(imgs), len(pts), (v >= 2).sum(), (v >= 3).sum(), v.max()))

