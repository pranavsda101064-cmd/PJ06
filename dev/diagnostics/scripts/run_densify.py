
import sys, time
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model
from atlas.geometry import densify

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
sp = [p for p in sorted((RUN / "colmap").rglob("sparse/*")) if p.is_dir()]
model = max((read_model(p) for p in sp), key=lambda m: len(m.images))
t = time.time()
pts, cols, notes = densify.densify(model, RUN / "colmap" / "images", densify.DensifyConfig())
print(notes, "%.1fs" % (time.time() - t))
print("extent", np.round(pts.max(0) - pts.min(0), 1), "count", len(pts))
blob = np.zeros(len(pts), dtype=[("xyz", "<f4", 3), ("rgb", "u1", 3)])
blob["xyz"] = pts; blob["rgb"] = cols
(RUN / "scene" / "points_dense.bin").write_bytes(blob.tobytes())

