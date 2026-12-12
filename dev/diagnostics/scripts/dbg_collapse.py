
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.geometry import densify, pointcloud as pc
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\abe09ca9-4b54-447f-9bfd-d8bd07524c1c\runs\e74feaa4-bb78-4674-9614-5b9c4cd713e3")
sp = [p for p in sorted((RUN / "colmap").rglob("sparse/*")) if p.is_dir()]
models = []
for p in sp:
    try:
        models.append(read_model(p))
    except Exception:
        pass
m = max(models, key=lambda q: len(q.images))
print("sparse extent", np.round(m.points.max(0) - m.points.min(0), 3), "n", len(m.points))
d, c, notes = densify.densify(m, RUN / "colmap" / "images", densify.DensifyConfig())
print("dense notes", notes)
if len(d):
    print("dense extent", np.round(d.max(0) - d.min(0), 4))

