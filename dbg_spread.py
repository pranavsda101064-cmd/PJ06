
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.geometry.densify import spread_ratio
from atlas.reconstruction.parsing import read_model

base = Path(r"D:\Hackthon\PJ06\data_rail\projects\abe09ca9-4b54-447f-9bfd-d8bd07524c1c\runs")
for run in sorted(base.iterdir()):
    best = None
    for p in run.rglob("sparse/**"):
        if not p.is_dir():
            continue
        try:
            m = read_model(p)
        except Exception:
            continue
        if best is None or len(m.images) > len(best.images):
            best = m
    if best is None:
        continue
    r = spread_ratio(best.points, [i.center() for i in best.images.values()])
    print(run.name[:8], "cams", len(best.images), "pts", len(best.points), "spread %.4f" % r)

