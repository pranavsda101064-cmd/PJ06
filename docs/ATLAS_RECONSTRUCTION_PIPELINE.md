# ATLAS - Reconstruction Pipeline

## 1. Stage order

    ingest -> quality -> prepare -> features -> match -> sparse SfM
           -> [dense MVS] -> geometry -> scene version -> [perception -> fusion]

Each stage writes progress events and log rows. A run row exists before the first
stage, so an interrupted run is still auditable.

## 2. Stage detail

### 2.1 Ingest
Originals are copied into `projects/<id>/images` under a content-derived name and
never rewritten afterwards. Duplicates are detected by SHA-256 and linked to the
original rather than stored twice. EXIF (make, model, focal length, capture time)
is read defensively: a malformed EXIF block degrades to null fields, it does not
fail the upload.

### 2.2 Quality
Cheap NumPy measures that predict SfM survivability:

| Measure | Meaning | Warn threshold |
|---|---|---|
| Laplacian variance | focus | < 60 |
| clipped fraction | exposure | > 0.28 |
| mean gradient magnitude | texture available for matching | < 3.0 |
| 64-bit dHash, Hamming <= 6 | near-duplicate views | grouped |

The collection verdict is `likely_ok` or `at_risk`. Fewer than 8 images always
raises a warning, because COLMAP typically needs 15-40 overlapping views.

### 2.3 Prepare
Images are staged into the run directory using hard links where the filesystem
supports them, so a run costs no extra disk. A cancelled or failed run can be
removed without touching originals.

### 2.4 Features and matching
COLMAP `feature_extractor` with a single shared camera where the config says so,
then `exhaustive_matcher` up to `exhaustive_limit` images (default 80) and
`sequential_matcher` above that, since exhaustive pairing grows quadratically.

### 2.5 Sparse SfM
`mapper` produces the model. ATLAS parses `cameras.bin`, `images.bin` and
`points3D.bin` directly, using COLMAP's documented convention:
`X_cam = R (X_world) + t`, camera centre `C = -R^T t`.

Validity gate: >= 3 registered cameras and >= 100 sparse points. A run below the
gate is stored, marked `is_valid = 0`, and cannot become the current scene version.

### 2.6 Dense MVS (optional, opportunistic)
`image_undistorter` -> `patch_match_stereo` -> `stereo_fusion` -> optional
`poisson_mesher`. PatchMatch needs a CUDA-enabled COLMAP build. ATLAS checks the
build banner and, if CUDA is absent:

- `run_dense = "auto"` (default): continue with sparse geometry and record
  `dense_status = "skipped"` plus the reason
- `run_dense = "on"`: fail the run, because the operator asked for dense

### 2.7 Geometry
Points are cleaned (non-finite removal), voxel-downsampled at `diagonal / 700` and
filtered for outliers. Two artifacts are written: a binary PLY for the device and a
packed `points.bin` (interleaved float32 xyz + uint8 rgb, 15 bytes per point) for the
browser. The browser point budget is capped by `ATLAS_MAX_FRONTEND_POINTS`.

### 2.8 Scene version
A manifest is written and a `scene_versions` row is created. Publishing a new valid
version supersedes the previous one; invalid runs never supersede anything.

### 2.9 Perception and fusion (optional)
GroundingDINO gives open-vocabulary boxes; SAM 2 gives masks. A detection becomes a
3D observation only if enough reconstructed points project inside its box
(`MIN_SUPPORT_POINTS = 6`). Observations from different views are merged into one
object when the label matches and the centroids agree to within a scene-relative
threshold. Identity confidence reflects how many distinct viewpoints support the
object; it is not a probability that the object is a building.

## 3. Presets

| Preset | Max image size | Features | Dense | Mesh |
|---|---|---|---|---|
| `preview` | 1000 px | 4096 | off | no |
| `standard` | 1600 px | 8192 | auto | no |
| `high` | 2400 px | 16384 | on | yes |

Presets are starting points, not promises. `scripts/benchmark.py` on the actual
device decides whether a preset is affordable there.

## 4. Where it can fail, and what the operator sees

| Symptom | Stage | Message |
|---|---|---|
| "COLMAP produced no usable reconstruction" | sparse_sfm | views lack overlap or texture |
| "only N images registered" | sparse_sfm | below the validity gate |
| "pycolmap has no dense pipeline" | geometry | use the COLMAP CLI for dense MVS |
| "ffprobe not found on PATH" | video | install ffmpeg or upload stills |
