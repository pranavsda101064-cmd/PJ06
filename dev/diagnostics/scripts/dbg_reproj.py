
"""Debug: does the 2-camera model's point cloud reproject with the 2-camera poses?"""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
m = read_model(RUN / "colmap" / "sparse" / "0")
for im in m.images.values():
    print("IMG", im.name, "cam", im.camera_id)
    print("  rot_c2w[0]", np.round(np.asarray(im.rotation_c2w())[0], 3))
    print("  center", np.round(im.center(), 3))
cams = m.cameras
for cid, c in cams.items():
    print("CAM", cid, c.model, c.width, c.height, np.round(c.params, 2))
print("points bbox", np.round(m.points.min(0), 2), np.round(m.points.max(0), 2))
# manual reprojection with each image's own camera
for im in m.images.values():
    cam = m.cameras[im.camera_id]
    R = np.asarray(im.rotation_c2w(), float)
    t = np.asarray(im.tvec, float)
    X = m.points.astype(float)
    l = X @ R.T + t
    z = l[:, 2]
    ok = z > 1e-6
    fx, fy, cx, cy = cam.params[0], cam.params[1], cam.params[2], cam.params[3]
    px = fx * l[:, 0] / np.where(ok, z, 1) + cx
    py = fy * l[:, 1] / np.where(ok, z, 1) + cy
    inside = ok & (px >= 0) & (py >= 0) & (px < cam.width) & (py < cam.height)
    print("IMG", im.name[:22], "z>0 %.2f" % ok.mean(), "inside %d of %d" % (inside.sum(), len(X)),
          "median px %.0f py %.0f" % (np.median(px), np.median(py)))

