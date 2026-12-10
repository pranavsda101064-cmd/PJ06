#!/usr/bin/env bash
# ============================================================================
# PROJECT ATLAS - official third-party stack acquisition
# ----------------------------------------------------------------------------
# Clones the six official repositories into third_party/ IN THE RECOMMENDED
# ORDER, and nothing else. It never runs pip, never downloads a checkpoint,
# never touches your existing venv, JetPack, CUDA or PyTorch install.
#
#   bash scripts/setup_third_party.sh                 # preflight + status (read-only)
#   bash scripts/setup_third_party.sh check           # same as above
#   bash scripts/setup_third_party.sh clone           # clone all six, in order
#   bash scripts/setup_third_party.sh clone --only sam2
#   bash scripts/setup_third_party.sh clone --depth 1 --only colmap,open3d
#
# Do NOT install all six on the Jetson at once. Inspect compatibility first
# (this script's preflight report, plus scripts/audit_jetson.sh), then build
# the reconstruction pipeline incrementally, one repository at a time.
# ============================================================================
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="${ATLAS_THIRD_PARTY_DIR:-$REPO_DIR/third_party}"
MODE="${1:-check}"
shift || true

# key|directory|url|licence|note  (order is the contract; keep in sync with
# atlas/third_party.py and docs/ATLAS_OFFICIAL_STACK.md)
STACK=(
  "colmap|colmap|https://github.com/colmap/colmap|BSD-3-Clause|core SfM/MVS reconstruction"
  "open3d|Open3D|https://github.com/isl-org/Open3D|MIT|geometry fast path (NumPy fallback exists)"
  "map_anything|map-anything|https://github.com/facebookresearch/map-anything|Apache-2.0 code; checkpoints differ|alternative feed-forward reconstruction"
  "grounding_dino|GroundingDINO|https://github.com/IDEA-Research/GroundingDINO|Apache-2.0 (verify checkpoint card)|text-prompted detection"
  "sam2|sam2|https://github.com/facebookresearch/sam2|Apache-2.0 (verify checkpoint card)|box-prompted segmentation"
  "pointcept|Pointcept|https://github.com/Pointcept/Pointcept|MIT|point-cloud semantics (PTv3)"
)

ONLY=""
DEPTH="1"
while [ $# -gt 0 ]; do
  case "$1" in
    --only) ONLY="${2:-}"; shift 2 ;;
    --only=*) ONLY="${1#*=}"; shift ;;
    --depth) DEPTH="${2:-1}"; shift 2 ;;
    --depth=*) DEPTH="${1#*=}"; shift ;;
    -h|--help) sed -n '2,20p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) printf 'unknown argument: %s\n' "$1" >&2; exit 2 ;;
  esac
done

say()  { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!! %s\033[0m\n' "$*"; }
ok()   { printf '\033[1;32mok\033[0m  %s\n' "$*"; }

selected() {
  [ -z "$ONLY" ] && return 0
  case ",$ONLY," in *",$1,"*) return 0 ;; *) return 1 ;; esac
}

# --------------------------------------------------------------- preflight
preflight() {
  say "PREFLIGHT (read-only - nothing is installed or downloaded)"
  echo "repo  : $REPO_DIR"
  echo "target: $ROOT"
  echo "host  : $(uname -srm) / $(. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME" || echo unknown)"

  if [ -f /etc/nv_tegra_release ]; then
    echo "L4T   : $(head -1 /etc/nv_tegra_release)"
  else
    echo "L4T   : not a Jetson (or /etc/nv_tegra_release absent)"
  fi
  command -v jetson_release >/dev/null 2>&1 && jetson_release 2>/dev/null | head -5 || true

  if command -v nvcc >/dev/null 2>&1; then
    echo "nvcc  : $(nvcc --version | tail -1)"
  elif [ -x /usr/local/cuda/bin/nvcc ]; then
    echo "nvcc  : /usr/local/cuda/bin/nvcc"
  else
    echo "nvcc  : NOT FOUND (no CUDA builds: dense MVS and compiled ops are off the table)"
  fi
  ls -d /usr/local/cuda* 2>/dev/null | sed 's/^/cuda  : /' || echo "cuda  : no /usr/local/cuda*"

  if [ -n "${ATLAS_VENV:-}" ] && [ -x "${ATLAS_VENV:-}/bin/python" ]; then
    PY="${ATLAS_VENV}/bin/python"
  elif [ -x "$HOME/.atlas-venv/bin/python" ]; then
    PY="$HOME/.atlas-venv/bin/python"
  else
    PY="$(command -v python3 || command -v python || true)"
  fi
  echo "python: ${PY:-not found}"
  if [ -n "${PY:-}" ]; then
    "$PY" - <<'PYEOF' || true
import importlib.util, sys
print("ver   :", sys.version.split()[0])
for name in ("torch", "open3d", "pycolmap", "mapanything", "groundingdino", "sam2", "pointcept"):
    spec = importlib.util.find_spec(name)
    if spec is None:
        print(f"{name:14s}: absent")
        continue
    try:
        mod = importlib.import_module(name)
        print(f"{name:14s}: {getattr(mod, '__version__', 'present')}")
    except Exception as exc:
        print(f"{name:14s}: present (import failed: {type(exc).__name__})")
try:
    import torch
    print("torch.cuda    :", torch.cuda.is_available(), getattr(torch.version, "cuda", None))
except Exception:
    pass
PYEOF
  fi

  mem=$(awk '/MemAvailable/{printf "%.1f GiB available", $2/1048576}' /proc/meminfo 2>/dev/null || true)
  echo "memory: ${mem:-n/a}"
  echo "disk  : $(df -h "$REPO_DIR" 2>/dev/null | awk 'NR==2{print $4" free on "$6}')"
  if [ -n "$(grep -E 'MemTotal' /proc/meminfo 2>/dev/null | awk '{print ($2 < 8*1048576) ? "low" : ""}')" ]; then
    warn "system RAM under 8 GiB: keep perception at tiny/small variants only"
  fi
  command -v git >/dev/null 2>&1 && echo "git   : $(git --version)" || warn "git is missing - cloning is impossible"
  code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' https://github.com 2>/dev/null || echo fail)
  echo "github: HTTP $code"
  [ "$code" = "200" ] || warn "github.com not reachable - cloning will fail"
}

# ------------------------------------------------------------------ status
status() {
  say "OFFICIAL STACK STATUS (root: $ROOT)"
  printf '%-4s %-16s %-9s %-10s %s\n' "#" "ENTRY" "CLONED" "STATUS" "LICENCE"
  local i=0
  for row in "${STACK[@]}"; do
    IFS='|' read -r key dir url licence note <<<"$row"
    i=$((i + 1))
    local cloned="no"
    [ -d "$ROOT/$dir" ] && cloned="yes"
    printf '%-4s %-16s %-9s %-10s %s\n' "$i" "$key" "$cloned" "-" "$licence"
  done
  cat <<EOT

Recommended order (do not reorder): colmap -> open3d -> map_anything ->
grounding_dino -> sam2 -> pointcept.

Nothing above is installed by this script. After cloning, the per-entry
admission check is:

    python -m atlas doctor          # capability report, incl. third_party

Checkpoints are NEVER fetched by ATLAS. Supply them yourself:
    ATLAS_GROUNDINGDINO_MODEL   (model id or local path)
    ATLAS_SAM2_CHECKPOINT       (path to sam2.1_hiera_tiny.pt)
    ATLAS_MAPANYTHING_CHECKPOINT (optional; prefer facebook/map-anything-apache)
    ATLAS_POINTCEPT_CHECKPOINT  (optional)
EOT
}

# ------------------------------------------------------------------ clone
clone_all() {
  mkdir -p "$ROOT"
  say "CLONING into $ROOT (source only: no pip, no checkpoints, no system changes)"
  local done_count=0 skipped=0 failed=0
  for row in "${STACK[@]}"; do
    IFS='|' read -r key dir url licence note <<<"$row"
    selected "$key" || continue
    if [ -d "$ROOT/$dir/.git" ]; then
      ok "$key: already cloned ($ROOT/$dir) - skipped"
      skipped=$((skipped + 1))
      continue
    fi
    say "[$key] $url"
    echo "      $note"
    if git clone --depth "$DEPTH" "$url" "$ROOT/$dir"; then
      ok "$key: cloned"
      done_count=$((done_count + 1))
      echo "      next: read $ROOT/$dir/README.md and its LICENSE before installing anything"
    else
      warn "$key: clone FAILED (network or repository problem) - continuing with the rest"
      failed=$((failed + 1))
    fi
  done
  say "SUMMARY"
  echo "cloned=$done_count skipped=$skipped failed=$failed"
  cat <<'EOT'

Admission gate before you install any of these on the device:

  1. bash scripts/audit_jetson.sh        # read-only hardware + wheel audit
  2. python -m atlas doctor              # what ATLAS can already do
  3. install ONE repository's dependencies, re-run 1 and 2, measure, then
     decide on the next. Never install all six in a single step.

Licences: open code != open checkpoints. Check every checkpoint card before
commercial use (docs/ATLAS_OFFICIAL_STACK.md).
EOT
}

case "$MODE" in
  check|status|"") preflight; status ;;
  clone)           preflight; clone_all ;;
  -h|--help|help)  sed -n '2,20p' "${BASH_SOURCE[0]}" ;;
  *) printf 'unknown mode: %s (use: check | clone)\n' "$MODE" >&2; exit 2 ;;
esac
