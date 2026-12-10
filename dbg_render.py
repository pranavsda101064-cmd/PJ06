
import numpy as np
from PIL import Image
import render_wagon as rw  # reruns the render on import

# Rebuild the plan exactly as the module does, but print the projected rects.
cam = (-1.55, 1.15)
for z, tex, (x0, x1, y0, y1) in sorted(rw.plan, key=lambda i: i[0]):
    d = rw.CAM_Z - z
    left = rw.F * (x0 - cam[0]) / d + rw.W / 2
    right = rw.F * (x1 - cam[0]) / d + rw.W / 2
    top = rw.H / 2 - rw.F * (y1 - cam[1]) / d
    bottom = rw.H / 2 - rw.F * (y0 - cam[1]) / d
    print("z=%.2f %-9s x=%4d..%4d y=%4d..%4d  size=%dx%d" % (
        z, tex.mode, left, right, top, bottom, right - left, bottom - top))

