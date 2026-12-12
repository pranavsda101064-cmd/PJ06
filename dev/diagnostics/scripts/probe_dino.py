import sys
sys.path.insert(0, r'D:\Hackthon\PJ06')
sys.path.insert(0, r'C:\Users\ROG\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\LocalCache\local-packages\Python313\site-packages')
from pathlib import Path
from atlas.perception.detector import build_detector
d = build_detector('auto')
print('available', d.available())
img = sorted(Path(r'D:\Hackthon\PJ06\data_rail\projects\8add6eb2-059c-4cea-a63d-273dd86aed04\runs\1013a374-1a07-4bb4-ab7b-7d8d23bc6e6c\colmap\images').glob('*.png'))[0]
print('image', img.name)
dets = d.detect(img, ['wagon', 'railway track', 'wheel', 'text'], threshold=0.25)
for x in dets[:8]:
    print(round(x.confidence, 3), x.label, [round(v) for v in x.box])
