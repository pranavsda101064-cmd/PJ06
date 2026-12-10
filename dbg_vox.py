
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.geometry import densify
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\bfd3727e-d17e-414d-9585-50a20e19342d")
sp = [p for p in sorted((RUN / "colmap").rglob("sparse/*")) if p.is_dir()]
model = max((read_model(p) for p in sp), key=lambda m: len(m.images))
p, c, n = densify.densify(model, RUN / "colmap" / "images", densify.DensifyConfig())
print("without Open3D:", n)
print("sparse bounds", np.round(model.points.min(0), 1), np.round(model.points.max(0), 1))
print("dense  bounds", np.round(p.min(0), 1), np.round(p.max(0), 1))

