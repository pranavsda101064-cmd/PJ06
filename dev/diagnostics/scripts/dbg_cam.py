
"""Which camera actually saw these 3D points? Try every image, every convention."""
import sys
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
m = read_model(RUN / "colmap" / "sparse" / "1")
pts = m.points.astype(np.float64)
col = m.colors.astype(np.float32) / 255.0
others = [p for p in sorted((RUN / "colmap" / "sparse").iterdir()) if p.is_dir()]
print("points", len(pts), "bbox", np.round(pts.min(0), 2), np.round(pts.max(0), 2))

best = []
for im in m.images.values():
    arr = np.asarray(Image.open(RUN / "colmap" / "images" / im.name).convert("RGB")).astype(np.float32) / 255
    cam = m.cameras[im.camera_id]
    k = cam.model.split("_")[0]
    fx, fy, cx, cy = cam.params[0], cam.params[1], cam.params[2], cam.params[3]
    if k == "SIMPLE" or cam.model == "SIMPLE_PINHOLE":
        fx = fy = cam.params[0]; cx, cy = cam.params[1], cam.params[2]
    R = np.asarray(im.rotation_c2w())
    t = np.asarray(im.tvec)
    for label, X in (("Rcw", pts @ R.T + t), ("RcwT", pts @ R + t)):
        z = X[:, 2]
        ok = z > 1e-6
        u = fx * X[:, 0] / np.where(ok, z, 1) + cx
        v = fy * X[:, 1] / np.where(ok, z, 1) + cy
        ins = ok & (u >= 0) & (v >= 0) & (u < 960) & (v < 540)
        if ins.sum() < 50:
            continue
        c = arr[np.clip(v[ins].astype(int), 0, 539), np.clip(u[ins].astype(int), 0, 959)]
        d = np.abs(c - col[ins]).max(axis=1)
        best.append((np.median(d), im.name[:26], label, int(ins.sum()), cam.model, np.round(cam.params, 1)))
best.sort()
for b in best[:6]:
    print("median colour diff %.3f  %s  %s  inside %d  %s %s" % b)

