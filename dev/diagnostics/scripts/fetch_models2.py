import os, sys, shutil, traceback
from huggingface_hub import hf_hub_download, snapshot_download

ROOT = r'D:\Hackthon\PJ06\data\models'
os.makedirs(ROOT, exist_ok=True)

def fetch(repo, dest, filename=None, ignore=None):
    try:
        if filename:
            path = hf_hub_download(repo_id=repo, filename=filename, local_dir=dest)
            print('OK', repo, filename, os.path.getsize(path), flush=True)
        else:
            snapshot_download(repo_id=repo, local_dir=dest, ignore_patterns=ignore)
            print('OK', repo, flush=True)
    except Exception:
        print('FAIL', repo, flush=True)
        traceback.print_exc()

fetch('facebook/map-anything-apache', os.path.join(ROOT, 'map-anything-apache'),
      filename='model.safetensors')
fetch('facebook/map-anything-apache', os.path.join(ROOT, 'map-anything-apache'),
      filename='config.json')
fetch('IDEA-Research/grounding-dino-tiny', os.path.join(ROOT, 'grounding-dino-tiny'),
      ignore=['*.bin', '*.h5', '*.onnx', '*.msgpack'])
fetch('facebook/sam2.1-hiera-tiny', os.path.join(ROOT, 'sam2.1-hiera-tiny'),
      ignore=['*.bin', '*.h5', '*.onnx', '*.msgpack'])
print('DONE', flush=True)
