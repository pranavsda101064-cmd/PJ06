
"""Is depth actually observable here? Shift a proven point by 10% in depth and see
how much its correct pixel moves across the other views."""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
sp = [p for p in sorted((RUN / "colmap").rglob("sparse/*")) if p.is_dir()]
m = max((read_model(p) for p in sp), key=lambda q: len(q.images))
imgs = sorted(m.images.values(), key=lambda i: i.name)
pts = m.points.astype(np.float64)[::5]
rng = np.random.default_rng(0)
pts = pts + rng.normal(0, 0.02, pts.shape)

def uv(im, X):
    cam = m.cameras[im.camera_id]
    L = X @ im.rotation_w2c().T + np.asarray(im.tvec)
    z = np.maximum(L[:, 2], 1e-6)
    return np.stack([cam.fx * L[:, 0] / z + cam.cx, cam.fy * L[:, 1] / z + cam.cy], axis=1)

shifts = []
for j in imgs:
    o = np.asarray(j.center())
    for f in (0.9, 1.1):
        d = pts - o
        d /= np.linalg.norm(d, axis=1, keepdims=True)
        moved = pts + d * (np.linalg.norm(pts - o, axis=1, keepdims=True) * (f - 1))
        shifts.append(np.linalg.norm(uv(j, pts) - uv(j, moved), axis=1))
s = np.concatenate(shifts)
print("pixel shift for a 10%% depth error: median %.1f px, p10 %.1f, p90 %.1f" % (
    np.median(s), np.percentile(s, 10), np.percentile(s, 90)))

