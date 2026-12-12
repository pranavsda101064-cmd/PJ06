import os, sys, traceback
from huggingface_hub import snapshot_download

ROOT = r'D:\Hackthon\PJ06\data\models'
os.makedirs(ROOT, exist_ok=True)

TARGETS = [
    ('facebook/map-anything-apache', 'map-anything-apache', ['config.json', 'model.safetensors', 'README.md', '*.md']),
    ('IDEA-Research/grounding-dino-tiny', 'grounding-dino-tiny', None),
    ('facebook/sam2.1-hiera-tiny', 'sam2.1-hiera-tiny', None),
]

for repo, name, allow in TARGETS:
    dest = os.path.join(ROOT, name)
    try:
        p = snapshot_download(repo_id=repo, local_dir=dest, allow_patterns=allow,
                              ignore_patterns=['*.bin', '*.h5', '*.msgpack', '*.onnx'] if allow is None else None)
        print('OK', repo, '->', dest)
    except Exception:
        print('FAIL', repo)
        traceback.print_exc()
    sys.stdout.flush()
