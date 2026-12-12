
"""Final pass: keep the swept points that sit on the sparse surface, dedupe them,
and report before/after."""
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
diag = float(np.linalg.norm(sparse.max(axis=0) - sparse.min(axis=0)))

raw = np.fromfile(RUN / "scene" / "points_photo.bin", dtype=[("xyz", "<f4", 3), ("rgb", "u1", 3)])
pts = raw["xyz"].astype(np.float64)
cols = raw["rgb"]

dist, _ = cKDTree(sparse).query(pts, k=1)
keep = dist < diag * 0.03
pts, cols = pts[keep], cols[keep]

vox = diag / 260.0
keys = np.floor(pts / vox).astype(np.int64)
_, idx = np.unique(keys, axis=0, return_index=True)
pts, cols = pts[idx], cols[idx].astype(np.uint8)
print("kept", len(pts), "of", len(raw))

blob = np.zeros(len(pts), dtype=[("xyz", "<f4", 3), ("rgb", "u1", 3)])
blob["xyz"] = pts.astype(np.float32)
blob["rgb"] = cols
(RUN / "scene" / "points_photo.bin").write_bytes(blob.tobytes())
lo, hi = pts.min(axis=0), pts.max(axis=0)
side = hi - lo
print("extent", np.round(side, 1), "diag", round(float(np.linalg.norm(side)), 1))
print("size MB", round((RUN / "scene" / "points_photo.bin").stat().st_size / 1e6, 2))

