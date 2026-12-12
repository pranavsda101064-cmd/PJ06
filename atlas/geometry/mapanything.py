"""MapAnything as a separately-labelled metric geometry layer.

MapAnything is a feed-forward reconstruction model: it reads a handful of views
and predicts dense per-pixel 3D points. It is not a stereo measurement and it is
not a survey. ATLAS runs it *beside* COLMAP, never instead of it:

* the layer is written to scene/mapanything.ply and its own binary blob; the
  proven cloud in points.ply is never touched or merged
* the model is loaded from a local snapshot only and lives in an isolated venv,
  so its torch build cannot disturb the interpreter that runs COLMAP
* scale is whatever the model predicts. That is a metric guess, not a datum, so
  the layer is always reported with georeferenced: False
* every failure is reported with its reason and leaves the layer status="failed"
  rather than silently substituting geometry

Licence: facebook/map-anything-apache is Apache-2.0. The non-apache
facebook/map-anything checkpoint is CC-BY-NC and is deliberately not used.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..reconstruction.parsing import SparseModel

MODEL_ID = "facebook/map-anything-apache"
LICENCE = "Apache-2.0"
WORKER = Path(__file__).resolve().parent.parent.parent / "scripts" / "mapanything_worker.py"


@dataclass
class MapAnythingConfig:
    max_views: int = 8
    max_image_size: int = 518
    max_points: int = 400_000
    timeout_s: float = 1800.0
    allow_cpu: bool = False


@dataclass
class MapAnythingResult:
    status: str
    reason: str = ""
    points: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), np.float32))
    colours: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), np.uint8))
    report: dict[str, Any] = field(default_factory=dict)

    def manifest(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "model": MODEL_ID,
            "licence": LICENCE,
            "role": "independent_prediction",
            "georeferenced": False,
            "scale_status": "predicted metric, unverified",
            "points": int(len(self.points)),
            **self.report,
            # The viewer reads alignment at the top level, so lift it out of the
            # raw worker report instead of making every consumer dig for it.
            "alignment": (self.report.get("alignment") or (self.report.get("worker") or {}).get("alignment") or None),
        }


def _worker_python(settings: Any) -> Path | None:
    value = getattr(settings, "mapanything_python", None)
    if not value:
        return None
    path = Path(value)
    return path if path.exists() else None


def _model_dir(settings: Any) -> Path | None:
    value = getattr(settings, "mapanything_model", None)
    return Path(value) if value else None


def mapanything_available(settings: Any) -> tuple[bool, str]:
    """Probe the venv, the worker and the local snapshot. Never the network."""
    python = _worker_python(settings)
    if python is None:
        return False, (
            "MapAnything isolated interpreter is missing; create .venvs/mapanything "
            "before enabling this layer"
        )
    if not WORKER.exists():
        return False, "scripts/mapanything_worker.py is missing from this checkout"
    model = _model_dir(settings)
    if model is None or not model.exists():
        return False, (
            "MapAnything snapshot is not installed; place it in the models "
            "directory. ATLAS never downloads it automatically."
        )
    weights = list(model.glob("*.safetensors"))
    if not weights:
        return False, f"no .safetensors weights found in {model}"
    return True, f"MapAnything at {model} (python {python})"


def run_mapanything(
    model: SparseModel,
    images_dir: Path,
    config: MapAnythingConfig | None = None,
    settings: Any = None,
    on_progress: Any = None,
) -> MapAnythingResult:
    """Run the isolated worker and load its point cloud back."""
    config = config or MapAnythingConfig()
    ok, reason = mapanything_available(settings)
    if not ok:
        return MapAnythingResult("unavailable", reason)

    views = _select_views(model, config.max_views)
    if not views:
        return MapAnythingResult("skipped", "no registered images with poses to feed the model")

    spec = {
        "model_path": str(_model_dir(settings)),
        "images_dir": str(images_dir),
        "max_image_size": int(config.max_image_size),
        "max_points": int(config.max_points),
        "allow_cpu": bool(config.allow_cpu),
        "views": [
            {
                "name": image.name,
                "intrinsics": camera.matrix().tolist(),
                "pose_c2w": _pose_c2w(image).tolist(),
            }
            for image, camera in views
        ],
    }

    if on_progress:
        on_progress("mapanything", 0.1, f"running MapAnything over {len(views)} views")

    with tempfile.TemporaryDirectory(prefix="atlas-mapanything-") as tmp:
        tmp_dir = Path(tmp)
        out_ply = tmp_dir / "mapanything.ply"
        out_report = tmp_dir / "report.json"
        spec["out_ply"] = str(out_ply)
        spec["out_report"] = str(out_report)
        spec_path = tmp_dir / "spec.json"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")

        try:
            proc = subprocess.run(
                [str(_worker_python(settings)), str(WORKER), str(spec_path)],
                capture_output=True, text=True, timeout=config.timeout_s,
            )
        except subprocess.TimeoutExpired:
            return MapAnythingResult("failed", f"worker timed out after {config.timeout_s:.0f}s")

        if proc.returncode != 0 or not out_ply.exists():
            detail = (proc.stderr or proc.stdout or "").strip()[-800:]
            return MapAnythingResult("failed", f"worker exited {proc.returncode}: {detail}")

        from .plyio import read_ply

        cloud = read_ply(out_ply)
        report = json.loads(out_report.read_text(encoding="utf-8")) if out_report.exists() else {}
        if not len(cloud.points):
            return MapAnythingResult("failed", "worker produced an empty cloud")

    if on_progress:
        on_progress("mapanything", 1.0, f"MapAnything returned {len(cloud.points)} points")

    return MapAnythingResult(
        "ok",
        "",
        cloud.points.astype(np.float32),
        cloud.colors.astype(np.uint8),
        {"worker": report, "views_sent": len(views)},
    )


def _pose_c2w(image: Any) -> np.ndarray:
    """4x4 camera-to-world matrix; the model wants a full transform, not a rotation."""
    pose = np.eye(4, dtype=np.float64)
    pose[:3, :3] = image.rotation_c2w()
    pose[:3, 3] = image.center()
    return pose


def _select_views(model: SparseModel, limit: int) -> list[tuple[Any, Any]]:
    """Select spatially spread registered images covering the full camera trajectory."""
    pairs: list[tuple[Any, Any]] = []
    for image in sorted(model.images.values(), key=lambda im: (im.name, im.image_id)):
        camera = model.cameras.get(image.camera_id)
        if camera is None:
            continue
        pairs.append((image, camera))
    if len(pairs) <= limit or limit <= 0:
        return pairs
    centres = np.array([im.center() for im, _ in pairs], dtype=np.float64)
    # Greedy furthest-point sampling avoids picking all views from a single
    # collapsed or dense cluster when cameras cover a wider track.
    selected = [0]
    min_dists = np.linalg.norm(centres - centres[0], axis=1)
    for _ in range(limit - 1):
        nxt = int(np.argmax(min_dists))
        selected.append(nxt)
        d = np.linalg.norm(centres - centres[nxt], axis=1)
        min_dists = np.minimum(min_dists, d)
    selected.sort()
    return [pairs[i] for i in selected]
