# 2D rail fine-tune plan

## Selected open candidate
- OSDaR23 (Open Sensor Data for Rail 2023): https://github.com/railway-sector/osdar23 / https://data.fid-move.de/dataset/osdar23
  - contains rail scene sensor data including images/annotations; verify exact label format/license before training.
- RailSem19: registration required (https://wilddash.cc/railsem19) - manual.

## Harness
- `scripts/finetune_yolo_rail.py` - trains a small YOLO detector on a YOLO-format rail dataset (components/defects) when dataset is available.
- Output model card under `data/models/rail-detector/`.

## Command (after dataset is prepared)
```powershell
.\.venvs\ptv3\Scripts\python.exe scripts/finetune_yolo_rail.py --data D:\datasets\rail\osdar23_yolo\data.yaml --out data/models/rail-detector --epochs 20 --imgsz 640
```
