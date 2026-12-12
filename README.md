# PROJECT ATLAS

**Photograph- and video-driven spatial intelligence built for edge GPUs (NVIDIA Jetson Orin Nano 8 GB & desktop CUDA) — with honest geometry guarantees.**

Upload overlapping photographs or a walkaround video of an environment or rail asset. ATLAS runs COLMAP Structure-from-Motion, CUDA PatchMatch Dense MVS, Poisson surface reconstruction, and 3D Gaussian Splatting, then pairs them with MapAnything, Depth Anything V2, Point Transformer V3 (PTv3), and Grounding DINO + SAM 2 3D object fusion in a synchronized **3D Spatial View** and **Top-Down 2D Map**.

---

## Live Showcase — Locomotive Walkaround (`high` preset)

Captured from `Locomotive Walkaround` (`60` walkaround video frames, `exhaustive` matcher):

| Metric | Verified Result |
|---|---|
| **Registered Cameras** | `60 / 60` (`0.417 px` mean reprojection error) |
| **Sparse / Dense Geometry** | `10,506` sparse -> `565,095` fused MVS -> **`441,769`** filtered points + Poisson mesh |
| **3D Gaussian Splatting** | **`441,769`** primitives (`SH-DC RGB`, `PSNR: 11.5286`) |
| **MapAnything Prediction** | **`342,068`** predicted points (`0.30%` camera-span fit residual) |
| **PTv3 Semantics** | **`200,000`** points labelled (`SemanticRail3D`, 7-class) |
| **3D Object Detection** | **`12`** 3D objects (`locomotive`, `cone`, `rail`, `wheel`, `bogie`) |

| Reconstruction Mode | Preview (3D Spatial View + Top-Down 2D Map) |
|---|---|
| **Point Cloud** (`Reconstructed points`) | ![Point Cloud](docs/screenshots/locomotive_walkaround/01_point_cloud.png) |
| **Surface Mesh** (`Mesh surface`) | ![Mesh Surface](docs/screenshots/locomotive_walkaround/02_mesh.png) |
| **Camera Geometry** (`60` frustums) | ![Camera Geometry](docs/screenshots/locomotive_walkaround/03_camera_geometry.png) |
| **Semantic 3D** (`PTv3` + `3D Objects`) | ![Semantic 3D](docs/screenshots/locomotive_walkaround/04_semantic_3d.png) |
| **3D Gaussian Splatting** (`441,769` splats) | ![Gaussian Splatting](docs/screenshots/locomotive_walkaround/05_gaussian_splatting.png) |
| **MapAnything Prediction** (standalone) | ![MapAnything Prediction](docs/screenshots/locomotive_walkaround/06_mapanything_prediction.png) |
| **Combined Layers** (points + mesh + cameras + objects + MapAnything) | ![Combined Layers](docs/screenshots/locomotive_walkaround/07_combined_layers.png) |

See the full gallery in [docs/screenshots/locomotive_walkaround/README.md](docs/screenshots/locomotive_walkaround/README.md).

---

## Live Showcase — House Playroom (`high` preset)

Captured from `House Playroom` (`50` indoor photographs, `exhaustive` matcher):

| Metric | Verified Result |
|---|---|
| **Registered Cameras** | `45 / 50` (`0.471 px` mean reprojection error) |
| **Sparse / Dense Geometry** | `3,925` sparse -> `784,027` fused MVS -> **`611,464`** filtered points + Poisson mesh |
| **3D Gaussian Splatting** | **`500,000`** primitives (`SH-DC RGB`, `PSNR: 14.4972`) |
| **MapAnything Prediction** | **`320,132`** predicted points (`0.63%` camera-span fit residual) |
| **Depth Anything V2 Fill** | **`98,054`** unseen-region fill points (`5` fitted views) |
| **PTv3 Semantics** | **`200,000`** points labelled (`SemanticRail3D`, 7-class) |
| **3D Object Detection** | **`50`** 3D objects (`shelf`, `toy`, `tv`, `table`, `couch`, `chair`, `lamp`) |

| Reconstruction Mode | Preview (3D Spatial View + Top-Down 2D Map) |
|---|---|
| **Point Cloud** (`Reconstructed points`) | ![Point Cloud](docs/screenshots/house_playroom/01_point_cloud.png) |
| **Surface Mesh** (`Mesh surface`) | ![Mesh Surface](docs/screenshots/house_playroom/02_mesh.png) |
| **Camera Geometry** (`45` frustums) | ![Camera Geometry](docs/screenshots/house_playroom/03_camera_geometry.png) |
| **Semantic 3D** (`PTv3` + `50` `3D Objects`) | ![Semantic 3D](docs/screenshots/house_playroom/04_semantic_3d.png) |
| **3D Gaussian Splatting** (`500,000` splats) | ![Gaussian Splatting](docs/screenshots/house_playroom/05_gaussian_splatting.png) |
| **MapAnything Prediction** (standalone) | ![MapAnything Prediction](docs/screenshots/house_playroom/06_mapanything_prediction.png) |
| **Combined Layers** (all 6 overlays) | ![Combined Layers](docs/screenshots/house_playroom/07_combined_layers.png) |

See the full gallery in [docs/screenshots/house_playroom/README.md](docs/screenshots/house_playroom/README.md).

---

## Core Principles

- **Edge only.** No cloud calls, no live camera streams, no external telemetry sensors.
- **Real geometry only.** Every valid scene version traces directly to a verified COLMAP model on disk.
- **Relative scale honesty.** Reconstruction outputs stay in `reconstruction_units` unless metric calibration exists; unverified predictions (Mono-depth, MapAnything, PTv3) are isolated in separate layers and never merged into measured COLMAP geometry.
- **Fail fast & legible failures.** Invalid sparse solves (`< 3` cameras, `< 100` sparse points, or collapsed parallax) skip Dense MVS and downstream GPU layers immediately with actionable diagnostics.

---

## Pipeline Architecture

```text
Photos / Video (ffmpeg)
   └──► Quality & Duplicate Check
           └──► COLMAP SfM (Exhaustive / Sequential / ALIKED+LightGlue)
                   └──► Validity Gate (>= 3 cams, >= 100 sparse pts, spread >= 0.01)
                           ├──► COLMAP CUDA Dense MVS + Poisson Mesh
                           ├──► 3D Gaussian Splatting (gsplat CUDA / torch fallback)
                           ├──► MapAnything Metric Layer + Depth Anything V2 Fill
                           ├──► Point Transformer V3 (SemanticRail3D / ScanNet)
                           └──► Grounding DINO + SAM 2 -> 3D Object Fusion
```

---

## Quick Start

### Windows (PowerShell, local CUDA + models)

```powershell
.\scripts\run_atlas.ps1
# Opens http://127.0.0.1:8000/
```

### Linux / Jetson

```bash
python -m pip install -r requirements-edge.txt
python -m atlas doctor           # probes CUDA, COLMAP, LightGlue, Mono-depth, PTv3, 3DGS
python -m atlas serve            # http://127.0.0.1:8000/
```

Requires `colmap` on `PATH` (or `ATLAS_COLMAP`) and `ffmpeg`/`ffprobe` for video uploads.

### Optional Edge Models

| Capability | Setup / Env | Notes |
|---|---|---|
| **Dense MVS + Poisson Mesh** | CUDA COLMAP at `ATLAS_COLMAP_DENSE` or `tools/colmap` | `run_dense="auto"` (`high` / `max` presets) |
| **3D Gaussian Splatting** | `ATLAS_3DGS=1` + `gsplat` CUDA | Trains SH-DC `.ply` appearance layer |
| **MapAnything** | `ATLAS_MAPANYTHING=1` + `.venvs/mapanything` | Independent metric prediction layer |
| **Depth Anything V2** | `ATLAS_MONO_DEPTH=1` + local snapshot | Fills unseen regions only |
| **PTv3 Semantics** | `ATLAS_PTV3=1` + `.venvs/ptv3` (`ptv3-rail-full` / ScanNet) | Advisory 3D point labels |
| **ALIKED + LightGlue** | `pip install torch kornia` | `matcher="lightglue"` |

---

## Railway Rolling-Stock Inspection

ATLAS doubles as a rolling-stock inspection workflow: train/wagon captures produce component inventories, defect records, alerts, and JSON/CSV/Markdown inspection deliverables aligned with the MVIS-style taxonomy (L2M Rail / DFCCIL / IISc), explicitly stating relative-scale bounds and inspection coverage gaps.

See [docs/ATLAS_RAILWAY_INSPECTION.md](docs/ATLAS_RAILWAY_INSPECTION.md).

---

## Official Third-Party Stack

Six public repositories, acquired into `third_party/` via `scripts/setup_third_party.sh`:

1. [COLMAP](https://github.com/colmap/colmap) — core SfM / Dense MVS / Poisson meshing
2. [Open3D](https://github.com/isl-org/Open3D) — geometry processing (optional)
3. [MapAnything](https://github.com/facebookresearch/map-anything) — dense metric prediction layer
4. [Grounding DINO](https://github.com/IDEA-Research/GroundingDINO) — open-set 2D detection
5. [SAM 2](https://github.com/facebookresearch/sam2) — instance segmentation masks
6. [Pointcept](https://github.com/Pointcept/Pointcept) — Point Transformer V3 (`PTv3`) 3D semantics

---

## Repository Layout

```text
PJ06/
├── atlas/                      # Python backend: API, pipeline, vision, reconstruction, geometry, perception, rail
├── frontend/                   # React + TypeScript + Three.js Spatial Explorer (+ built frontend/dist)
├── scripts/                    # Launchers, Jetson setup, isolated workers, PTv3/YOLO fine-tuning
├── docs/                       # Specifications, architecture, schemas, validation plans, and screenshots
├── examples/synthetic_wagon/   # Synthetic wagon orbit renderer and sample crops/views
├── dev/diagnostics/            # Historical diagnostic scripts and run logs/artifacts
├── tests/                      # Unit test suite
├── pyproject.toml
├── requirements-edge.txt
└── requirements-optional.txt
```

---

## Documentation

| Document | Contents |
|---|---|
| [Product Spec](docs/ATLAS_PRODUCT_SPEC.md) | Scope, non-goals, honesty rules |
| [Architecture](docs/ATLAS_ARCHITECTURE.md) | Process model, modules, failure behaviour |
| [Pipeline](docs/ATLAS_RECONSTRUCTION_PIPELINE.md) | Stages, presets, degradation |
| [Model Registry](docs/ATLAS_MODEL_REGISTRY.md) | Licences, status, exclusions |
| [Official Stack](docs/ATLAS_OFFICIAL_STACK.md) | Six repositories, acquisition order, gates |
| [Data Schema](docs/ATLAS_DATA_SCHEMA.md) | Files, SQLite tables, binary layout |
| [Coordinate Systems](docs/ATLAS_COORDINATE_SYSTEMS.md) | Camera, COLMAP, Three.js, and 2D map transforms |
| [Validation Plan](docs/ATLAS_VALIDATION_PLAN.md) | Verified checks and known limits |
| [Compatibility Report](docs/ATLAS_COMPATIBILITY_REPORT.md) | ARM64 / Jetson dependency notes |
| [Execution Plan](docs/ATLAS_EXECUTION_PLAN.md) | Phases and approval gates |
| [Setup Guide](docs/ATLAS_SETUP_GUIDE.md) | Laptop and Jetson commands |
| [Development Log](docs/ATLAS_DEVELOPMENT_LOG.md) | Decisions, bugs, and measurements |
