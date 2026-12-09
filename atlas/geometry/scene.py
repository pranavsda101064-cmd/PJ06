"""Scene manifest construction.

The manifest is the single shared spatial model behind BOTH the 3D viewer and the
top-down 2D map. It carries the coordinate convention, the scale status and the
camera geometry so the browser never has to guess anything.
"""
from __future__ import annotations

from typing import Any

import numpy as np

from ..reconstruction.parsing import SparseModel
from .pointcloud import bounds, estimate_up_axis


def camera_records(model: SparseModel) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for image in sorted(model.images.values(), key=lambda im: im.image_id):
        cam = model.cameras.get(image.camera_id)
        rec = image.as_dict()
        if cam is not None:
            rec["intrinsics"] = {
                "fx": cam.fx,
                "fy": cam.fy,
                "cx": cam.cx,
                "cy": cam.cy,
                "width": cam.width,
                "height": cam.height,
                "model": cam.model,
            }
        records.append(rec)
    return records


def build_manifest(
    model: SparseModel,
    points: np.ndarray,
    scale_status: str = "relative",
    units: str = "reconstruction_units",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rotations = [np.asarray(im.rotation_c2w()) for im in model.images.values()]
    up = estimate_up_axis(rotations)
    centers = np.array([im.center() for im in model.images.values()]) if model.images else np.zeros((0, 3))
    stats = bounds(points)

    manifest: dict[str, Any] = {
        "coordinate_frame": {
            "convention": "COLMAP world (right-handed); poses stored world-to-camera in images.bin",
            "origin": "first registered camera of the COLMAP model" if len(model.images) else "undefined",
            "up_axis_estimate": [round(float(v), 6) for v in up],
            "up_axis_method": "mean of camera up-vectors (-R_c2w[:,1]); estimated, not gravity-aligned",
            "scale_status": scale_status,
            "units": units,
            "georeferenced": False,
        },
        "cameras": camera_records(model),
        "camera_centers": [[round(float(v), 6) for v in c] for c in centers],
        "points": {
            "count": stats.count,
            "bounds_min": stats.bounds_min,
            "bounds_max": stats.bounds_max,
            "extent": stats.extent,
            "diagonal": round(stats.diagonal, 6),
        },
        "metrics": {
            "images_registered": len(model.images),
            "sparse_points": int(model.points.shape[0]),
            "mean_reprojection_error": model.mean_reprojection_error,
        },
        "objects": [],
        "relationships": [],
    }
    if extra:
        manifest.update(extra)
    return manifest


def scale_of(manifest: dict[str, Any]) -> float:
    diag = float(manifest.get("points", {}).get("diagonal") or 0.0)
    return diag if diag > 1e-9 else 1.0
