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

`matcher="lightglue"` swaps only the local features and tentative matches:
ALIKED keypoints plus LightGlue assignment are written into the same COLMAP
database, then `geometric_verifier` estimates the two-view geometry so the mapper
still receives inlier masks. An explicit LightGlue request fails if the optional
dependencies are absent; it never silently falls back to SIFT.

On repetitive, near-planar captures ALIKED+LightGlue can mark a run invalid by
registering only an initial pair while SIFT registers the whole capture. The stock
COLMAP ALIKED+LightGlue matcher can collapse on the same frames, so validate the
matcher on a representative clip before making it the default; the run stays
labelled `invalid` rather than being papered over.

### 2.5 Sparse SfM
`mapper` produces the model. ATLAS parses `cameras.bin`, `images.bin` and
`points3D.bin` directly, using COLMAP's documented convention:
`X_cam = R (X_world) + t`, camera centre `C = -R^T t`.

Mapping is not deterministic, so `mapping_attempts` (default 3, preset-dependent)
runs it repeatedly and keeps the widest, non-collapsed model. This is what makes
captures that register 2 cameras on one draw register the full set on another.

Validity gate: >= 3 registered cameras and >= 100 sparse points. A run below the
gate is stored, marked `is_valid = 0`, and cannot become the current scene version.

### 2.6 Dense MVS (optional, opportunistic)
`image_undistorter` -> `patch_match_stereo` -> `stereo_fusion` -> optional
`poisson_mesher`. PatchMatch needs a CUDA-enabled COLMAP build; ATLAS probes the
build banner and prefers a CUDA binary (`ATLAS_COLMAP_DENSE` or a wheel-adjacent
build) whenever one exists. If CUDA is absent:

- `run_dense = "auto"` (default): continue with sparse geometry and record
  `dense_status = "skipped"` plus the reason
- `run_dense = "on"`: fail the run, because the operator asked for dense

A successful fusion is gated at `dense_min_points` (default 2,000) and
`dense_status` is one of `ok`, `rejected`, `failed`, `skipped`. Rejected or failed
fusions keep the raw PLY and `dense_report.json` but never publish `dense_mvs`;
the scene falls back to labelled `densified_sparse` geometry.

### 2.7 Geometry
Points are cleaned (non-finite removal), voxel-downsampled at `diagonal / 700` and
filtered for outliers. Two artifacts are written: a binary PLY for the device and a
packed `points.bin` (interleaved float32 xyz + uint8 rgb, 15 bytes per point) for the
browser. The browser point budget is capped by `ATLAS_MAX_FRONTEND_POINTS`.

When no dense MVS cloud is published, the proven surface is densified: points are
interpolated between SfM samples and image planes are imprinted onto measured
surface. The label becomes `densified_sparse`; interpolated points are coloured
from the source images, never presented as stereo depth.

### 2.7b Monocular depth (optional hypothesis layer)
With `mono_depth="auto"` and `ATLAS_MONO_DEPTH=1`, Depth Anything V2 Small fills
only regions the proven cloud did not observe. Its prediction is fitted per view
to projected SfM points with a robust affine fit, written to a separate
`mono_depth.ply` / `mono_depth.bin`, and shown as a transparent, separately
toggleable layer. The manifest marks it `role="hypothesis"`, `georeferenced=false`,
`scale_status="relative, fitted to sfm"`. It is never merged into the main cloud,
never counted as dense points, and never feeds back into SfM.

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

| Preset | Max image size | Features | Dense | Mesh | Mapping attempts |
|---|---|---|---|---|---|
| `preview` | 1000 px | 4096 | off | no | 1 |
| `standard` | 1600 px | 8192 | auto | no | 3 |
| `high` | 2400 px | 16384 | on | yes | 4 |

Presets are starting points, not promises. `scripts/benchmark.py` on the actual
device decides whether a preset is affordable there.

## 4. Where it can fail, and what the operator sees

| Symptom | Stage | Message |
|---|---|---|
| "COLMAP produced no usable reconstruction" | sparse_sfm | views lack overlap or texture |
| "only N images registered" | sparse_sfm | below the validity gate |
| "matcher='lightglue' was requested but is unavailable" | match_features | install kornia/lightglue or choose `matcher="auto"` |
| "COLMAP binary was built without CUDA" | dense_stereo | sparse geometry is used instead |
| "stereo_fusion produced N points, below the gate" | dense_gate | `dense_status="rejected"`, labelled sparse fallback |
| "Depth Anything V2 Small is not installed at ..." | mono_depth | operator places a local snapshot; nothing is downloaded |
| "pycolmap has no dense pipeline" | geometry | use the COLMAP CLI for dense MVS |
| "ffprobe not found on PATH" | video | install ffmpeg or upload stills |
