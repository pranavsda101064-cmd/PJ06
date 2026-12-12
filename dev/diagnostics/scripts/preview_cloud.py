
"""Quick 3D preview of a packed .bin cloud so the shape can be checked without a browser."""
import sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

path = sys.argv[1]
out = sys.argv[2]
raw = np.fromfile(path, dtype=[("xyz", "<f4", 3), ("rgb", "u1", 3)])
xyz = raw["xyz"].astype(float)
c = raw["rgb"] / 255.0
# COLMAP world -> viewer axes
x, y, z = xyz[:, 0], xyz[:, 2], -xyz[:, 1]

fig = plt.figure(figsize=(16, 5), facecolor="white")
for k, (a, b, title) in enumerate([(x, z, "front (X vs viewer-Z)"), (x, y, "top (X vs viewer-Y)"), (y, z, None)]):
    ax = fig.add_subplot(1, 3, k + 1)
    ax.set_facecolor("white")
    ax.scatter(a, b, s=0.6, c=c, linewidths=0)
    ax.set_title(title or ("side (Y vs Z)")
                 , fontsize=9)
    ax.set_aspect("equal")
    for s in ax.spines.values():
        s.set_color("#ddd")
    ax.tick_params(colors="#999", labelsize=7)
fig.tight_layout()
fig.savefig(out, dpi=110)
print("points", len(xyz), "->", out)

