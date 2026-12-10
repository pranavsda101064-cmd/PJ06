#!/usr/bin/env bash
# ATLAS edge install. Runs entirely as the normal user.
#
#   bash scripts/setup_jetson.sh            # create venv + install python deps
#   bash scripts/setup_jetson.sh --doctor   # just report capabilities
#
# It never calls sudo, never upgrades JetPack, never touches CUDA/TensorRT, never
# changes power modes, and never downloads a model. Anything that would need
# system changes is printed as a command for you to approve.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${ATLAS_VENV:-$HOME/.atlas-venv}"
MODE="${1:-install}"

say() { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!! %s\033[0m\n' "$*"; }

say "ATLAS setup on $(uname -m) / $(. /etc/os-release 2>/dev/null && echo $PRETTY_NAME || echo unknown)"
echo "repo   : $REPO_DIR"
echo "venv   : $VENV_DIR"

if [ "$MODE" = "--doctor" ] || [ "$MODE" = "doctor" ]; then
  cd "$REPO_DIR"
  if [ -x "$VENV_DIR/bin/python" ]; then
    "$VENV_DIR/bin/python" -m atlas doctor
  else
    python3 -m atlas doctor || warn "run this script without --doctor first"
  fi
  exit 0
fi

# ------------------------------------------------------------------ python
say "Python"
python3 --version
if ! python3 -c 'import venv' 2>/dev/null; then
  warn "python3-venv is missing. Install it yourself with:"
  echo "    sudo apt-get install -y python3-venv"
  exit 1
fi
# System python is PEP 668 managed on Ubuntu 24.04, so everything lives in a venv.
if [ ! -x "$VENV_DIR/bin/python" ]; then
  say "Creating virtual environment"
  python3 -m venv "$VENV_DIR"
fi
# shellcheck disable=SC1091
. "$VENV_DIR/bin/activate"
python -m pip install --upgrade pip --quiet

say "Installing ATLAS runtime dependencies (no CUDA, no torch here)"
python -m pip install -r "$REPO_DIR/requirements-edge.txt"

# ------------------------------------------------------------ verification
say "Verifying the install"
python - <<'PY'
import importlib, sys
required = ["fastapi", "uvicorn", "multipart", "numpy", "PIL", "psutil"]
missing = [m for m in required if importlib.util.find_spec(m) is None]
print("python :", sys.version.split()[0])
print("missing:", missing or "none")
sys.exit(1 if missing else 0)
PY

say "Capability report (what actually works here)"
cd "$REPO_DIR"
python -m atlas doctor || true

# ----------------------------------------------------------------- advice
cat <<'EOT'

--------------------------------------------------------------------------
Next steps that need YOUR approval (ATLAS will not do these itself):

  COLMAP (required for any reconstruction):
      sudo apt-get update
      apt-get install -s colmap | head -40      # see exactly what would install
      sudo apt-get install -y colmap

  ffmpeg (required only for video input):
      sudo apt-get install -y ffmpeg

  Optional accelerators - check the aarch64 wheel first with
  scripts/audit_jetson.sh, then:
      ~/.atlas-venv/bin/python -m pip install open3d      # faster filtering
      ~/.atlas-venv/bin/python -m pip install pycolmap    # in-process COLMAP

  Official third-party stack (source only, ONE repository at a time):
      bash scripts/setup_third_party.sh check             # preflight, read-only
      bash scripts/setup_third_party.sh clone --only colmap
      python -m atlas doctor                              # re-check after each entry
      # see docs/ATLAS_OFFICIAL_STACK.md before installing anything from it
--------------------------------------------------------------------------
EOT

say "Done. Start the server with: bash scripts/run_atlas.sh"
