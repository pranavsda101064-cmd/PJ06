# ATLAS - Model Registry

## 1. Rules

- Nothing is downloaded automatically. Not at import, not at first use, not in a
  background thread.
- Every model has an explicit licence note. Anything non-commercial, or carrying a
  field-of-use restriction, is excluded from this deployment rather than quietly
  included.
- A model that is absent is reported as absent. The pipeline continues without it.

The registry is seeded into the `model_registry` table and served at `/api/models`.

## 2. Registry

| Name | Role | Licence note | Status | Why |
|---|---|---|---|---|
| COLMAP | reconstruction | BSD-3-Clause | approved | reference SfM/MVS implementation; probed at runtime via `colmap help` |
| Open3D | geometry | MIT | optional | fast filtering; NumPy fallback exists |
| pycolmap | reconstruction | BSD-3-Clause | optional | in-process COLMAP; no dense MVS |
| MapAnything | reconstruction | Apache-2.0 (code); checkpoints differ: `-apache` is Apache-2.0, research is CC-BY-NC-4.0 | research-only | alternative feed-forward metric reconstruction; Apache checkpoint only, benchmarked against COLMAP before adoption |
| GroundingDINO tiny | detection | Apache-2.0 (verify the checkpoint card) | experimental | open-vocabulary boxes, small enough for the edge |
| SAM 2 (tiny/small) | segmentation | Apache-2.0 (verify the checkpoint card) | experimental | box-prompted masks; operator supplies the checkpoint path |
| Pointcept / PTv3 | point-cloud semantics | MIT | deferred | needs its own CUDA build (pointops, FlashAttention) and an on-device benchmark first |
| Depth Anything V2 Small | depth hint | Apache-2.0 (Small only; Base/Large/Giant are CC-BY-NC-4.0) | research-only | optional cue, never a metric source |
| hLoc (ALIKED + LightGlue) | matching | mixed, per-checkpoint | deferred | must be benchmarked on-device before adoption |
| MASt3R | matching | CC-BY-NC-SA-4.0 | **excluded** | non-commercial |
| VGGT | reconstruction | FAIR non-commercial + acceptable-use restriction (transportation) | **excluded** | field-of-use conflict for railway/transport work |
| VGGT-Omega | reconstruction | as above | **excluded** | as above |

Exclusions are decisions, not oversights. If a licence changes, revisit them.

## 2b. The official stack

The six official repositories - COLMAP, Open3D, MapAnything, Grounding DINO,
SAM 2, Pointcept - are documented, with their fixed acquisition order and
compatibility gates, in [ATLAS_OFFICIAL_STACK.md](ATLAS_OFFICIAL_STACK.md).
Clone them (source only) with:

```bash
bash scripts/setup_third_party.sh check    # preflight + status, read-only
bash scripts/setup_third_party.sh clone --only colmap
```


## 3. Installing perception (opt-in, requires your approval)

These commands are for the Jetson and are intentionally not automated. Run them
only after deciding the extra ~2 GB of disk and the RAM cost are acceptable:

```bash
# 1. Check wheels exist for your interpreter before installing anything:
python3 -c "import sys; print(sys.version)"
~/.atlas-venv/bin/python -m pip download --no-deps --dest /tmp/whl torch

# 2. Only if the download above produced an aarch64 wheel:
~/.atlas-venv/bin/python -m pip install torch transformers

# 3. Place checkpoints yourself (no automatic download anywhere in ATLAS):
export ATLAS_GROUNDINGDINO_MODEL=/path/to/grounding-dino-tiny
export ATLAS_SAM2_CHECKPOINT=/path/to/sam2.1_hiera_tiny.pt
```

Until both are present, the detection endpoint fails with an explicit message and
produces zero objects. That is the intended behaviour.

## 4. Memory expectation

GroundingDINO-tiny plus SAM 2 tiny, at 800-1000 px inputs, is the configuration
this project targets for 8 GB. Larger variants are not evaluated here and must not
be assumed to fit.
