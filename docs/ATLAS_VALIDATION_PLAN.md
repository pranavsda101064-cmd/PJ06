# ATLAS - Validation Plan and Current Results

## 1. Principles

- No result is claimed unless it was produced by a run on a named machine.
- Fixtures validate the *plumbing*; they are never presented as reconstruction
  quality on real photographs.
- Anything not yet executed is listed as **unverified**, with the exact command
  that will verify it.

## 2. Verified so far (laptop: Windows 11, Python 3.13.14, pycolmap 4.2.1)

### 2.1 Unit tests - 19 passed

| Area | What is asserted |
|---|---|
| COLMAP parsing | binary model round-trip; camera centre equals `-R^T t`; quaternion identity and orthonormality |
| Projection | the pinhole equation holds for three known 3D points, including depth |
| Camera models | SIMPLE_PINHOLE derives fx = fy and the shared principal point |
| PLY | binary round-trip preserves points, colours and normals |
| Voxel filtering | output shrinks monotonically as the voxel grows |
| Browser packing | exactly 15 bytes per point; float32 xyz and uint8 rgb decode back to the input |
| Up axis | identity rotations yield `(0, -1, 0)` |
| Quality | a blurred copy scores far below the sharp original and is flagged; a black image is flagged for exposure; a duplicate is grouped; fewer than 8 images raises a warning |
| Ingest | unsupported extensions rejected; the same bytes do not create a second asset; dimensions parsed |
| Fusion | unsupported detections stay 2D; different classes never merge; relationships are pairwise only |

### 2.2 End-to-end reconstruction (synthetic multi-view scene)

A textured plane rendered through real perspective homographies from 10 positions -
genuine parallax, genuine SIFT features, known ground truth.

| Metric | Value |
|---|---|
| Images | 10 at 800x600 |
| Preset | `preview` |
| Registered cameras | **10 / 10** |
| Sparse points | 2409 |
| Points after cleaning | 1886 |
| Mean reprojection error | **0.347 px** |
| Duration | ~10.7 s |

Geometry verification (similarity-invariant facts, since the gauge is arbitrary):

| Check | Truth | Measured |
|---|---|---|
| Point cloud planarity | all points on one plane | third singular value 0.0075 vs 1.0 for the in-plane axes |
| Camera height ratios | 1.043 and 1.086 | **1.041 and 1.087** |
| Camera ring | perfect circle | radius spread 0.22% |
| All cameras on one side of the plane | yes | yes |

### 2.3 Video path (real mp4 through the HTTP API)

| Metric | Value |
|---|---|
| Upload | 8.7 MB, 15 s, 1280x960, h264 |
| Frames extracted | 20 |
| Frames kept after sharpness/duplicate filtering | 20 (10 flagged as near-duplicates at the quality stage, correctly) |
| Registered cameras | 20 / 20 |
| Scene points | 5758 |
| Mean reprojection error | 0.408 px |

### 2.4 Failure behaviour

- A deliberately blank render produced *"COLMAP produced no usable reconstruction -
  the views likely lack overlap or texture"* and **no** scene version. The system
  refused to invent geometry.
- A missing COLMAP binary is reported as `executable not found` rather than assumed.

## 3. Unverified until the Jetson runs it

| Item | Status | How it will be verified |
|---|---|---|
| COLMAP on aarch64 (apt binding, CUDA or not) | **not run** | `scripts/audit_jetson.sh` section 06/11 |
| Dense MVS availability | **not run** | `colmap patch_match_stereo -h` plus a small dense attempt |
| pycolmap / Open3D / torch aarch64 wheels | **not run** | audit section 10 (PyPI wheel probe per tag) |
| Peak RSS and wall time at 15 W | **not run** | `scripts/benchmark.py` on the device |
| Real photographs of a real environment | **not run** | first capture through the UI |
| Perception models | **not installed** | opt-in install, then a detection job |

## 4. Acceptance criteria for the first device run

1. `python -m atlas doctor` reports the true state of COLMAP, ffmpeg and optional modules.
2. A reconstruction of 15-40 real photographs completes within the chosen preset
   without the kernel OOM killer firing (check `dmesg | tail`).
3. The explorer renders the cloud with camera frustums at a usable frame rate.
4. Peak RSS during reconstruction is recorded and stays below ~6 GB; 8 GB of swap
   should not be touched during normal work.
5. Any stage that cannot run says so, with a reason, in the run log.
