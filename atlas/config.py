"""Runtime configuration.

Everything is environment-driven so the same code runs on Windows (laptop) and
Ubuntu ARM64 (Jetson Orin Nano) without edits.

Environment variables
---------------------
ATLAS_DATA_ROOT      Root directory for projects, database and derived assets.
ATLAS_COLMAP         Path to the COLMAP executable (default: "colmap" on PATH).
ATLAS_COLMAP_DENSE   Optional separate CUDA-enabled COLMAP used for dense MVS.
ATLAS_MODELS_DIR     Where local model checkpoints live (default: <data>/models).
ATLAS_DEPTH_MODEL    Local path to a Depth Anything V2 checkpoint directory.
ATLAS_ALLOW_GPU      "1" to let COLMAP use CUDA when it was built with it.
ATLAS_MONO_DEPTH     "1" to allow the optional monocular-depth hypothesis layer.
ATLAS_MAPANYTHING    "1" to allow the optional MapAnything metric layer.
ATLAS_MAPANYTHING_PY Python for the isolated MapAnything env (default: .venvs/mapanything).
ATLAS_MAPANYTHING_MODEL  Local MapAnything snapshot directory.
ATLAS_PTV3           "1" to allow the Point Transformer V3 semantic layer.
ATLAS_PTV3_PY        Python for the isolated PTv3 env (default: .venvs/ptv3).
ATLAS_PTV3_WEIGHTS   Local PTv3 ScanNet checkpoint.
ATLAS_HOST/PORT      Bind address for the API server.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    data_root: Path
    colmap_binary: str
    colmap_dense_binary: str
    models_dir: Path
    depth_model: str
    allow_gpu: bool
    allow_mono_depth: bool
    allow_mapanything: bool
    mapanything_python: str
    mapanything_model: str
    allow_ptv3: bool
    ptv3_python: str
    ptv3_weights: str
    allow_3dgs: bool
    gsplat_python: str
    host: str
    port: int
    max_upload_mb: int
    max_frontend_points: int
    worker_threads: int
    reconstruction_preset: str

    @property
    def db_path(self) -> Path:
        return self.data_root / "atlas.db"

    @property
    def projects_dir(self) -> Path:
        return self.data_root / "projects"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    root = os.environ.get("ATLAS_DATA_ROOT")
    data_root = Path(root).expanduser().resolve() if root else (REPO_ROOT / "data")
    models_root = os.environ.get("ATLAS_MODELS_DIR")
    models_dir = Path(models_root).expanduser().resolve() if models_root else (data_root / "models")
    depth_model = os.environ.get(
        "ATLAS_DEPTH_MODEL", str(models_dir / "depth-anything-v2-small")
    )
    default_venv = REPO_ROOT / ".venvs" / "mapanything"
    venv_python = os.environ.get("ATLAS_MAPANYTHING_PY") or str(
        default_venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    mapanything_model = os.environ.get(
        "ATLAS_MAPANYTHING_MODEL", str(models_dir / "map-anything-apache")
    )
    ptv3_venv = REPO_ROOT / ".venvs" / "ptv3"
    ptv3_python = os.environ.get("ATLAS_PTV3_PY") or str(
        ptv3_venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    ptv3_weights = os.environ.get("ATLAS_PTV3_WEIGHTS")
    if not ptv3_weights:
        candidates = [
            models_dir / "ptv3-rail-full" / "best.pt",
            Path(r"D:\data\models\ptv3-rail-full\best.pt"),
            models_dir / "ptv3-scannet" / "scannet-semseg-pt-v3m1-0-base" / "model" / "model_best.pth",
        ]
        ptv3_weights = str(next((p for p in candidates if p.exists()), candidates[-1]))
    return Settings(
        data_root=data_root,
        colmap_binary=os.environ.get("ATLAS_COLMAP", "colmap"),
        colmap_dense_binary=os.environ.get("ATLAS_COLMAP_DENSE", ""),
        models_dir=models_dir,
        depth_model=depth_model,
        allow_gpu=_bool("ATLAS_ALLOW_GPU", True),
        allow_mono_depth=_bool("ATLAS_MONO_DEPTH", False),
        allow_mapanything=_bool("ATLAS_MAPANYTHING", False),
        mapanything_python=venv_python,
        mapanything_model=mapanything_model,
        allow_ptv3=_bool("ATLAS_PTV3", False),
        ptv3_python=ptv3_python,
        ptv3_weights=ptv3_weights,
        allow_3dgs=_bool("ATLAS_3DGS", True),
        gsplat_python=os.environ.get("ATLAS_GSPLAT_PY", os.environ.get("ATLAS_PYTHON", "")),
        host=os.environ.get("ATLAS_HOST", "127.0.0.1"),
        port=int(os.environ.get("ATLAS_PORT", "8000")),
        max_upload_mb=int(os.environ.get("ATLAS_MAX_UPLOAD_MB", "512")),
        max_frontend_points=int(os.environ.get("ATLAS_MAX_FRONTEND_POINTS", "1500000")),
        worker_threads=int(os.environ.get("ATLAS_WORKERS", "1")),
        reconstruction_preset=os.environ.get("ATLAS_RECON_PRESET", "max"),
    )


def ensure_data_root() -> Path:
    settings = get_settings()
    settings.projects_dir.mkdir(parents=True, exist_ok=True)
    return settings.data_root
