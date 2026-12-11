# Fine-tune status

## Done (pushed to main)
- GitHub fixed: `main` and `atlas-rail-finetune` synced to origin; git user set to `pranavsda101064@gmail.com`.
- Chunked pushes completed (3DGS integration, dataset plan, SemanticRail3D/PTv3 harness, manifest/2D harness, cleanup, PTv3 worker rail-checkpoint support).

## Active
- Downloading `SemanticRail3D v2` (CC-BY-4.0, Zenodo 15641832, ~6.8GB) to `D:\datasetsail\SemanticRail3D\`.
- After download: verify MD5, extract, build manifest, run PTv3 fine-tune on RTX 3050 Ti (small batch/max_points).

## Blocked / manual access
- WHU-Railway3D: request-gated.
- Rail3D: request/ownership constraints.
- RailSem19: registration required (CC-BY-NC for intensity images; custom terms).

## 2D
- Detector fine-tune harness added (`scripts/finetune_yolo_rail.py`); needs a labeled rail dataset in YOLO format (OSDaR23 evaluation pending license/format check).
