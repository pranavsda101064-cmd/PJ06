# ATLAS - Model Registry

## 1. Rules

- Nothing is downloaded implicitly, with one exception: the public ALIKED/LightGlue
  weights are fetched once into the local torch cache on the first explicit
  `matcher="lightglue"` run. Depth Anything V2 and every other checkpoint stay
  operator-supplied, and nothing is fetched at import or in a background thread.
- Every model has an explicit licence note. Anything non-commercial, or carrying a
  field-of-use restriction, is excluded from this deployment rather than quietly
  included.
- A model that is absent is reported as absent. The pipeline continues without it.

The registry is seeded into the `model_registry` table and served at `/api/models`.

## 2. Registry

| Name | Role | Licence note | Status | Why |
|---|---|---|---|---|
| COLMAP (CPU) | reconstruction | BSD-3-Clause | approved | reference SfM; probed at runtime via `colmap help`; dense MVS unavailable without CUDA |
| COLMAP (CUDA build) | dense MVS | BSD-3-Clause | approved (operator supplied) | detected from its own `with CUDA` banner; preferred for PatchMatch stereo when present |
| pycolmap | reconstruction | BSD-3-Clause | optional | in-process COLMAP; no dense MVS |
| Open3D | geometry | MIT | optional | fast filtering; NumPy fallback exists |
| ALIKED + LightGlue | matching | Apache-2.0 | approved (optional install) | repeatable correspondences on low-texture captures; selected by `matcher="lightglue"` |
| MapAnything | geometry | Apache-2.0 (`-apache` checkpoint) | approved (optional) | feed-forward metric geometry shown as its own layer; runs in an isolated venv |
| GroundingDINO tiny | detection | Apache-2.0 (verify the checkpoint card) | experimental | open-vocabulary boxes, small enough for the edge |
| SAM 2 (tiny/small) | segmentation | Apache-2.0 (verify the checkpoint card) | experimental | box-prompted masks; operator supplies the checkpoint path |
| Pointcept / PTv3 | semantics | CC-BY-NC-4.0 (checkpoint) / MIT (code) | experimental (research-only) | semantic labels (ScanNet-20); disabled by default and never merged |
| Depth Anything V2 Small | depth hypothesis | Apache-2.0 (Small only; Base/Large/Giant are CC-BY-NC-4.0) | approved (optional install) | fills unobserved regions only; scale fitted to SfM, never georeferenced |
| hLoc | matching | Apache-2.0 repo, per-checkpoint licences differ | deferred | not used; ATLAS calls ALIKED+LightGlue directly to keep the edge footprint small |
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

## 3. Dense stereo, matching, and depth

### 3.1 CUDA COLMAP for dense MVS

Atlas runs sparse SfM with any COLMAP build. `patch_match_stereo` needs CUDA.
Point `ATLAS_COLMAP_DENSE` at a CUDA build, or drop `colmap.exe` next to the
Python interpreter. `python -m atlas doctor` prints the detected binary and its
CUDA state. The fused cloud is gated at `dense_min_points` (default 2,000); below
that the run keeps labelled `densified_sparse` geometry and records
`dense_status: "rejected"`.

### 3.2 ALIKED + LightGlue

```bash
python -m pip install torch kornia      # or: pip install lightglue
```

Then request it per run: `matcher="lightglue"` (API override or run config). It is
not the default because it adds ~2 GB of runtime and must be benchmarked on the
device. If it is requested but absent, the run fails with an explicit reason -
there is no silent fallback to SIFT. Keypoints are written in the original image
coordinate system and COLMAP's `geometric_verifier` produces the inlier masks the
mapper consumes.

The first run downloads the public ALIKED/LightGlue checkpoints into the local
torch cache, so a cold machine needs network access; later runs are offline.
Benchmark on the actual capture: on repetitive or near-planar synthetic views
ALIKED+LightGlue can register far fewer cameras than SIFT even though two-view
inlier counts look high. COLMAP's own ALIKED+LightGlue matcher shows the same
collapse on such data, so this is a capture limitation rather than a fallback in
the adapter. On a 33-image indoor room clip the same adapter registered 25 cameras,
so validate per capture rather than treating the synthetic collapse as universal.

### 3.3 Depth Anything V2 Small (hypothesis only)

Place a transformers-format snapshot at `ATLAS_DEPTH_MODEL`
(default `<data>/models/depth-anything-v2-small`) and set
`ATLAS_MONO_DEPTH=1` plus `mono_depth="auto"` in the run. ATLAS never downloads
weights (`local_files_only=True`) and reports an absent checkpoint as absent.

The prediction is fitted per view to projected SfM points with a robust affine
fit. Only pixels farther than a fraction of the scene diagonal from any proven
point are emitted. The output is written to a separate `scene/mono_depth.ply` /
`mono_depth.bin`, the viewer shows it as a transparent, separately-toggleable
layer, and the manifest records:

```json
"mono_depth": {
  "role": "hypothesis",
  "scale_status": "relative, fitted to sfm",
  "georeferenced": false,
  "status": "ok"
}
```

It is never merged into the point cloud, never used for geometric metrics, and
never feeds back into SfM.

## 4. Installing perception (opt-in, requires your approval)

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
