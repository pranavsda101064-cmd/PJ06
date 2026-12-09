#!/usr/bin/env bash
# Start ATLAS on the edge device with settings sized for an 8 GB module.
#
#   bash scripts/run_atlas.sh              # localhost only
#   bash scripts/run_atlas.sh --lan        # reachable from your laptop on the LAN
#
# Override any value by exporting it before running.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${ATLAS_VENV:-$HOME/.atlas-venv}"
cd "$REPO_DIR"

if [ -x "$VENV_DIR/bin/python" ]; then
  PY="$VENV_DIR/bin/python"
else
  PY=python3
fi

# --- edge defaults: one worker, bounded point budget, local data root
export ATLAS_DATA_ROOT="${ATLAS_DATA_ROOT:-$HOME/atlas-data}"
export ATLAS_WORKERS="${ATLAS_WORKERS:-1}"
export ATLAS_MAX_FRONTEND_POINTS="${ATLAS_MAX_FRONTEND_POINTS:-750000}"
export ATLAS_ALLOW_GPU="${ATLAS_ALLOW_GPU:-0}"
export ATLAS_PORT="${ATLAS_PORT:-8000}"

if [ "${1:-}" = "--lan" ]; then
  export ATLAS_HOST="${ATLAS_HOST:-0.0.0.0}"
else
  export ATLAS_HOST="${ATLAS_HOST:-127.0.0.1}"
fi

mkdir -p "$ATLAS_DATA_ROOT"

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo "ATLAS  data: $ATLAS_DATA_ROOT"
echo "       bind: $ATLAS_HOST:$ATLAS_PORT"
if [ "$ATLAS_HOST" = "0.0.0.0" ]; then
  echo "       open: http://${IP:-<jetson-ip>}:$ATLAS_PORT/   (from your laptop)"
fi
echo "       stop: Ctrl+C"

exec "$PY" -m atlas serve --host "$ATLAS_HOST" --port "$ATLAS_PORT"
