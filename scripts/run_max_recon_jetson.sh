#!/usr/bin/env bash
set -euo pipefail
# Max-quality reconstruction on Jetson (CUDA). Run from repo root.
# Usage: ./scripts/run_max_recon_jetson.sh /path/to/images_or_video PROJECT_NAME

export ATLAS_ALLOW_GPU=${ATLAS_ALLOW_GPU:-1}
export ATLAS_3DGS=${ATLAS_3DGS:-1}
export ATLAS_RECON_PRESET=${ATLAS_RECON_PRESET:-max}
export ATLAS_MONO_DEPTH=${ATLAS_MONO_DEPTH:-0}
export ATLAS_MAPANYTHING=${ATLAS_MAPANYTHING:-0}
export ATLAS_PTV3=${ATLAS_PTV3:-0}
export ATLAS_DATA_ROOT=${ATLAS_DATA_ROOT:-$PWD/data_jetson}
export ATLAS_MODELS_DIR=${ATLAS_MODELS_DIR:-$PWD/data/models}

echo "ATLAS max recon (Jetson/GPU)"
echo "  DATA_ROOT=$ATLAS_DATA_ROOT"
echo "  PRESET=$ATLAS_RECON_PRESET  GPU=$ATLAS_ALLOW_GPU  3DGS=$ATLAS_3DGS"
python3 - <<'PY'
import torch, shutil
print('torch', torch.__version__, 'cuda', torch.cuda.is_available())
print('colmap', shutil.which('colmap'))
PY

# Start API (use in another terminal) or run CLI reconstruction.
exec python3 -m atlas serve --host 0.0.0.0 --port 8000
