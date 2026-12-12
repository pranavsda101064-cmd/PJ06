import numpy as np
from PIL import Image
a = np.asarray(Image.open(r'D:\Hackthon\PJ06\shots\view_00.png').convert('RGB')).astype(int)
row = a[200]
# find columns that are near-white for a long vertical run
white = (a.mean(axis=2) > 235)
colfrac = white.mean(axis=0)
cols = np.where(colfrac > 0.5)[0]
print('near-white columns:', cols[:20], '...', cols[-5:] if len(cols) else '', 'count', len(cols))
print('row200 at 470..520:', [tuple(row[x]) for x in range(470, 521, 5)])
print('mean', a.mean(axis=(0,1)))
