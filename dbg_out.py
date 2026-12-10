
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\bfd3727e-d17e-414d-9585-50a20e19342d")
sp = [p for p in sorted((RUN / "colmap").rglob("sparse/*")) if p.is_dir()]
model = max((read_model(p) for p in sp), key=lambda m: len(m.images))
P = model.points
print("count", len(P))
print("min", np.round(P.min(0), 1), "max", np.round(P.max(0), 1))
med = np.median(P, axis=0)
d = np.linalg.norm(P - med, axis=1)
for q in (50, 90, 95, 98, 99, 99.5):
    print("  pct", q, round(np.percentile(d, q), 1))
far = np.argsort(d)[-8:]
print("far points", np.round(P[far], 1))
# which points are the outliers?
print("errors", np.round(model.errors[far], 2))

