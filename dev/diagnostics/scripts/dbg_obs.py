
"""What do COLMAP's own 2D observations say about a proven point?

If the pixels written by COLMAP (in its database) match the point colour, the
rendered images ARE what was solved. If they do not, the render and the solve
disagree and no photometric metric can be trusted until that is understood.
"""
import json
import sqlite3
import sys
from pathlib import Path
import numpy as np
from PIL import Image

sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
m = read_model(RUN / "colmap" / "sparse" / "1")
imgs = sorted(m.images.values(), key=lambda i: i.name)
conn = sqlite3.connect(str(RUN / "colmap" / "database.db"))
ids = {name: i for i, name in conn.execute("SELECT image_id, name FROM images")}
print("db images", len(ids))
pts = m.points.astype(np.float64)
col = m.colors.astype(np.float32) / 255.0
w, h = 960, 540

diffs = []
for im in imgs[:6]:
    arr = np.asarray(Image.open(RUN / "colmap" / "images" / im.name).convert("RGB").resize((w, h))).astype(np.float32) / 255
    l = (pts - np.asarray(im.center(), float)) @ np.asarray(im.rotation_c2w(), float)
    z = l[:, 2]
    cam = m.cameras[im.camera_id]
    fx, fy, cx, cy = cam.params[0], cam.params[1], cam.params[2], cam.params[3]
    px = fx * l[:, 0] / z + cx
    py = fy * l[:, 1] / z + cy
    ok = (z > 1e-6) & (px >= 0) & (py >= 0) & (px < w) & (py < h)
    if ok.any():
        c = arr[py[ok].astype(int), px[ok].astype(int)]
        d = np.abs(c - col[ok]).max(axis=1)
        diffs.append(d)
        print(im.name[:26], "inside", ok.sum(), "median colour diff %.3f" % np.median(d))
conn.close()
if diffs:
    d = np.concatenate(diffs)
    print("overall median %.3f  frac<0.18 %.2f" % (np.median(d), (d < 0.18).mean()))

