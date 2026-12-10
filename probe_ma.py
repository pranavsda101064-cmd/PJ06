import sys, json, glob
sys.path.insert(0, r'C:\Users\ROG\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\LocalCache\local-packages\Python313\site-packages')
from pathlib import Path
sys.path.insert(0, r'D:\Hackthon\PJ06')
from atlas.config import get_settings
from atlas.geometry import mapanything
from atlas.reconstruction.parsing import read_model

s = get_settings()
print('available:', mapanything.mapanything_available(s))
run = Path(sys.argv[1])
best, best_n = None, -1
for cam in glob.glob(str(run / 'colmap' / 'sparse' / 'attempt*' / '*')):
    if not (Path(cam) / 'cameras.bin').exists():
        continue
    m = read_model(Path(cam))
    if len(m.images) > best_n:
        best, best_n = Path(cam), len(m.images)
print('model', best, best_n)
model = read_model(best)
res = mapanything.run_mapanything(model, run / 'colmap' / 'images', settings=s, on_progress=lambda *a: print('progress', a[0], a[2], flush=True))
print('status', res.status, 'reason', res.reason[:400])
print('points', len(res.points), json.dumps(res.report)[:300])
