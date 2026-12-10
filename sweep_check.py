
"""Reweight swept points toward the sparse surface so the sweep cannot fill
empty volume: each candidate is kept only if it is close in depth to the sparse
cloud near it, which suppresses the repeated figure at half the true depth."""
import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
sparse_dirs = [p for p in sorted((RUN / "colmap" / "sparse").iterdir()) if p.is_dir()]
model = max((read_model(p) for p in sparse_dirs), key=lambda m: len(m.images))
sparse = model.points.astype(np.float64)
centers = np.array([im.center() for im in model.images.values()], dtype=np.float64)

raw = np.fromfile(RUN / "scene" / "points_photo.bin", dtype=[("xyz", "<f4", 3), ("rgb", "u1", 3)])
pts = raw["xyz"].astype(np.float64) * 1.0
cols = raw["rgb"]

# Distance from each candidate to the nearest sparse point, then keep the
# candidates that are near a *proven* point. The sweep's ghost layers sit far
# from the sparse surface and are dropped here.
tree = cKDTree(sparse)
dist, _ = tree.query(pts, k=1)
diag = float(np.linalg.norm(sparse.max(axis=0) - sparse.min(axis=0)))
print("diag %.2f  dist pct 10/50/90 = %.2f %.2f %.2f" % (diag, *np.percentile(dist, [10, 50, 90])))

for tol in (0.02, 0.03, 0.05, 0.08):
    keep = dist < diag * tol
    print("  tol %.2f -> %d points" % (tol, keep.sum()))

