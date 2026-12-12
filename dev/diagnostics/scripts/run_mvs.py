
import sys, time
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model
from atlas.geometry import mvs

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
sp = [p for p in sorted((RUN / "colmap").rglob("sparse/*")) if p.is_dir()]
model = max((read_model(p) for p in sp), key=lambda m: len(m.images))
print("model images", len(model.images), "points", len(model.points))
t = time.time()
pts, cols, notes = mvs.sweep(model, RUN / "colmap" / "images", mvs.SweepConfig(working_scale=4, plane_count=40),
                            lambda s, p, msg: print(" ", s, round(p, 2), msg))
print("notes", notes, "in %.1fs" % (time.time() - t))
if len(pts):
    print("extent", np.round(pts.max(0) - pts.min(0), 1), "count", len(pts))
    blob = np.zeros(len(pts), dtype=[("xyz", "<f4", 3), ("rgb", "u1", 3)])
    blob["xyz"] = pts; blob["rgb"] = cols
    (RUN / "scene" / "points_refined.bin").write_bytes(blob.tobytes())

