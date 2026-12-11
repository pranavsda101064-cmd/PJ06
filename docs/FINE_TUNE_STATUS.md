# Fine-tune status

## Done (pushed to main)
- GitHub fixed: `main` synced/pushed (`pranavsda101064-cmd` only). Latest commits include max-recon preset/UI/Jetson runbook and SemanticRail3D/PTv3 LAZ+dtype fixes (`8e33eea`+).
- SemanticRail3D v2 (CC-BY-4.0, Zenodo 15641832, MD5 verified) moved to `D:\datasets\rail\SemanticRail3D\SemanticRail3D_v2.zip`, extracted to `D:\datasets\rail\SemanticRail3D\laz/{train,val,test}`.
- Manifest built: `D:\datasets\rail\manifests\semanticrail3d_manifest.json` (1455 train / 330 val, 7 classes inferred from `classification`: `class_0..6`).

## Trained models (local, D:\data\models)
- `D:\data\models\ptv3-rail-full\best.pt` (BEST) — PTv3+head, 7 classes, base ScanNet PTv3 (CC-BY-NC-4.0) loaded (missing 0/unexpected 0). Full train split, 64 val, 4096 pts, 3 epochs, RTX 3050 Ti CUDA.
  - epoch1 val_acc 0.9554 mIoU 0.2823
  - epoch2 val_acc 0.9588 mIoU 0.3397 (best)
  - epoch3 val_acc 0.9561 mIoU 0.2921
  - sanity: loads via `scripts/ptv3_worker.py`; forward-pass on real val LAZ predicts multiple rail classes.
- `D:\data\models\ptv3-rail\best.pt` — earlier 2-epoch smoke (256 train/32 val/2048 pts, mIoU 0.2318).
- `D:\data\models\ptv3-rail-cpu-smoke` — CPU sanity only.

## Active / next
- Map `class_0..6` to official SemanticRail3D class names; rebuild manifest with real names.
- Run max-quality fine-tune on Jetson 8GB (more points/epochs, full val) and per-class IoU eval.
- Wire `D:\data\models\ptv3-rail-full\best.pt` into default PTv3 rail config/path for pipeline inference; add 3D defect-measure outputs.

## Blocked / manual access
- WHU-Railway3D / Rail3D / RailSem19: request/registration/license-gated.
- 2D detector fine-tune needs labeled rail defect/component dataset (YOLO format); OSDaR23 license/format still to confirm.
