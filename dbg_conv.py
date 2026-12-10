
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
m = read_model(RUN / "colmap" / "sparse" / "1")
pts = m.points.astype(np.float64)
im = sorted(m.images.values(), key=lambda i: i.name)[3]
cam = m.cameras[im.camera_id]
K = np.array([[cam.params[0], 0, cam.params[2]], [0, cam.params[1], cam.params[3]], [0, 0, 1]])
Rcw = np.asarray(im.rotation_c2w())          # NOTE: what does this really hold?
t = np.asarray(im.tvec)
for label, M in (("Rcw @ X + t", pts @ Rcw.T + t), ("X @ Rcw + t", pts @ Rcw + t),
                 ("X @ Rcw.T + t", pts @ Rcw.T + t), ("X @ Rcw - t", pts @ Rcw - t)):
    z = M[:, 2]
    ok = z > 0
    if ok.sum() == 0:
        print(label, "no points in front"); continue
    p = (K @ M[ok].T).T
    u = p[:, 0] / p[:, 2]; v = p[:, 1] / p[:, 2]
    inside = ((u >= 0) & (u < cam.width) & (v >= 0) & (v < cam.height)).mean()
    print("%-16s inside %.2f  median u %.0f v %.0f" % (label, inside, np.median(u), np.median(v)))
print("image", im.name, "center", np.round(im.center(), 2))

