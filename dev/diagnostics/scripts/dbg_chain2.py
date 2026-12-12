
import sys
from pathlib import Path
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.geometry import densify, pointcloud as pc
from atlas.reconstruction.parsing import read_model
import numpy as np

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\877fda62-96af-4ed9-8397-bdfa771db44b")
sp = [p for p in sorted((RUN / "colmap").rglob("sparse/*")) if p.is_dir()]
model = max((read_model(p) for p in sp), key=lambda m: len(m.images))
pts, cols, notes = densify.densify(model, RUN / "colmap" / "images", densify.DensifyConfig())
print("densify", notes)
pts2, cols2 = pc.remove_non_finite(np.asarray(pts, np.float32), cols)
pts3, cols3, t = densify.trim_outliers(pts2, cols2, model.points)
print("after trim", len(pts3), "diag", round(float(np.linalg.norm(pts3.max(0)-pts3.min(0))),1), "trim", t)
s = pc.bounds(pts3)
v = s.diagonal / 700
v_pts, v_cols = pc.voxel_downsample(pts3, cols3, v)
print("voxel ->", len(v_pts))
o, oc, rem = pc.statistical_outlier_removal(v_pts, v_cols, 16, 2.0)
print("outlier ->", len(o), rem)

