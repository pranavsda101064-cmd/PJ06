
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, r"D:\Hackthon\PJ06")
from atlas.geometry import pointcloud as pc
from atlas.geometry.plyio import read_ply

RUN = Path(r"D:\Hackthon\PJ06\data_rail\projects\abe09ca9-4b54-447f-9bfd-d8bd07524c1c\runs\e74feaa4-bb78-4674-9614-5b9c4cd713e3\scene")
cloud = read_ply(RUN / "points.ply")
pts = cloud.points
cols = cloud.colors
print("shape", np.asarray(pts).shape)
s = pc.bounds(pts)
print("bounds", s.bounds_min, s.bounds_max, s.diagonal)
b = (RUN / "points.bin").read_bytes()
arr = np.frombuffer(b, dtype=np.uint8).reshape(-1, 15)
xyz = arr[:, :12].copy().view("<f4").reshape(-1, 3)
print("bin shape", xyz.shape, "min", xyz.min(0).round(2), "max", xyz.max(0).round(2))

