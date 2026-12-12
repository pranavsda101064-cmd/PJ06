
"""Instrument the geometry stage exactly as the pipeline runs it."""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.geometry import densify, pointcloud as pc
from atlas.reconstruction.parsing import read_model
from atlas.reconstruction.base import PRESETS

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\877fda62-96af-4ed9-8397-bdfa771db44b")
sp = [p for p in sorted((RUN / "colmap").rglob("sparse/*")) if p.is_dir()]
model = max((read_model(p) for p in sp), key=lambda m: len(m.images))
print("prefiltered points.bin count:", (RUN / "scene" / "points.bin").stat().st_size // 15)
print("ply count:", (RUN / "scene" / "points.ply").read_text(errors="ignore").split("element vertex ")[1].split()[0])
# rerun densify and print sizes at each stage using pipeline logic
points = model.points.astype(np.float32)
colors = model.colors
print("sparse", len(points))
d_pts, d_cols, notes = densify.densify(model, RUN / "colmap" / "images", densify.DensifyConfig())
print("dense", len(d_pts), notes.get("final"))

