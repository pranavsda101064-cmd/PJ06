# ATLAS - Development Log

Machine: Windows 11 laptop, Python 3.13.14, Node 25.9.0, pycolmap 4.2.1, ffmpeg 8.1,
no COLMAP binary, no Open3D. Remote RTX 3050 Ti present but never used for SfM in
these runs - all reconstruction was CPU.

## Session 1 - Foundations and first real reconstruction

### 1.1 Read-only Jetson audit

Wrote `scripts/audit_jetson.sh` - 162 lines, no sudo, writes only into
`~/atlas_audit`. It inventories OS/L4T, CPU, memory, disk, power and thermal state,
GPU and CUDA (probing `nvcc` and `cuda_runtime.h` rather than assuming), TensorRT and
DeepStream, Python environments, importable packages, aarch64 wheel availability
per interpreter tag, apt candidates and network reachability.

Verified with `bash -n`: syntax OK. **Not yet executed on the device.**

### 1.2 Backend

- `atlas/db.py` - 21 tables, stdlib sqlite3, WAL.
- `atlas/config.py` - one data root, env overrides, GPU disabled by default.
- `atlas/capabilities.py` - probes what is installed; originates the honesty the UI
  shows in its status pills.
- `atlas/vision/` - ingest with SHA-256 dedupe, quality metrics, video decoding.
- `atlas/reconstruction/` - COLMAP CLI adapter, pycolmap adapter, and a
  hand-written binary model parser.
- `atlas/geometry/` - PLY IO, filtering with NumPy fallbacks, browser packing.
- `atlas/perception/` - detection and segmentation adapters that refuse to work
  without a local model, plus geometric fusion.
- `atlas/pipeline.py` - the stages and the validity gate.
- `atlas/api/app.py` - REST surface plus static frontend hosting.

### 1.3 Frontend

React + TypeScript + Three.js, built to static assets. Dashboard, capture and
reconstruction page with live job progress, and an explorer with a synchronised
3D view and top-down 2D map. Bundle: 671 kB (181 kB gzip).

## Bugs found during validation, and the fixes

Each of these was caught by running the thing, not by reading it.

| # | Symptom | Root cause | Fix |
|---|---|---|---|
| 1 | SfM found 0-12 SIFT features | the fixture renderer composed only the pixel-to-world homography and ignored the world-to-texture mapping, so it produced near-black images | compose pixel-to-world with world-to-texture; features went from ~6 to thousands |
| 2 | Video job crashed with `JobContext.log() missing 1 required positional argument` | the job context takes a stage parameter; the new call sites did not pass one | all call sites now pass an explicit stage; cancel checks take a stage too |
| 3 | Explorer reported *"20 images failed to register"* while showing 20 registered cameras | the manifest compared uploaded names against COLMAP's staged names, which always differ | compare in the staged namespace, then map back to uploaded names |
| 4 | pycolmap stage raised signature errors | pycolmap 4.x moved to rigs/frames and renamed its option classes | adapter now probes attributes and filters kwargs against the real signature; verified against 4.2.1 |
| 5 | ffprobe failed once on a freshly written upload | transient file lock immediately after write | second attempt with a 1 s pause, and the error now reports exit code and diagnostic output |

## Numbers from this session

| Run | Result |
|---|---|
| Unit tests | 19 passed |
| Synthetic e2e (10 views, preview) | 10/10 registered, 2409 sparse points, 0.347 px, ~10.7 s |
| Video e2e (8.7 MB mp4) | 20 frames, 20/20 registered, 5758 points, 0.408 px |
| Geometry equivalence check | camera height ratios 1.041 / 1.087 vs truth 1.043 / 1.086 |
| Benchmark, 300k points (laptop) | voxel 0.56 s, outlier removal 0.65 s, browser pack 0.005 s |

## Railway inspection layer

| # | Problem | Cause | Fix |
|---|---|---|---|
| 1 | substring matching put "wheel" inside "wheelbarrow" | alias matching was plain `in` | word-token matching with plural folding only; no prefix or substring rules, because a false match writes a false component into an inspection record |
| 2 | every component came back `not_covered` | camera-image ids and detection-image ids were compared in different namespaces | group vehicles by the run's registered image ids and treat "no zone evidence" as "no capture" |
| 3 | undercarriage claimed as covered by lower-camera evidence | one coverage rule for all zones | undercarriage needs a detection that names it (line-scan in MVIS); otherwise the record reports a gap |
| 4 | declared wagon label attached to zero images | a declared vehicle defaulted to an empty image list | a declared label covers the whole capture unless the operator lists image ids |
| 5 | observation query used columns the schema never had | I wrote the query from memory | read `atlas/db.py` and matched `object_observations` exactly |
| 6 | `ORDER BY completed_at` failed | no such column | `COALESCE(finished_at, created_at)` |

Numbers from the rail end-to-end run (laptop, preview preset):

| Step | Result |
|---|---|
| Synthetic trackside pass | 14 templates, 14/14 registered, 678 scene points, 0.127 px |
| Record assembly | 1 vehicle, 5/10 components observed, 3 defects (2 critical), 3 alerts |
| Coverage | undercarriage reported as an explicit gap, not inferred |
| Exports | report.md, wagon register CSV, defect CSV and JSON all served |
| Tests | 53 passed |

## Open questions for the device

1. Does the distro COLMAP have CUDA? If not, dense MVS is unavailable and every
   scene stays sparse until a CUDA build is provided (a decision for you, not an
   automatic action).
2. Do aarch64 wheels exist for pycolmap and Open3D on the device's Python? If not,
   the NumPy path and the COLMAP CLI carry everything.
3. What is the real peak RSS at 15 W for 30-40 photographs at the `standard` preset?
## Session 2 - Official third-party stack readiness

Made the repository ready for the six official repositories of the ATLAS core
stack, without installing any of them:

- `atlas/third_party.py` - the manifest (COLMAP, Open3D, MapAnything,
  Grounding DINO, SAM 2, Pointcept) in fixed download order, with a read-only
  status probe: clone state, importable module, binary on PATH, checkpoint env
  var. It never downloads, clones or imports a third-party model.
- `scripts/setup_third_party.sh` - preflight (JetPack/L4T, nvcc, torch, RAM,
  disk, git, network) plus `clone` mode with `--only <key>` and `--depth`.
  Source only: no pip, no checkpoints, no system changes. Verified with
  `bash -n` and executed in `check` mode on the laptop.
- `atlas/capabilities.py` / `python -m atlas doctor` now report the stack as
  `ready` / `cloned, incomplete` / `not cloned` with the concrete missing step.
- Model registry: added MapAnything and Pointcept, and changed seeding to
  insert rows that are missing by name, so an existing database gains them at
  the next startup instead of staying frozen at first run.
- Docs: `docs/ATLAS_OFFICIAL_STACK.md` (order, gates, checkpoint env vars,
  licence reminders), registry, setup guide, requirements and README updated.

Licence checks done from the upstream LICENSE files, not from memory: Pointcept
is MIT; MapAnything code is Apache-2.0 with two checkpoints - `facebook/
map-anything-apache` (Apache-2.0, the one for commercial work) and `facebook/
map-anything` (CC-BY-NC-4.0). MASt3R, VGGT and VGGT-Omega stay excluded.

| Check | Result |
|---|---|
| `python -m pytest` | 58 passed |
| `npx tsc -b` (frontend) | clean |
| `python -m atlas doctor` | reports all six entries as not cloned, with the exact clone command |
| `_seed_registry()` twice | 11 rows, no duplicates |
| On the Jetson | not yet run: `bash scripts/setup_third_party.sh check` is the device gate |
