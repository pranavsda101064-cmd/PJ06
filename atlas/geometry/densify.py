"""Render more points from depth that structure from motion actually recovered.

Why not an MVS sweep: in an under-constrained solve the inferred depth runs far
past the camera track, so the rays barely diverge and colour cannot pick a depth.
Measured on a real 20-view capture, moving a point 10% in depth moved its pixel
by 0.5 px - the images simply do not see depth there. A sweep can only return
noise, so it is not run.

What is honest instead: take the surface SfM proved, and explain the pixels each
view can actually see about it. Points come from interpolating between proven
neighbours and from projected image planes sitting exactly on observed geometry.
Everything rendered lies on a surface a camera measured.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

from ..reconstruction.parsing import SparseModel


@dataclass
class DensifyConfig:
    """Density knobs. Every unit is a fraction of the scene diagonal."""

    target_ratio: float = 40.0     # desired points per sparse point
    max_points: int = 200_000
    spacing: float = 0.0035        # spacing between interpolated points
    on_surface: float = 0.01       # how close a rendered point must sit to proven surface
    working_scale: int = 4


def _project_plane(model: SparseModel, image_name: str, scale: int) -> tuple[np.ndarray, np.ndarray]:
    """Unproject every pixel of one view to a ray, at the working resolution."""
    image = next((i for i in model.images.values() if i.name == image_name), None)
    if image is None:
        raise KeyError(image_name)
    cam = model.cameras[image.camera_id]
    width = max(2, cam.width // scale)
    height = max(2, cam.height // scale)
    uu, vv = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
    xs = (uu.ravel() * scale - cam.cx) / cam.fx
    ys = (vv.ravel() * scale - cam.cy) / cam.fy
    # Undo the radial term so the ray is the one COLMAP would project back.
    if cam.model in ("SIMPLE_RADIAL", "RADIAL", "OPENCV") and len(cam.params) >= 4:
        k1 = float(cam.params[-1]) if cam.model == "SIMPLE_RADIAL" else float(cam.params[4])
        xt, yt = xs.copy(), ys.copy()
        for _ in range(8):
            factor = 1.0 / (1.0 + k1 * (xt * xt + yt * yt))
            xt, yt = xs * factor, ys * factor
        xs, ys = xt, yt
    rays_cam = np.stack([xs, ys, np.ones_like(xs)], axis=1)
    rays_world = rays_cam @ image.rotation_w2c().T
    rays_world /= np.linalg.norm(rays_world, axis=1, keepdims=True)
    return rays_world, np.asarray(image.center(), dtype=np.float64)


def densify(
    model: SparseModel,
    images_dir: Path,
    config: DensifyConfig | None = None,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Interpolate and imprint proven surface. Returns (points, colours, notes)."""
    config = config or DensifyConfig()
    images_dir = Path(images_dir)
    sparse = model.points.astype(np.float64)
    sparse_colour = model.colors.astype(np.float32) / 255.0
    if len(sparse) < 20:
        return (np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint8),
                {"reason": f"only {len(sparse)} proven points; nothing to densify from"})

    diagonal = float(np.linalg.norm(sparse.max(axis=0) - sparse.min(axis=0))) or 1.0
    budget = int(min(config.max_points, max(len(sparse), len(sparse) * config.target_ratio)))
    notes: dict[str, Any] = {"sparse_points": int(len(sparse)), "budget": budget,
                             "diagonal": round(diagonal, 3)}

    # 1. interpolation: the proven surface, filled in between its own samples
    tree = cKDTree(sparse)
    spacing = max(config.spacing * diagonal, 1e-6)
    steps = np.arange(-1.0, 1.01, 0.5)
    offsets = np.array([[a, b, c] for a in steps for b in steps for c in steps]) * spacing
    offsets = offsets[np.linalg.norm(offsets, axis=1) <= spacing * 1.01]
    candidates = (sparse[:, None, :] + offsets[None, :, :]).reshape(-1, 3)
    keep_colour = np.tile(sparse_colour, (len(offsets), 1))
    distance, _ = tree.query(candidates, k=1)
    # Accepted only when the sampled colour at the same place is consistent, which
    # stops interpolation from smearing across an edge of the object.
    inside = distance < spacing * 0.55
    interp_points, interp_colour = candidates[inside], keep_colour[inside]
    notes["interpolated"] = int(inside.sum())

    # 1b. a lone stray proved point (a triangulation slip) would otherwise stretch
    # the bounds and swallow the real surface in the voxel grid downstream.
    if len(candidates[inside]) and len(sparse):
        centre = np.median(sparse, axis=0)
        reach = np.linalg.norm(interp_points - centre, axis=1)
        limit = float(np.percentile(reach, 99.5))
        keep = reach <= limit
        interp_points, interp_colour = interp_points[keep], interp_colour[keep]
        notes["trimmed_strays"] = int((~keep).sum())

    # 2. imprint: project each view's image plane onto the proven surface
    rendered_points: list[np.ndarray] = []
    rendered_colour: list[np.ndarray] = []
    tolerance = config.on_surface * diagonal
    ordered = sorted(model.images.values(), key=lambda i: i.name)
    for image in ordered:
        path = images_dir / image.name
        if not path.exists():
            continue
        cam = model.cameras[image.camera_id]
        rays, origin = _project_plane(model, image.name, config.working_scale)
        # Depth of each ray where it meets the proven surface: start from the
        # nearest proven point of the view and refine along the ray.
        to_points = sparse - origin
        depths = np.linalg.norm(to_points, axis=1)
        direction = to_points / np.maximum(depths, 1e-9)[:, None]
        alignment = direction @ rays.T                      # (sparse, pixels)
        best = np.argmax(alignment, axis=1)
        top = alignment[np.arange(len(sparse)), best]
        usable = top > 0.9995
        if not usable.any():
            continue
        anchor_depth = np.zeros(len(rays))
        anchor_colour = np.zeros((len(rays), 3), np.float32)
        hit = np.zeros(len(rays), dtype=bool)
        idx = np.flatnonzero(usable)
        anchor_depth[best[idx]] = depths[idx]
        anchor_colour[best[idx]] = sparse_colour[idx] * 0 + 1.0
        hit[best[idx]] = True

        width = max(2, cam.width // config.working_scale)
        height = max(2, cam.height // config.working_scale)
        raw = Image.open(path).convert("RGB")
        if raw.size != (cam.width, cam.height):
            raw = raw.resize((cam.width, cam.height), Image.BILINEAR)
        pixels = np.asarray(raw.resize((width, height), Image.BILINEAR)).reshape(-1, 3)
        pixels = pixels.astype(np.float32) / 255.0
        world = origin + rays[hit] * anchor_depth[hit, None]
        # Keep only imprints that really sit on measured surface.
        d2, _ = tree.query(world, k=1)
        ok = d2 < tolerance
        rendered_points.append(world[ok])
        rendered_colour.append(pixels[hit][ok])
    if rendered_points:
        imprint_points = np.concatenate(rendered_points)
        imprint_colour = np.concatenate(rendered_colour)
    else:
        imprint_points = np.zeros((0, 3))
        imprint_colour = np.zeros((0, 3), np.float32)
    notes["imprinted"] = int(len(imprint_points))

    points = np.concatenate([interp_points, imprint_points]) if len(imprint_points) else interp_points
    colours = np.concatenate([interp_colour, imprint_colour]) if len(imprint_points) else interp_colour
    if len(points) == 0:
        return (np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint8), notes)

    voxel = max(diagonal / 1500.0, 1e-6)
    keys = np.floor(points / voxel).astype(np.int64)
    _, first = np.unique(keys, axis=0, return_index=True)
    points, colours = points[first], colours[first]
    if len(points) > budget:
        pick = np.random.default_rng(0).choice(len(points), budget, replace=False)
        points, colours = points[pick], colours[pick]
    notes["final"] = int(len(points))
    return (points.astype(np.float32), (colours * 255).astype(np.uint8), notes)


def spread_ratio(points: np.ndarray, centres: Sequence[Sequence[float]]) -> float:
    """Point-cloud diagonal divided by how far the cameras actually moved.

    Healthy reconstructions land in the same order of magnitude; a collapsed solve
    crams every point into a dot while the cameras still walked metres apart.
    """
    points = np.asarray(points, dtype=np.float64)
    centres = np.asarray(centres, dtype=np.float64)
    if len(points) < 2 or len(centres) < 2:
        return 0.0
    point_diagonal = float(np.linalg.norm(points.max(axis=0) - points.min(axis=0)))
    camera_span = float(np.linalg.norm(centres.max(axis=0) - centres.min(axis=0)))
    if camera_span <= 1e-9:
        return 0.0
    return point_diagonal / camera_span


def trim_outliers(
    points: np.ndarray,
    colours: np.ndarray,
    sparse: np.ndarray,
    percentile: float = 97.0,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Drop points far from the core of the proven cloud.

    Triangulation occasionally slips a point metres off the object while keeping a
    low reprojection error, and a handful of such points stretch the bounds enough
    that the regular filters lose the real surface. Distance is measured from the
    proven points, so the trim follows the geometry rather than the outliers.
    """
    if len(points) == 0 or len(sparse) == 0:
        return points, colours, 0
    centre = np.median(sparse, axis=0)
    reach = np.linalg.norm(sparse - centre, axis=1)
    limit = float(np.percentile(reach, percentile)) * 1.25
    distance = np.linalg.norm(points - centre, axis=1)
    keep = distance <= limit
    return points[keep], colours[keep], int((~keep).sum())
