import sys, json
sys.path.insert(0, r'D:\Hackthon\PJ06')
sys.path.insert(0, r'C:\Users\ROG\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\LocalCache\local-packages\Python313\site-packages')
from pathlib import Path
import glob
from atlas.config import get_settings
from atlas.geometry import mapanything
from atlas.reconstruction.parsing import read_model

s = get_settings()
run = Path(sys.argv[1])
best, best_n = None, -1
for cam in glob.glob(str(run / 'colmap' / 'sparse' / 'attempt*' / '*')):
    if not (Path(cam) / 'cameras.bin').exists(): continue
    m = read_model(Path(cam))
    if len(m.images) > best_n: best, best_n = Path(cam), len(m.images)
model = read_model(best)
views = mapanything._select_views(model, 8)
spec = {
  'model_path': str(s.mapanything_model),
  'images_dir': str(run / 'colmap' / 'images'),
  'max_image_size': 518, 'max_points': 400000, 'allow_cpu': True,
  'out_ply': r'D:\Hackthon\PJ06\ma_out.ply', 'out_report': r'D:\Hackthon\PJ06\ma_report.json',
  'views': [{'name': im.name, 'intrinsics': cam.matrix().tolist(), 'pose_c2w': im.rotation_c2w().tolist()} for im, cam in views],
}
Path(r'D:\Hackthon\PJ06\ma_spec.json').write_text(json.dumps(spec), encoding='utf-8')
print('spec written', len(spec['views']))
