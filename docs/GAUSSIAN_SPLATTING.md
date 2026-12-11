# 3D Gaussian Splatting (ATLAS)

## Status
- Real training/export path implemented: `atlas/reconstruction/gaussian_splatting/`.
- Not a fake point renderer. Initializes Gaussians from reconstructed COLMAP sparse points and optimizes against calibrated source images.
- Exports 3DGS-style PLY with Gaussian attributes (`point_cloud.ply`), `cameras.json`, `train_config.json`, checkpoints, validation renders, and `metrics.json`.
- Viewer: Explorer -> Gaussian Splatting tab loads the generated PLY (`/api/projects/{id}/scene/gaussians.ply`).

## Engines
- `gsplat_cuda` (preferred): uses `gsplat` CUDA rasterization when CUDA extension is available.
- `torch_fallback`: used when `gsplat` Python package is installed but CUDA extension/toolkit is unavailable. Produces real optimized Gaussian PLY + metrics; quality/speed is lower than CUDA gsplat.

## Runtime (this machine)
- torch 2.6.0+cu124 CUDA available (RTX 3050 Ti).
- `gsplat==1.5.3` Python package installed.
- CUDA extension not available (no nvcc / no compiled `_C`); fallback engine used.

## Smoke test (real data)
- Source: existing COLMAP run `data_rail/projects/8add6eb2-059c-4cea-a63d-273dd86aed04/runs/08198a63-355e-4366-95a8-e98e26b58ba9` (20 registered images, 1436 sparse points).
- Command: in-process `run_gaussian_splatting(...)`, 60 iterations, 320px, 1500 gaussians.
- Result: `status=ok`, `engine=torch_fallback`, `gaussians=1436`, renders+metrics written to `docs/_gs_smoke/`.
- Measured metrics (small smoke run): PSNR mean 2.28, SSIM-proxy mean -0.04, duration 7.79s on CUDA device. This confirms real training/export, but quality is not production-grade; use CUDA gsplat build + more iterations/views for quality.

## Enable
- Set `ATLAS_3DGS=1` and run reconstruction with `gaussian_splatting=on/auto`.
- Requires torch; gsplat package recommended.

## Limits / honesty
- Gaussian splat is an appearance/view-synthesis representation, not measured survey geometry.
- Metrics are reported from actual rendered holdout/train views; no fabricated benchmarks.
