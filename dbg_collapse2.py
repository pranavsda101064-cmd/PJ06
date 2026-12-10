
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.geometry import densify
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\abe09ca9-4b54-447f-9bfd-d8bd07524c1c\runs\e74feaa4-bb78-4674-9614-5b9c4cd713e3")
models = []
for p in sorted((RUN / "colmap" / "sparse").glob("attempt*/*")):
    try:
        m = read_model(p)
    except Exception:
        continue
    models.append((p, m))
    print(p.parent.name, p.name, "cams", len(m.images), "pts", len(m.points),
          "extent", np.round(m.points.max(0) - m.points.min(0), 3) if len(m.points) else "-")
best = max(models, key=lambda t: len(t[1].images))[1]
d, c, notes = densify.densify(best, RUN / "colmap" / "images", densify.DensifyConfig())
print("dense", notes, "extent", np.round(d.max(0) - d.min(0), 3) if len(d) else "-")

