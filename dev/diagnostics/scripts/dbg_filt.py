
"""Densified clouds fail the voxel and outlier stages when a few points sit far out.

Rewriting the tail of the geometry stage: measure what the filters actually do to
the densified cloud before choosing thresholds."""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.geometry import densify, pointcloud as pc
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\bfd3727e-d17e-414d-9585-50a20e19342d")
sp = [p for p in sorted((RUN / "colmap").rglob("sparse/*")) if p.is_dir()]
model = max((read_model(p) for p in sp), key=lambda m: len(m.images))
pts, cols, notes = densify.densify(model, RUN / "colmap" / "images", densify.DensifyConfig())
stats = pc.bounds(pts)
print("diagonal", round(stats.diagonal, 1), "count", len(pts))
d = np.linalg.norm(pts - np.median(pts, axis=0), axis=1)
print("radial percentiles 50/90/99/max", np.round(np.percentile(d, [50, 90, 99]), 1), round(d.max(), 1))
voxel = stats.diagonal / 700
v, vc = pc.voxel_downsample(pts, cols, voxel)
print("voxel", round(voxel, 3), "->", len(v))
o, oc, removed = pc.statistical_outlier_removal(v, vc, nb_neighbors=16, std_ratio=2.0)
print("after outlier removal", len(o), "removed", removed)

