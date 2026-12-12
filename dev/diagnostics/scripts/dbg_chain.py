
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.geometry import densify, pointcloud as pc
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\c9d30e3c-d171-46ef-bae3-309490b4ca68")
sp = [p for p in sorted((RUN / "colmap").rglob("sparse/*")) if p.is_dir()]
model = max((read_model(p) for p in sp), key=lambda m: len(m.images))
pts, cols, notes = densify.densify(model, RUN / "colmap" / "images", densify.DensifyConfig())
print("densify", notes)
pts, cols, t = densify.trim_outliers(pts, cols, model.points)
print("trim", t, "->", len(pts), "diag", round(float(np.linalg.norm(pts.max(0)-pts.min(0))),1))
s = pc.bounds(pts)
print("bounds", s.diagonal)
v = s.diagonal / 700
v_pts, v_cols = pc.voxel_downsample(pts, cols, v)
print("voxel", round(v,3), "->", len(v_pts))
o, oc, rem = pc.statistical_outlier_removal(v_pts, v_cols, 16, 2.0)
print("outlier", len(o), "removed", rem)

