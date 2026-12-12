import os, sys, json
root = r'D:\Hackthon\PJ06'
sys.path.insert(0, root)
os.environ['ATLAS_DATA_ROOT'] = root + r'\data_rail'
from atlas import db
from atlas.config import get_settings
from atlas import storage
project = '8add6eb2-059c-4cea-a63d-273dd86aed04'
run = 'a1686e3e-ea73-4491-8034-df2de7ad548b'
m = json.loads((storage.run_dir(project, run) / 'scene' / 'manifest.json').read_text(encoding='utf-8'))
for key in ('points', 'geometry_label', 'mapanything', 'ptv3', 'mono_depth', 'dense_status', 'mesh_ply'):
    v = m.get(key)
    print(key, '=>', json.dumps(v)[:700] if not isinstance(v, str) else v)
