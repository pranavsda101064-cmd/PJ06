import json, sys, torch
sys.path.insert(0, r'D:\Hackthon\PJ06\scripts')
from pathlib import Path
from mapanything_worker import build_model
p = Path(r'D:\Hackthon\PJ06\data\models\map-anything-apache')
m = build_model(p, torch.float32)
n = sum(x.numel() for x in m.parameters())
print('params', n)
print('bytes GB', n*4/1e9)
m = m.to(device='cuda', dtype=torch.float32)
print('moved ok', torch.cuda.mem_get_info())
