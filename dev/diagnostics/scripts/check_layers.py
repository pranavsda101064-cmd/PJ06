import os, sys, json, numpy as np
root = r'D:\Hackthon\PJ06'
sys.path.insert(0, root)
os.environ['ATLAS_DATA_ROOT'] = root + r'\data_rail'
from atlas import storage
from atlas.geometry.plyio import read_ply
project = '8add6eb2-059c-4cea-a63d-273dd86aed04'
run = 'a1686e3e-ea73-4491-8034-df2de7ad548b'
scene = storage.run_dir(project, run) / 'scene'
p = read_ply(scene / 'ptv3_semantics.ply')
print('points', p.points.shape, 'colors', None if p.colors is None else p.colors.shape)
print('labels', None if p.labels is None else (p.labels.shape, p.labels.dtype, len(set(p.labels.tolist()))))
print('names', getattr(p, 'label_names', None) and len(p.label_names))
print('finite', bool(np.isfinite(p.points).all()))
lab = scene / 'ptv3_labels.bin'
raw = np.fromfile(lab, dtype=np.int64)
print('bin bytes', lab.stat().st_size)
for f in sorted(scene.iterdir()):
    print(' ', f.name, f.stat().st_size)
