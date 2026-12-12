import os, sys, json, numpy as np
sys.path.insert(0, r'D:\Hackthon\PJ06')
os.environ['ATLAS_MODELS_DIR'] = r'D:\Hackthon\PJ06\data\models'
os.environ['ATLAS_MAPANYTHING'] = '1'
from pathlib import Path
from atlas.config import get_settings
from atlas.reconstruction.parsing import read_model
from atlas.geometry import mapanything
s = get_settings()
print('age', mapanything.mapanything_available(s))
model_dir = Path(r'D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1013a374-1a07-4bb4-ab7b-7d8d23bc6e6c\colmap\sparse\attempt2\1')
m = read_model(model_dir)
print('images', len(m.images))
imgs = Path(r'D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1013a374-1a07-4bb4-ab7b-7d8d23bc6e6c\colmap\images')
print('imgs dir', imgs.exists())
r = mapanything.run_mapanything(m, imgs, mapanything.MapAnythingConfig(max_views=8), settings=s)
print('status', r.status, r.reason[:300])
print('points', len(r.points), 'align', r.report.get('worker', {}).get('alignment'))
