# Rail Dataset & Fine-tune Plan

## Status
- Branch: tlas-rail-finetune
- Local dataset root (gitignored): D:\datasets\rail

## 3D point-cloud semantics (PTv3 fine-tune target)
| Dataset | Source | License | Access | Action |
|---|---|---|---|---|
| SemanticRail3D v2 | Zenodo 15641832 | CC-BY-4.0 | direct download | download to D:\datasets\rail\SemanticRail3D |
| WHU-Railway3D | WHU-USI3DV/WHU-Railway3D | CC-BY-NC-SA 4.0 (per awesome-railway-datasets/OpenConstruction) | request form | manual request required; not auto-downloaded |
| Rail3D | akharroubi/Rail3D | mixed per subset (HMLS CC-BY-NC 3.0; SNCF/INFRABEL restricted) | request form | manual request required |

Selected for immediate training: **SemanticRail3D v2** (open, downloadable). WHU-Railway3D/Rail3D queued pending access.

## 2D rail semantics/defects (detector+SAM2 target)
| Dataset | Source | License | Access | Action |
|---|---|---|---|---|
| RailSem19 | wilddash.cc/railsem19 | CC-BY-NC 4.0 for intensity images + custom RailSem19 license | registration/download portal | requires manual registration/login; record only |
| OSDaR23 (open sensor data for rail) | github.com/railway-sector/osdar23 | check license | open | evaluate for 2D object/seg labels |

Note: CC-BY-NC datasets/models produce **non-commercial** fine-tuned outputs; provenance must be recorded in model card/manifest.

## Training outputs (small artifacts committed; weights handled separately)
- data/models/ptv3-rail/ - rail 3D semantic model card/config/metrics (weights may be external)
- data/models/grounding-dino-rail/ - rail detector config/metrics
- data/models/sam2-rail/ - rail segmenter config/metrics
