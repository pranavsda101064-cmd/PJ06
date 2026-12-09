"""Filesystem layout and checksums for ATLAS project storage.

Layout (under ATLAS_DATA_ROOT):

    projects/<project_id>/
        images/<checksum-prefix>-<name>       immutable source media
        thumbs/<checksum>.jpg                 derived previews
        runs/<run_id>/
            images/                           COLMAP input (resized copies)
            colmap/database.db                COLMAP feature database
            colmap/sparse/0/                  cameras.bin images.bin points3D.bin
            colmap/dense/                     undistorted + MVS outputs
            scene/points.bin, points.ply      browser-ready geometry
            scene/cameras.json, manifest.json
        logs/
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .config import ensure_data_root, get_settings

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(name: str, fallback: str = "file") -> str:
    base = Path(name).name
    cleaned = _UNSAFE.sub("_", base).strip("._")
    return cleaned or fallback


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def rel_to_data_root(path: Path) -> str:
    root = ensure_data_root().resolve()
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def abs_from_data_root(rel: str) -> Path:
    p = Path(rel)
    if p.is_absolute():
        return p
    return ensure_data_root().resolve() / p


def project_dir(project_id: str) -> Path:
    p = get_settings().projects_dir / project_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def images_dir(project_id: str) -> Path:
    p = project_dir(project_id) / "images"
    p.mkdir(parents=True, exist_ok=True)
    return p


def thumbs_dir(project_id: str) -> Path:
    p = project_dir(project_id) / "thumbs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def runs_dir(project_id: str) -> Path:
    p = project_dir(project_id) / "runs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def run_dir(project_id: str, run_id: str) -> Path:
    p = runs_dir(project_id) / run_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def colmap_dir(project_id: str, run_id: str) -> Path:
    p = run_dir(project_id, run_id) / "colmap"
    p.mkdir(parents=True, exist_ok=True)
    return p


def scene_dir(project_id: str, run_id: str) -> Path:
    p = run_dir(project_id, run_id) / "scene"
    p.mkdir(parents=True, exist_ok=True)
    return p


def logs_dir(project_id: str) -> Path:
    p = project_dir(project_id) / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p
