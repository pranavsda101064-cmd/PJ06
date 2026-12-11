# Max reconstruction (Jetson / GPU)

Use this when old runs looked like scattered pixels. That happens when SfM registers few views and dense MVS fails, leaving sparse/densified points. Max preset forces best settings.

## Jetson (recommended)
```bash
cd ~/atlas
git pull
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
export ATLAS_ALLOW_GPU=1 ATLAS_3DGS=1 ATLAS_RECON_PRESET=max
export ATLAS_DATA_ROOT=$PWD/data_jetson
python3 -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
./scripts/run_max_recon_jetson.sh
```
Open `http://<jetson-ip>:8000/`, create project, upload 20-60 overlapping sharp images (walk around object, 60-80% overlap), run **Max** preset.

## What "max" does
- COLMAP mapper: 32k features, 3200px max image, 5 mapping attempts.
- Dense MVS: ON (PatchMatch stereo + fusion), 2400px dense size (needs CUDA COLMAP).
- 3D Gaussian Splatting: ON, 30k iterations, up to 1M Gaussians, 1920px training images (needs torch CUDA; gsplat CUDA preferred, torch fallback works).
- No silent "looks fine": sparse/densified geometry is flagged invalid/warned in UI.

## For photoreal result
- Use 3DGS/Gaussian Splat view in Explorer (appearance layer). Point cloud is measured geometry; sparse point cloud will still look like pixels.
- Capture: sharp, well-lit, high overlap, move camera (parallax), avoid motion blur/reflections.
- If dense MVS fails, fix capture/COLMAP CUDA first; 3DGS needs good registered poses.

## SemanticRail3D fine-tune (after zip is placed)
Place verified zip at `D:\datasets\rail\SemanticRail3D\SemanticRail3D_v2.zip` (MD5 `ec5baf7458c9b4357592c2b38f81c686`), then run:
```powershell
python scripts/rail_dataset_status.py --verify
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_semanticrail3d_after_download.ps1
```
