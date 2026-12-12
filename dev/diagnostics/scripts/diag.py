
"""Diagnose why a project's views fail to reconstruct, using the stored images."""
import json
import sys
import urllib.request

sys.path.insert(0, r"D:\Hackthon\PJ06")
from pathlib import Path

from atlas.reconstruction.pycolmap_backend import PycolmapReconstructor, _match_health, _explain_failure
from atlas.reconstruction.base import ReconstructionConfig, ReconstructionError

pid = sys.argv[1]
root = Path(r"D:\Hackthon\PJ06\data_rail\projects") / pid
image_dir = root / "images"
work = root / "diag_work"

cfg = ReconstructionConfig(preset="preview", max_image_size=1000, max_num_features=8192,
                           single_camera=True, num_threads=4, use_gpu=False, run_dense="off")
rec = PycolmapReconstructor()
try:
    rec.run(image_dir, work, cfg, lambda *a: None)
    print("RECONSTRUCTED")
except ReconstructionError as exc:
    print("stage:", exc.stage)
    print("message:", exc)

