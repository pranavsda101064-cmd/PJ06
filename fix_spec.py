import json, sys
p = r'D:\Hackthon\PJ06\ma_spec.json'
import numpy as np
sys.path.insert(0, r'D:\Hackthon\PJ06')
sys.path.insert(0, r'C:\Users\ROG\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\LocalCache\local-packages\Python313\site-packages')
from atlas.geometry.mapanything import _pose_c2w
from atlas.reconstruction.parsing import read_model
from pathlib import Path
spec = json.loads(Path(p).read_text())
model = read_model(Path(r'D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1013a374-1a07-4bb4-ab7b-7d8d23bc6e6c\colmap\sparse\attempt2\1'))
by_name = {im.name: im for im in model.images.values()}
for v in spec['views']:
    v['pose_c2w'] = _pose_c2w(by_name[v['name']]).tolist()
Path(p).write_text(json.dumps(spec))
print('patched', len(spec['views']))
