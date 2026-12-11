# Fine-tune status

## Done (pushed to main)
- GitHub fixed: `main` synced/pushed (`pranavsda101064-cmd` only). Latest commits include max-recon preset/UI/Jetson runbook and SemanticRail3D/PTv3 LAZ+dtype fixes (`3d8991a`).
- SemanticRail3D v2 (CC-BY-4.0, Zenodo 15641832, MD5 verified) moved to `D:\datasets\rail\SemanticRail3D\SemanticRail3D_v2.zip`, extracted (nested train/val/test zips) to `D:\datasets\rail\SemanticRail3D\laz/{train,val,test}`.
- Manifest built: `D:\datasets\rail\manifests\semanticrail3d_manifest.json` (1455 train / 330 val, 7 classes inferred from `classification` field: `class_0..6`).
- PTv3 rail fine-tune ran on this laptop GPU (RTX 3050 Ti, CUDA) and saved checkpoint:
  - `D:\data\models\ptv3-rail\best.pt` (+ `history.json`, `model_card.json`)
  - run: 2 epochs, 256 train / 32 val, 2048 pts, base `ptv3-scannet` (CC-BY-NC-4.0) loaded (missing 0 / unexpected 0)
  - metrics: epoch2 `val_acc=0.9535`, `val_miou=0.2318` (small smoke-scale run; not max-quality)
  - sanity: checkpoint loads via `scripts/ptv3_worker.py` and forward-pass produces predictions on real val LAZ.

## Active / next
- Map `class_0..6` to official SemanticRail3D class names; rebuild manifest with real names.
- Run full/max-quality fine-tune on Jetson 8GB (more points/epochs/full split) and evaluate per-class IoU.
- Wire `D:\data\models\ptv3-rail\best.pt` into default PTv3 rail config/path for pipeline inference.

## Blocked / manual access
- WHU-Railway3D: request-gated. Rail3D: request/ownership constraints. RailSem19: registration required.
- 2D detector fine-tune needs a labeled rail defect/component dataset (YOLO format); OSDaR23 license/format still to confirm.
