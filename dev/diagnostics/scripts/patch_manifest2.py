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
al.setdefault('rms_relative', al['rms_residual'] / m['points']['diagonal'])
p.write_text(json.dumps(m, indent=1), encoding='utf-8')
print(json.dumps(al))
