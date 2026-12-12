import sys, json, numpy as np
sys.path.insert(0, r'D:\Hackthon\PJ06')
import point_transformer_v3 as p
w = r'D:\Hackthon\PJ06\data\models\ptv3-scannet\scannet-semseg-pt-v3m1-0-base\model\model_best.pth'
import torch
sd = torch.load(w, map_location='cpu', weights_only=False)
print('top keys', list(sd.keys())[:6] if isinstance(sd, dict) else type(sd))
if isinstance(sd, dict):
    print('has config', 'config' in sd)
    st = sd.get('state_dict', sd)
    ks = list(st.keys())[:8]
    print('state keys', ks)
