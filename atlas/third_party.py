"""The official ATLAS third-party stack.

Six public repositories, listed in the fixed order in which they are meant to be
acquired and evaluated on the device:

    1. COLMAP            core reconstruction (SfM + MVS)
    2. Open3D            geometry processing (optional fast path)
    3. MapAnything       feed-forward metric 3D reconstruction (alternative)
    4. Grounding DINO    text-prompted open-set detection
    5. SAM 2             promptable image segmentation
    6. Pointcept         point-cloud semantic understanding (PTv3)

Rules, identical to the rest of ATLAS:

* nothing here downloads, clones, installs or imports a third-party model;
  this module only *reports* what the operator has already put in place.
* every entry carries its licence, because open code does not imply the
  checkpoint is commercially usable.
* an absent entry is reported as absent; the pipeline continues without it.
"""
from __future__ import annotations

import importlib.util
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import REPO_ROOT


def stack_root() -> Path:
    """Where ``scripts/setup_third_party.sh`` clones the repositories."""
    raw = os.environ.get("ATLAS_THIRD_PARTY_DIR")
    return Path(raw).expanduser().resolve() if raw else (REPO_ROOT / "third_party")


@dataclass(frozen=True)
class StackEntry:
    key: str
    name: str
    role: str
    url: str
    licence: str
    directory: str  # relative to the third-party root
    status: str  # approved | optional | experimental | research-only | deferred
    order: int
    modules: tuple[str, ...] = ()  # python modules probed with find_spec
    binary: str | None = None  # executable probed on PATH
    checkpoint_env: str | None = None  # env var naming a checkpoint
    checkpoint_required: bool = False
    notes: str = ""


# The recommended download order is part of the contract: rebuild the pipeline
# incrementally, one entry at a time, without disturbing the existing
# environment. See docs/ATLAS_OFFICIAL_STACK.md.
OFFICIAL_STACK: tuple[StackEntry, ...] = (
    StackEntry(
        key="colmap",
        name="COLMAP",
        role="reconstruction",
        url="https://github.com/colmap/colmap",
        licence="BSD-3-Clause",
        directory="colmap",
        status="approved",
        order=1,
        binary="colmap",
        notes="Structure-from-Motion + Multi-View Stereo. Primary engine of the ATLAS pipeline.",
    ),
    StackEntry(
        key="open3d",
        name="Open3D",
        role="geometry",
        url="https://github.com/isl-org/Open3D",
        licence="MIT",
        directory="Open3D",
        status="optional",
        order=2,
        modules=("open3d",),
        notes="Faster point-cloud filtering; ATLAS falls back to NumPy when absent.",
    ),
    StackEntry(
        key="map_anything",
        name="MapAnything",
        role="reconstruction",
        url="https://github.com/facebookresearch/map-anything",
        licence="Apache-2.0 (code); checkpoint licences differ",
        directory="map-anything",
        status="research-only",
        order=3,
        modules=("mapanything",),
        checkpoint_env="ATLAS_MAPANYTHING_CHECKPOINT",
        notes=(
            "Alternative feed-forward metric reconstruction. Use the Apache checkpoint "
            "(facebook/map-anything-apache) for commercial work; the research checkpoint "
            "is CC-BY-NC-4.0."
        ),
    ),
    StackEntry(
        key="grounding_dino",
        name="Grounding DINO",
        role="detection",
        url="https://github.com/IDEA-Research/GroundingDINO",
        licence="Apache-2.0 (verify the checkpoint card)",
        directory="GroundingDINO",
        status="experimental",
        order=4,
        modules=("groundingdino",),
        checkpoint_env="ATLAS_GROUNDINGDINO_MODEL",
        notes="Text-prompted open-set boxes. Checkpoint is operator-supplied, never auto-downloaded.",
    ),
    StackEntry(
        key="sam2",
        name="SAM 2",
        role="segmentation",
        url="https://github.com/facebookresearch/sam2",
        licence="Apache-2.0 (verify the checkpoint card)",
        directory="sam2",
        status="experimental",
        order=5,
        modules=("sam2",),
        checkpoint_env="ATLAS_SAM2_CHECKPOINT",
        checkpoint_required=True,
        notes="Box-prompted masks. Tiny/small variants only for the 8 GB target.",
    ),
    StackEntry(
        key="pointcept",
        name="Pointcept / Point Transformer V3",
        role="point-cloud semantics",
        url="https://github.com/Pointcept/Pointcept",
        licence="MIT",
        directory="Pointcept",
        status="deferred",
        order=6,
        modules=("pointcept",),
        checkpoint_env="ATLAS_POINTCEPT_CHECKPOINT",
        notes=(
            "Point-cloud perception and segmentation. Needs its own CUDA/PyTorch build "
            "(pointops, FlashAttention) and must be benchmarked on-device before adoption."
        ),
    ),
)

STACK_BY_KEY: dict[str, StackEntry] = {e.key: e for e in OFFICIAL_STACK}


def _module_version(name: str) -> str | None:
    if importlib.util.find_spec(name) is None:
        return None
    try:
        mod = importlib.import_module(name)
    except Exception:
        return "present (import failed)"
    return str(getattr(mod, "__version__", "present"))


def _checkpoint_state(entry: StackEntry) -> dict[str, Any]:
    """Report the operator-supplied checkpoint state. Never resolves a URL."""
    if entry.checkpoint_env is None:
        return {"env": None, "set": False, "value": None, "exists": None}
    value = os.environ.get(entry.checkpoint_env)
    if not value:
        return {"env": entry.checkpoint_env, "set": False, "value": None, "exists": None}
    looks_like_path = value.startswith(("/", ".", "~")) or (
        len(value) > 2 and value[1] == ":" and value[2] in "\\/"
    )
    exists: bool | None = None
    if looks_like_path:
        exists = Path(value).expanduser().exists()
    return {"env": entry.checkpoint_env, "set": True, "value": value, "exists": exists}


def stack_status(root: Path | None = None) -> list[dict[str, Any]]:
    """Probe, read-only, what of the official stack is actually in place."""
    base = root or stack_root()
    rows: list[dict[str, Any]] = []
    for entry in sorted(OFFICIAL_STACK, key=lambda e: e.order):
        path = base / entry.directory
        cloned = path.is_dir()
        module = None
        for candidate in entry.modules:
            module = _module_version(candidate)
            if module is not None:
                break
        binary_present = bool(entry.binary and _which(entry.binary))
        checkpoint = _checkpoint_state(entry)

        missing: list[str] = []
        if not cloned:
            missing.append(f"clone {entry.url} -> {base / entry.directory}")
        if entry.modules and module is None and not binary_present:
            missing.append("python module not importable")
        if entry.binary and not binary_present:
            missing.append(f"binary '{entry.binary}' not on PATH")
        if entry.checkpoint_required and not checkpoint["set"]:
            missing.append(f"set {entry.checkpoint_env}")
        if checkpoint.get("exists") is False:
            missing.append(f"{checkpoint['env']} points at a missing file")

        rows.append(
            {
                "key": entry.key,
                "name": entry.name,
                "role": entry.role,
                "order": entry.order,
                "url": entry.url,
                "licence": entry.licence,
                "status": entry.status,
                "directory": str(path),
                "cloned": cloned,
                "module": module,
                "binary": entry.binary if binary_present else None,
                "checkpoint": checkpoint,
                "ready": not missing,
                "missing": missing,
                "notes": entry.notes,
            }
        )
    return rows


def _which(name: str) -> str | None:
    from shutil import which

    return which(name)


def stack_report() -> dict[str, Any]:
    rows = stack_status()
    return {
        "root": str(stack_root()),
        "entries": rows,
        "cloned": sum(1 for r in rows if r["cloned"]),
        "ready": [r["key"] for r in rows if r["ready"]],
        "total": len(rows),
    }
