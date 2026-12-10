import os, sys, json
root = r'D:\Hackthon\PJ06'
sys.path.insert(0, root)
os.environ['ATLAS_DATA_ROOT'] = root + r'\data_rail'
from atlas import storage
project = '8add6eb2-059c-4cea-a63d-273dd86aed04'
run = 'a1686e3e-ea73-4491-8034-df2de7ad548b'
p = storage.run_dir(project, run) / 'scene' / 'manifest.json'
m = json.loads(p.read_text(encoding='utf-8'))
al = m['mapanything']['worker']['alignment']
pts = m['points']
diag = pts['diagonal']
rel = al['rms_residual'] / diag
al['rms_relative'] = rel
al['note'] = al['note'] + '; residual is in reconstruction units and is also given relative to the scene diagonal'
import numpy as np
raw = np.frombuffer((storage.run_dir(project, run) / 'scene' / 'mapanything.bin').read_bytes(), dtype=np.uint8)
xyz = np.frombuffer((storage.run_dir(project, run) / 'scene' / 'mapanything.bin').read_bytes()[:(len(raw)//15)*15], dtype=np.float32)
fixed = np.frombuffer((storage.run_dir(project, run) / 'scene' / 'mapanything.bin').read_bytes(), dtype=np.uint8).reshape(-1, 15).copy()
p3 = fixed[:, :12].copy().view(np.float32).reshape(-1, 3)
centroids = p3
bmin = np.array(pts['bounds_min']); bmax = np.array(pts['bounds_max'])
inside = np.all((centroids >= bmin) & (centroids <= bmax), axis=1)
al['points_binary'] = 'scene/mapanything.bin'
al['in_bounds_fraction'] = float(inside.mean())
print('rms', al['rms_residual'], 'diag', diag, 'rel', rel, 'in_bounds', inside.mean())
p.write_text(json.dumps(m, indent=1), encoding='utf-8')
print('written')
