import sys, json, numpy as np
sys.path.insert(0, r'D:\Hackthon\PJ06')
from pathlib import Path
from atlas.geometry.ptv3 import run_ptv3, Ptv3Config, SCANNET_CLASSES
from atlas.config import get_settings
import os
os.environ['ATLAS_DATA_ROOT'] = r'D:\Hackthon\PJ06\data_rail'
s = get_settings()
print('settings', s.ptv3_python, s.ptv3_weights)
ply = Path(r'D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1013a374-1a07-4bb4-ab7b-7d8d23bc6e6c\scene\points.ply')
from atlas.geometry.plyio import read_ply
cloud = read_ply(ply)
print('cloud', len(cloud.points))
r = run_ptv3(ply, Ptv3Config(), settings=s)
print('status', r.status, r.reason[:200])
print('labels', len(r.labels), 'idx', len(r.indices), 'hist', r.report.get('worker', {}).get('histogram'))
