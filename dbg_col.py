
"""Check whether point colours or the images are flipped."""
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
print("point colour mean", np.round(col.mean(0), 3), "min", np.round(col.min(0), 3), "max", np.round(col.max(0), 3))
for name in ["view_00.png", "view_10.png"]:
    p = [q for q in (RUN / "colmap" / "images").iterdir() if q.name.endswith(name)][0]
    a = np.asarray(Image.open(p).convert("RGB").resize((960, 540))).astype(np.float32) / 255
    print(name, "image mean", np.round(a.mean((0, 1)), 3))
# now reproject with ONE image that certainly sees them
im = sorted(m.images.values(), key=lambda i: i.name)[0]
l = (pts - np.asarray(im.center())) @ np.asarray(im.rotation_c2w())
z = l[:, 2]
cam = m.cameras[im.camera_id]
px = cam.params[0] * l[:, 0] / z + cam.params[2]
py = cam.params[1] * l[:, 1] / z + cam.params[3]
ok = (z > 0) & (px >= 0) & (py >= 0) & (px < 960) & (py < 540)
p = [q for q in (RUN / "colmap" / "images").iterdir() if im.name.endswith(q.name)]
p = (RUN / "colmap" / "images" / im.name)
a = np.asarray(Image.open(p).convert("RGB")).astype(np.float32) / 255
samp = a[np.clip(py[ok].astype(int), 0, 539), np.clip(px[ok].astype(int), 0, 959)]
print("sampled mean", np.round(samp.mean(0), 3), "point mean", np.round(col[ok].mean(0), 3))
print("first 5 sampled", np.round(samp[:5], 2))
print("first 5 point  ", np.round(col[ok][:5], 2))
# is the point colour the complement?
print("complement check", np.round(1 - col[ok][:5], 2))

