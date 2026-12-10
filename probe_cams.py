import sys, glob, os
sys.path.insert(0, r'C:\Users\ROG\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\LocalCache\local-packages\Python313\site-packages')
import pycolmap
root = sys.argv[1]
for cam in sorted(glob.glob(os.path.join(root, 'attempt*', '*', 'cameras.bin'))):
    d = os.path.dirname(cam)
    try:
        m = pycolmap.Reconstruction(d)
    except Exception as exc:
        print('ERR', d, type(exc).__name__)
        continue
    for c in m.cameras.values():
        print(d.split('sparse')[-1], c.model.name, [round(x, 2) for x in c.params], c.width, c.height, 'imgs', len(m.images), 'pts', len(m.points3D))
