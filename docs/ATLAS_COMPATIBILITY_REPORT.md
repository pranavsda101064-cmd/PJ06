# ATLAS - Dependency Compatibility Report

Status legend: **verified** = executed here; **expected** = reasoned from known
packaging, but not yet observed on the device; **unverified** = must be measured.

## 1. Target profile (as supplied)

| Item | Value |
|---|---|
| Module | Jetson Orin Nano 8 GB |
| OS | Ubuntu 24.04.4 ARM64 |
| Kernel | 6.8.12-1021-tegra |
| Jetson Linux | R39.2.1 |
| CUDA | 13.2 runtime libraries present |
| TensorRT | 10.16.2.10 |
| DeepStream | 9.1 |
| Power mode | 15 W |
| Usable RAM | ~7.3 GiB + 8 GB swap |
| Free disk | ~72 GB |
| nvcc | **not found** |

## 2. Per-dependency assessment

| Dependency | Needed for | ARM64 status | Risk | Fallback |
|---|---|---|---|---|
| Python 3.12 (system) | runtime | expected present on Ubuntu 24.04 | low | venv from system python3 |
| fastapi, uvicorn, python-multipart | API | pure Python / any wheel | none | - |
| numpy, pillow | vision and geometry | aarch64 wheels published | low | - |
| psutil | peak RSS reporting | builds from source | low | metrics degrade to null |
| **COLMAP** | all reconstruction | apt `colmap` candidate expected in universe | **high**: the apt build is very likely CPU-only, so PatchMatch stereo (dense) would fail | sparse geometry with the reason recorded; a CUDA build is a separate, approval-gated decision |
| ffmpeg | video input | apt | low | images only |
| Open3D | faster filtering | aarch64 wheel presence **unverified** | medium | NumPy implementation already in the code path |
| pycolmap | in-process COLMAP | wheel presence for the device's Python **unverified** | medium | COLMAP CLI |
| torch | perception | Jetson wheels come from NVIDIA's index, not plain PyPI | **high**: ~2 GB+, plus CUDA runtime questions | perception disabled; rest of ATLAS unaffected |
| transformers | detection | Python-only, depends on torch | high (as above) | as above |
| grounding-dino / SAM 2 checkpoints | detection/segmentation | operator-supplied files | medium | no objects, explicitly reported |

## 3. The nvcc question

CUDA runtime libraries being present does **not** mean CUDA compilation works. A
device without `nvcc` and headers cannot build COLMAP's CUDA path, and ATLAS
therefore must not assume dense MVS. The code already handles this: it reads the
COLMAP build banner and only runs PatchMatch when the build advertises CUDA.

## 4. Verification commands (run on the device, no sudo)

```bash
# what is actually installed, and what wheels exist for this interpreter
bash scripts/audit_jetson.sh 2>&1 | tee ~/atlas_audit/audit.txt

# after installing the Python environment
~/.atlas-venv/bin/python -m atlas doctor
```

## 5. Decisions that follow

1. **Dense MVS is opportunistic, never promised.** Sparse geometry is the baseline
   the product is designed around.
2. **No dependency is required that cannot be replaced by stdlib + NumPy.**
3. **torch stays optional.** Perception is a feature of the system, not a
   precondition for it.
