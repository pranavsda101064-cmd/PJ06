
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.reconstruction.parsing import read_model

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\901bd30b-3754-4aa4-b4ff-f90a5cbf5a09")
sp = [p for p in sorted((RUN / "colmap").rglob("sparse/*")) if p.is_dir()]
m = max((read_model(p) for p in sp), key=lambda q: len(q.images))
P = m.points
print("n", len(P), "extent", np.round(P.max(0) - P.min(0), 1))
med = np.median(P, axis=0)
d = np.linalg.norm(P - med, axis=1)
for q in (50, 75, 90, 95, 97, 98, 99, 99.5, 99.9):
    print("  p%-5s %7.1f" % (q, np.percentile(d, q)))
print("max", round(d.max(), 1))
# MAD-based spread
mad = np.median(np.abs(d - np.median(d)))
print("median", round(np.median(d), 1), "MAD", round(mad, 1))

