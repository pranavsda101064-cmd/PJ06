# Rail fine-tune runbook

## Layout (D:, gitignored)
- `D:\datasets\rail\SemanticRail3D\SemanticRail3D_v2.zip` (downloading)
- extract to `D:\datasets\rail\SemanticRail3D\extracted\`
- manifests: `D:\datasets\rail\manifests\`

## Commands
```powershell
# verify download (after curl completes)
python scripts/rail_dataset_status.py

# extract
python scripts/prepare_semanticrail3d.py --zip D:\datasets\rail\SemanticRail3D\SemanticRail3D_v2.zip --out D:\datasets\rail\SemanticRail3D\extracted

# inspect schema
python scripts/prepare_semanticrail3d.py --inspect D:\datasets\rail\SemanticRail3D\extracted

# fine-tune PTv3 rail head (uses .venvs/ptv3 python)
.\.venvs\ptv3\Scripts\python.exe scripts/finetune_ptv3_rail.py --data-root D:\datasets\rail\SemanticRail3D\extracted --out data/models/ptv3-rail --epochs 5 --batch-size 1
```

## Constraints
- SemanticRail3D v2 is CC-BY-4.0 (Zenodo 15641832) - record citation in model card.
- WHU-Railway3D / Rail3D / RailSem19 require manual request/registration; do not auto-download.
- RTX 3050 Ti 4GB: use small batches, gradient accumulation, max_points cap.
