
"""Radial check: do the SPARSE POINTS themselves sample the image correctly?

If the proven points land on matching pixels, the camera model is right and any
remaining disagreement in the refinement is the refinement's fault, not the pose's.
"""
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
for im in list(m.images.values())[:4]:
    cam = m.cameras[im.camera_id]
    arr = np.asarray(Image.open(RUN / "colmap" / "images" / im.name).convert("RGB").resize((cam.width, cam.height))).astype(np.float32) / 255
    X = pts @ np.asarray(im.rotation_c2w()) + np.asarray(im.tvec)   # w2c
    z = X[:, 2]
    ok = z > 1e-6
    u = cam.fx * X[:, 0] / np.where(ok, z, 1) + cam.cx
    v = cam.fy * X[:, 1] / np.where(ok, z, 1) + cam.cy
    ins = ok & (u >= 0) & (v >= 0) & (u < cam.width) & (v < cam.height)
    c = arr[v[ins].astype(int), u[ins].astype(int)]
    d = np.abs(c - col[ins]).max(axis=1)
    print("%-30s inside %4d  median diff %.3f  frac<0.10 %.2f  median u %.0f v %.0f" % (
        im.name[:30], ins.sum(), np.median(d), (d < 0.10).mean(), np.median(u[ins]), np.median(v[ins])))

