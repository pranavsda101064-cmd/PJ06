# Model & Dataset License Ledger (ATLAS rail fine-tune)

This file records provenance/licensing for models/datasets used by ATLAS.
Do not commit dataset contents or large weights; record source URLs + licenses.

## Base models (present)
- data/models/depth-anything-v2-small - Depth Anything V2 Small. License: Apache-2.0 (verify card).
- data/models/grounding-dino-tiny - Grounding DINO tiny (HF snapshot). License: Apache-2.0 (verify card).
- data/models/sam2.1-hiera-tiny - SAM2.1 Hiera tiny. License: Apache-2.0 (verify card).
- data/models/map-anything-apache - MapAnything Apache checkpoint. License: Apache-2.0 (verify).
- data/models/ptv3-scannet - Point Transformer V3 ScanNet semantic checkpoint (Pointcept/PointTransformerV3-scannet-semseg-pt-v3m1-0-base). License: CC-BY-NC-4.0 (NON-COMMERCIAL).

## Datasets (planned, D:\datasets\rail, not committed)
- WHU-Railway3D - rail point-cloud semantic dataset. Verify license/terms before use; record URL+checksum.
- Rail3D - rail point-cloud dataset/ecosystem. Verify exact subset license.
- RailSem19 - rail scene semantic segmentation (2D). Verify license/terms.

## Derived fine-tuned models (outputs)
- data/models/ptv3-rail/ - PTv3 fine-tuned for rail 3D semantics (derived from CC-BY-NC base) => NON-COMMERCIAL unless base replaced.
- data/models/grounding-dino-rail/ - rail component/defect detector fine-tune.
- data/models/sam2-rail/ - rail mask fine-tune.

## Rules
- Keep raw datasets under D:\datasets\rail\ (gitignored).
- Store only small manifests/configs/metrics/model cards in git.
- Surface license/provenance/domain-shift in API/UI/manifest for every semantic output.
