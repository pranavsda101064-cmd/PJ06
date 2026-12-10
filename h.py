
import numpy as np
from PIL import Image
im = Image.open(r"D:\Hackthon\PJ06\shots\view_00.png")
a = np.asarray(im.resize((480, 270))).astype(np.float32)/255
u = np.histogram(a, bins=50, range=(0,1))[0]
print("histogram buckets non-zero:", int((u > 0).sum()), "of 50")
print("unique levels in red channel:", len(np.unique(np.asarray(im)[:, :, 0])))
print("colour range", a.reshape(-1,3).min(0), a.reshape(-1,3).max(0))

