# PROJECT ATLAS — Audit (Phase 0)

Date: 2026-03-13 (local)  
Repo: `D:\Hackthon\PJ06` (git repo, dirty worktree; see below)

## 1. Scope / method
Read-only inspection of source, config, docs, tests, runtime capabilities, and code paths. No datasets/models/environments were modified. No dependency installs or CUDA/driver changes performed.

Evidence captured:
- `python -m atlas doctor --json` -> `docs/_doctor_snapshot.json`
- `python -m pytest -q` -> 78 passed (2 deprecation warnings: FastAPI `on_event`)
- Git: `cad3036` head, modified/untracked files present (see Section 7)

## 2. Current architecture (actual)

**Backend (Python, FastAPI/SQLite/NumPy/Pillow/Open3D/pycolmap)**
- API: `atlas/api/app.py` (serves frontend, project/image/video upload, jobs, scene/point/mesh/mapanything/ptv3/mono endpoints, rail inspection endpoints).
- Jobs: `atlas/jobs/runner.py` (in-process background jobs, progress/logs).
- Storage/DB: `atlas/storage.py`, `atlas/db.py` (SQLite schema: projects/images/quality/camera_models/poses/reconstruction_runs/metrics/scene_versions/point_cloud_assets/mesh_assets/object observations/semantic masks/relationships/model_registry/jobs/logs/rail tables).
- Pipeline: `atlas/pipeline.py` (ingest->quality->video frames->SfM->dense->geometry/densify->optional mono depth->optional MapAnything->optional PTv3->manifest/scene version; perception job for detection/segmentation/fusion).
- Reconstruction: `atlas/reconstruction/*` (`colmap_cli.py` primary, `pycolmap_backend.py` fallback, `discovery.py`, `lightglue_backend.py`, `parsing.py`).
- Geometry: `atlas/geometry/*` (`pointcloud.py`, `plyio.py`, `scene.py`, `densify.py`, `mono_depth.py`, `mapanything.py`, `ptv3.py`).
- Perception: `atlas/perception/*` (`detector.py` GroundingDINO, `segmenter.py` SAM2, `fusion.py` projection/association).
- Railway: `atlas/rail/*` (inspection/domain/track/deliverables) + UI component.
- Config/capabilities: `atlas/config.py`, `atlas/capabilities.py`, `atlas/cli.py`.

**Frontend (React/TS/Vite/Three.js)**
- `frontend/src/App.tsx`, `components/Dashboard.tsx`, `ProjectView.tsx`, `Explorer.tsx`, `Viewer3D.tsx`, `Map2D.tsx`, `RailInspector.tsx`, `lib/api.ts`. Built assets in `frontend/dist/`.

**Scripts/docs/tests**
- `scripts/` includes run/setup/third-party/mapanything/ptv3 workers and many `dbg_*`/probe scripts in repo root.
- `docs/ATLAS_*.md` exist (product/architecture/pipeline/coords/schema/model registry/validation/plan etc.). Requested `docs/PROJECT_AUDIT.md` did not exist before this audit.
- Tests: `tests/` (78 passing).

## 3. Runtime / hardware (measured)

From `docs/_doctor_snapshot.json`:
- OS/platform: Windows, Python 3.13.14.
- COLMAP: `tools/colmap/bin/colmap.exe`, COLMAP 4.2.1 with CUDA (`cuda=true`, dense binary same), `gpu_enabled_in_atlas=false` (config flag; binary is CUDA-capable).
- ffmpeg/ffprobe: present.
- Torch: 2.6.0+cu124, CUDA available, GPU: NVIDIA GeForce RTX 3050 Ti Laptop GPU.
- Open3D 0.20.0, pycolmap 4.2.1, numpy 2.4.6, Pillow 12.3.0, OpenCV 5.1.0.
- LightGlue/kornia available. Detector/segmenter snapshots available. MapAnything/PTv3/mono-depth snapshots present but disabled by env flags (`allowed=false`).
- Third-party source clones under `third_party/` not present (only stack markers/logs); binaries/models are present elsewhere.

## 4. Model / component inventory (verified)

| Component | Status | Evidence | Licence note (as recorded) |
|---|---|---|---|
| COLMAP SfM+MVS | present/usable | doctor + `reconstruction/colmap_cli.py` | BSD-3-Clause |
| pycolmap | present | doctor | BSD-3-Clause |
| Open3D | present | doctor | MIT |
| ALIKED+LightGlue | available (optional) | doctor + `lightglue_backend.py` | Apache-2.0 |
| Depth Anything V2 Small | model present, disabled | doctor + `mono_depth.py` | Apache-2.0 (Small only) |
| MapAnything Apache | model+venv present, disabled | doctor + `mapanything_worker.py` | Apache-2.0 checkpoint (verify) |
| Grounding DINO tiny | snapshot present | doctor + `detector.py` | Apache-2.0 (verify checkpoint card) |
| SAM 2.1 hiera tiny | snapshot present | doctor + `segmenter.py` | Apache-2.0 (verify checkpoint card) |
| Point Transformer V3 (ScanNet) | weights+venv present, disabled/research-only | doctor + `ptv3_worker.py` | CC-BY-NC-4.0 (checkpoint) |
| 3D Gaussian Splatting | **NOT IMPLEMENTED** | no `*splat*/*gaussian*` code; no viewer/export/training | n/a |

## 5. What works / partial / broken

### Works (code-verified)
- Image/video ingestion, EXIF, quality scoring, duplicate detection.
- Real COLMAP sparse reconstruction, camera pose parsing, validity gating (min images/points/spread-ratio collapse check).
- Dense MVS attempt when CUDA COLMAP available; mesh Poisson when produced.
- Point cloud cleanup/downsample/outlier removal; binary point packing for frontend.
- Optional mono-depth/MapAnything/PTv3 layers with explicit status/manifest labeling (not merged into truth geometry).
- 2D detection/segmentation and 3D projection/fusion with support-point gate (`MIN_SUPPORT_POINTS=6`) and uncertainty labeling.
- Project/run persistence, manifest, scene endpoints, 3D viewer + 2D map + rail inspector UI.

### Partial
- Dense output quality depends on capture/CUDA/gates; dense can be rejected/skipped and falls back to densified sparse.
- Semantic 3D is generic/open-vocab + ScanNet PTv3 (domain shifted) — not railway-trained.
- Mesh exists only when Poisson output exists; no mesh QA/repair pipeline.
- “Camera geometry view” is present as frustums in main viewer, not a dedicated diagnostics-first mode.
- Export is limited (PLY/binaries/rail exports) — no full project bundle/compare/import.

### Broken / missing (spec gaps)
- Genuine 3D Gaussian Splatting pipeline (training, export, validation, viewer, metrics) missing.
- Railway-specific trained 3D semantics (WHU-Railway3D/Rail3D/RailSem19 mapping/eval) missing.
- No synchronised 5-mode product UX with object/camera selection across all modes and asset history.
- No project compare/duplicate/import/export-bundle workflow.
- Scene endpoint selects latest scene version, not latest *valid* run (risk: invalid run shown). Needs fix.
- Dirty worktree contains generated artifacts/logs/dbg scripts and tracked frontend dist changes; reorg/migration must be careful.

## 6. Root-cause analysis: “random/sparse/scattered pixels”

Evidence-based causes:
1. **Insufficient/weak capture** -> COLMAP registers few cameras / sparse points; pipeline marks invalid when collapsed/too small, but borderline sparse solves still render poorly.
2. **Dense MVS unavailable/rejected** -> fallback to `densified_sparse` (`atlas/geometry/densify.py`) which interpolates/imprints from sparse points. This is explicitly labeled, but visually can look like scattered/flattened points when sparse support is poor; it is not measured stereo depth.
3. **Collapse/degenerate geometry** -> near-zero spread/camera drift; gate exists (`MIN_SPREAD_RATIO`) but user-visible diagnostics are limited.
4. **Viewer presentation** -> point sprites sized by scene diagonal (`frontend/src/components/Viewer3D.tsx`); sparse/degenerate clouds appear as isolated pixels/blobs; no surface/appearance fallback.
5. **No 3DGS/mesh guarantee** -> without dense surface or Gaussian splat, sparse SfM output is inherently sparse.

Not observed: synthetic random point generation in pipeline; point clouds come from COLMAP/densify/optional layers.

## 7. Repo/worktree risks

`git status` shows modified tracked files (`atlas/*`, `frontend/*`, docs/log-like artifacts) and many untracked `dbg_*`, probe scripts, outputs (`ma_out.ply`, logs, reports). Do not delete user data/artifacts. Reorganisation requires migration manifest and reference updates.

## 8. Recommended repair plan (phased)

- P0: keep audit artifacts; no destructive cleanup.
- P1: fix scene selection to latest valid; improve diagnostics/quality gates; make dense/densify labels unambiguous; persist run failure reasons.
- P2: add real 3DGS module + training/export/metrics + viewer/API (adapter-based; capability-gated; no fake outputs).
- P3: strengthen semantic fusion (visibility/confidence/provenance) and rail-specific config; keep domain-shift labels explicit.
- P4: UI 5-mode explorer + synchronized 2D/3D selection + project history/export/compare.
- P5: end-to-end real railway validation and measured report.

## 9. Changes made in this phase
- Added `docs/PROJECT_AUDIT.md` and `docs/_doctor_snapshot.json` (evidence capture only).
