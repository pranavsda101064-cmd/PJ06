
"""Baseline check: how much side-to-side motion do these 20 views really have?

A structure-from-motion run along one straight line cannot recover depth from
colours alone. Before tuning anything, measure the geometry it actually got.
"""
import json
from pathlib import Path
import numpy as np

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1ab4ee13-7c35-4ba9-adf8-7adeacb96678")
man = json.loads((RUN / "scene" / "manifest.json").read_text())
C = np.array([c["center"] for c in man["cameras"]])
pts = np.array([man["points"]["bounds_min"], man["points"]["bounds_max"]])
diag = man["points"]["diagonal"]
mid = C.mean(axis=0)
span = C.max(axis=0) - C.min(axis=0)
print("camera span (X,Y,Z):", np.round(span, 2), " of scene diagonal", round(diag, 1))
# principal direction of the camera track vs its spread perpendicular to it
centred = C - mid
_, s, vt = np.linalg.svd(centred, full_matrices=False)
print("singular values of camera track:", np.round(s, 2))
perp = np.linalg.norm(centred @ vt[2], axis=-1) if s.shape[0] >= 3 else np.zeros(len(C))
print("track length %.1f  perpendicular spread %.2f" % (s[0], np.ptp(centred @ vt[2])))
print("ratio of track length to scene diagonal: %.2f" % (s[0] / diag))

