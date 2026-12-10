# PROJECT ATLAS

Photograph-driven spatial intelligence, built to run on an NVIDIA Jetson Orin Nano
(8 GB) - and honestly to report what that hardware can and cannot do.

Upload overlapping photographs or a video of one environment. ATLAS reconstructs
verified camera poses and a real point cloud with COLMAP, filters the geometry, and
opens it in a synchronised 3D view and top-down 2D map.

## Principles

- **Edge only.** No cloud calls, no live cameras, no external sensors.
- **Real geometry only.** Every scene version traces to a COLMAP model on disk.
- **Relative scale only.** Nothing is labelled in metres, because nothing is metric.
- **Failure is legible.** A stage that cannot run says so, with a reason.

## Quick start

```bash
python -m pip install -r requirements-edge.txt
python -m atlas serve            # http://127.0.0.1:8000/
```

Needs COLMAP for reconstruction (`sudo apt-get install colmap`), and ffmpeg for
video input. Both are probed at runtime, never assumed.

### Optional edge upgrades (operator-installed)

| Capability | Install | Enable |
|---|---|---|
| Dense MVS | CUDA COLMAP build at `ATLAS_COLMAP_DENSE` or beside the interpreter | `run_dense="auto"` (default) |
| Repeatable matching | `pip install torch kornia` (or `lightglue`) | `matcher="lightglue"` |
| Mono-depth hypothesis | `pip install torch transformers` + local Depth Anything V2 Small snapshot | `ATLAS_MONO_DEPTH=1`, `mono_depth="auto"` |

The CUDA COLMAP binary and the Depth Anything snapshot are supplied by the
operator. The only network fetch is the public ALIKED/LightGlue checkpoint, which
is pulled once into the local torch cache the first time `matcher="lightglue"`
actually runs; later runs are offline.

`python -m atlas doctor` prints the detected CUDA state, dense binary,
ALIKED+LightGlue readiness and depth checkpoint path. Any missing piece is
reported as absent and the pipeline continues with labelled sparse geometry.

## Railway inspection

The same capture pipeline doubles as a rolling-stock examination record: uploaded
images of a train side become a wagon record with a component inventory, defects,
alerts and downloadable reports. It follows the MVIS-style taxonomy published by
L2M Rail with DFCCIL and IISc, and is deliberately explicit about what it cannot
claim - relative units, evidence rather than condition, and an unimplemented wagon
check digit.

See [docs/ATLAS_RAILWAY_INSPECTION.md](docs/ATLAS_RAILWAY_INSPECTION.md).

## Official third-party stack

Six public repositories, acquired in a fixed order into `third_party/`, one at a
time, after a compatibility inspection - never installed all at once:

1. [COLMAP](https://github.com/colmap/colmap) - core SfM/MVS reconstruction
2. [Open3D](https://github.com/isl-org/Open3D) - geometry processing (optional)
3. [MapAnything](https://github.com/facebookresearch/map-anything) - alternative metric reconstruction (Apache checkpoint)
4. [Grounding DINO](https://github.com/IDEA-Research/GroundingDINO) - open-set detection
5. [SAM 2](https://github.com/facebookresearch/sam2) - image segmentation
6. [Pointcept](https://github.com/Pointcept/Pointcept) - point-cloud semantics (PTv3)

```bash
bash scripts/setup_third_party.sh check    # preflight: JetPack, CUDA, PyTorch, RAM, disk (read-only)
bash scripts/setup_third_party.sh clone --only colmap
python -m atlas doctor                     # what is actually ready
```

Nothing is installed or downloaded by ATLAS itself: no `pip`, no checkpoints, no
system changes. Licences are per-checkpoint - see
[docs/ATLAS_OFFICIAL_STACK.md](docs/ATLAS_OFFICIAL_STACK.md) before any
commercial use.

## Layout

    atlas/      Python package - API, pipeline, vision, reconstruction, geometry, perception
    frontend/   React + TypeScript + Three.js; build once, ship frontend/dist
    scripts/    audit (read-only), setup, third-party acquisition, run, benchmark
    docs/       specification, architecture, schema, coordinates, validation, plan
    tests/      pytest suite (70 tests)

## Documentation

| Document | Contents |
|---|---|
| [Product spec](docs/ATLAS_PRODUCT_SPEC.md) | scope, non-goals, honesty rules |
| [Architecture](docs/ATLAS_ARCHITECTURE.md) | process model, modules, failure behaviour |
| [Pipeline](docs/ATLAS_RECONSTRUCTION_PIPELINE.md) | stages, presets, degradation |
| [Model registry](docs/ATLAS_MODEL_REGISTRY.md) | licences, status, exclusions |
| [Official stack](docs/ATLAS_OFFICIAL_STACK.md) | six repositories, order, compatibility gates |
| [Data schema](docs/ATLAS_DATA_SCHEMA.md) | files, tables, binary layout |
| [Coordinate systems](docs/ATLAS_COORDINATE_SYSTEMS.md) | every frame and transform |
| [Validation](docs/ATLAS_VALIDATION_PLAN.md) | what is proven, what is not |
| [Compatibility](docs/ATLAS_COMPATIBILITY_REPORT.md) | dependency risk on ARM64 |
| [Execution plan](docs/ATLAS_EXECUTION_PLAN.md) | phases and approval gates |
| [Setup guide](docs/ATLAS_SETUP_GUIDE.md) | laptop and Jetson commands |
| [Development log](docs/ATLAS_DEVELOPMENT_LOG.md) | decisions, bugs, measurements |

## Status

Backend, pipeline, frontend and tests are complete and validated on a development
machine (see the validation plan). The Jetson deployment is at the audit gate: the
hardware inventory must be run on the device before any environment change.